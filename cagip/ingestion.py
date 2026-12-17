from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
from io import BytesIO
import re
from typing import Any
from zipfile import BadZipFile

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from cagip.db import ingestion_runs, invoices, log_event, suppliers, transactions, write_rows
from cagip.settings import MAX_UPLOAD_MB

DATASETS = {
    "transactions": transactions,
    "invoices": invoices,
    "suppliers": suppliers,
}
REQUIRED_COLUMNS = {
    "transactions": {
        "transaction_id", "transaction_date", "supplier_id", "department",
        "category", "amount", "currency", "transaction_status",
    },
    "invoices": {
        "invoice_id", "invoice_number", "supplier_id", "department",
        "invoice_date", "due_date", "invoice_amount", "invoice_status",
    },
    "suppliers": {"supplier_id", "supplier_name", "supplier_status"},
}
OPTIONAL_DEFAULTS = {
    "transactions": {},
    "invoices": {"payment_date": None, "processing_days": 0},
    "suppliers": {"supplier_category": None, "country": None},
}
FIELD_ALIASES = {
    "transactions": {
        "transaction_id": ("txn_id", "txn id", "transaction id", "purchase_id", "spend_id", "id"),
        "transaction_date": ("txn_date", "txn date", "transaction date", "purchase_date", "spend_date", "date"),
        "supplier_id": ("vendor_id", "vendor id", "supplier id", "merchant_id"),
        "department": ("business_unit", "business unit", "cost_center", "cost center", "dept"),
        "category": ("spend_category", "expense_category", "gl_category"),
        "amount": ("transaction_amount", "transaction amount", "spend", "spend_amount", "net_amount", "total_amount", "value"),
        "currency": ("currency_code", "currency code", "curr"),
        "transaction_status": ("status", "payment_status", "transaction status"),
    },
    "invoices": {
        "invoice_id": ("bill_id", "bill id", "record_id", "id"),
        "invoice_number": ("invoice_no", "invoice no", "inv_number", "bill_number", "document_number"),
        "supplier_id": ("vendor_id", "vendor id", "supplier id"),
        "department": ("business_unit", "business unit", "cost_center", "cost center", "dept"),
        "invoice_date": ("issued_date", "issue_date", "bill_date", "date"),
        "due_date": ("payment_due_date", "payment due date", "invoice_due_date"),
        "invoice_amount": ("invoice amount", "invoice_total", "bill_amount", "gross_amount", "amount", "total_amount"),
        "invoice_status": ("status", "payment_status", "bill_status"),
        "payment_date": ("paid_date", "date_paid", "settlement_date"),
        "processing_days": ("days_to_pay", "payment_days", "processing days"),
    },
    "suppliers": {
        "supplier_id": ("vendor_id", "vendor id", "vendor_code", "supplier_code", "id"),
        "supplier_name": ("vendor_name", "vendor name", "supplier", "name", "company"),
        "supplier_category": ("vendor_category", "industry", "category"),
        "country": ("country_code", "location_country"),
        "supplier_status": ("vendor_status", "active_status", "status"),
    },
}
DATE_COLUMNS = {
    "transaction_date", "invoice_date", "due_date", "payment_date",
}
AMOUNT_COLUMNS = {"amount", "invoice_amount"}
ID_COLUMNS = {"transaction_id", "invoice_id", "supplier_id"}
MAX_UPLOAD_ROWS = 100_000


class UploadValidationError(ValueError):
    pass


def _normalize_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _type_bonus(field: str, values: pd.Series) -> int:
    sample = values.dropna().head(30)
    if sample.empty:
        return 0
    if field in AMOUNT_COLUMNS:
        numeric = pd.to_numeric(sample.astype(str).str.replace(",", "", regex=False), errors="coerce")
        return 6 if numeric.notna().mean() >= 0.8 else 0
    if field in DATE_COLUMNS:
        parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
        return 6 if parsed.notna().mean() >= 0.8 else 0
    if field in ID_COLUMNS and sample.nunique() / len(sample) >= 0.8:
        return 3
    return 0


def _field_score(dataset: str, field: str, source: str, values: pd.Series) -> tuple[int, str]:
    source_name = _normalize_name(source)
    canonical_name = _normalize_name(field)
    aliases = {_normalize_name(alias) for alias in FIELD_ALIASES[dataset].get(field, ())}
    aliases.add(canonical_name)
    if source_name == canonical_name:
        base, reason = 100, "exact column name"
    elif source_name in aliases:
        base, reason = 92, "known alias"
    else:
        similarity = max(
            (SequenceMatcher(None, source_name, alias).ratio() for alias in aliases),
            default=0,
        )
        if similarity < 0.82:
            return 0, "no confident name match"
        base = 65 + round((similarity - 0.82) * 100)
        reason = "similar column name"
    return min(100, base + _type_bonus(field, values)), reason


def suggest_column_mapping(dataset: str, data: pd.DataFrame) -> dict[str, dict[str, Any]]:
    if dataset not in DATASETS:
        raise UploadValidationError("Dataset must be transactions, invoices, or suppliers.")
    suggestions: dict[str, dict[str, Any]] = {}
    source_claims: dict[str, list[str]] = {}
    for field in DATASETS[dataset].columns.keys():
        candidates = []
        for source in data.columns:
            score, reason = _field_score(dataset, field, str(source), data[source])
            if score >= 75:
                candidates.append((score, reason, str(source)))
        candidates.sort(key=lambda candidate: candidate[0], reverse=True)
        if not candidates:
            suggestions[field] = {
                "source": None, "confidence": 0, "reason": "no confident name match",
            }
            continue
        best_score = candidates[0][0]
        tied = [candidate for candidate in candidates if candidate[0] == best_score]
        if len(tied) > 1:
            suggestions[field] = {
                "source": None, "confidence": best_score, "reason": "ambiguous column match",
            }
            continue
        _, reason, source = candidates[0]
        suggestions[field] = {
            "source": source, "confidence": best_score, "reason": reason,
        }
        source_claims.setdefault(source, []).append(field)

    for source, fields in source_claims.items():
        if len(fields) > 1:
            for field in fields:
                suggestions[field] = {
                    "source": None,
                    "confidence": suggestions[field]["confidence"],
                    "reason": "source column matches multiple fields",
                }
    return suggestions


def detect_dataset(data: pd.DataFrame) -> tuple[str | None, dict[str, int]]:
    scores: dict[str, int] = {}
    for dataset, required in REQUIRED_COLUMNS.items():
        suggestions = suggest_column_mapping(dataset, data)
        matched = sum(
            suggestions[field]["source"] is not None
            and suggestions[field]["confidence"] >= 80
            for field in required
        )
        scores[dataset] = round(matched / len(required) * 100)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not ranked or ranked[0][1] < 40:
        return None, scores
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 15:
        return None, scores
    return ranked[0][0], scores


def read_upload_file(filename: str, content: bytes) -> pd.DataFrame:
    if not filename or len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadValidationError(f"Upload must be smaller than {MAX_UPLOAD_MB} MB.")
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if suffix == "csv":
            return pd.read_csv(BytesIO(content))
        if suffix == "xlsx":
            return pd.read_excel(BytesIO(content))
    except (OSError, ValueError, UnicodeError, ImportError, BadZipFile) as exc:
        raise UploadValidationError(f"Could not read the file: {exc}") from exc
    raise UploadValidationError("Only CSV and Excel (.xlsx) files are accepted.")


def prepare_dataset_frame(
    dataset: str,
    data: pd.DataFrame,
    column_mapping: dict[str, str | None] | None = None,
) -> pd.DataFrame:
    if dataset not in DATASETS:
        raise UploadValidationError("Dataset must be transactions, invoices, or suppliers.")
    if data.empty:
        raise UploadValidationError("The uploaded source contains no data rows.")
    if len(data) > MAX_UPLOAD_ROWS:
        raise UploadValidationError(f"Uploads are limited to {MAX_UPLOAD_ROWS:,} rows per file.")

    if column_mapping is None:
        suggestions = suggest_column_mapping(dataset, data)
        column_mapping = {
            field: suggestion["source"]
            for field, suggestion in suggestions.items()
            if suggestion["source"] is not None and suggestion["confidence"] >= 80
        }
    unknown_fields = set(column_mapping) - set(DATASETS[dataset].columns.keys())
    if unknown_fields:
        raise UploadValidationError(f"Unknown target field(s): {', '.join(sorted(unknown_fields))}.")
    invalid_sources = {
        source for source in column_mapping.values()
        if source is not None and source not in data.columns
    }
    if invalid_sources:
        raise UploadValidationError("A selected source column is no longer available. Re-select the file or table.")
    mapped_sources = [source for source in column_mapping.values() if source is not None]
    if len(mapped_sources) != len(set(mapped_sources)):
        raise UploadValidationError("A source column can only be mapped to one target field.")

    normalized: dict[str, Any] = {}
    missing_columns: list[str] = []
    for field in DATASETS[dataset].columns.keys():
        source = column_mapping.get(field)
        if source is not None:
            normalized[field] = data[source]
        elif field in OPTIONAL_DEFAULTS[dataset]:
            normalized[field] = OPTIONAL_DEFAULTS[dataset][field]
        elif field in REQUIRED_COLUMNS[dataset]:
            missing_columns.append(field)
    if missing_columns:
        raise UploadValidationError(f"Could not map required columns: {', '.join(sorted(missing_columns))}.")

    result = pd.DataFrame(normalized, index=data.index)
    critical = sorted(REQUIRED_COLUMNS[dataset])
    missing_critical = result[critical].isna().any(axis=1)
    for column in critical:
        if result[column].dtype == object:
            missing_critical |= result[column].astype(str).str.strip().eq("")
    if missing_critical.any():
        raise UploadValidationError(
            f"{int(missing_critical.sum())} row(s) have missing required values. No rows were loaded."
        )

    if dataset in {"transactions", "invoices"}:
        amount_column = "amount" if dataset == "transactions" else "invoice_amount"
        result[amount_column] = pd.to_numeric(
            result[amount_column].astype(str).str.replace(",", "", regex=False), errors="coerce",
        )
        date_columns = ["transaction_date"] if dataset == "transactions" else ["invoice_date", "due_date"]
        if dataset == "invoices" and "payment_date" in result:
            date_columns.append("payment_date")
        for column in date_columns:
            result[column] = pd.to_datetime(result[column], errors="coerce", format="mixed")
        invalid_amount = result[amount_column].isna() | (result[amount_column] <= 0)
        invalid_date = result[date_columns].isna().any(axis=1)
        if invalid_amount.any() or invalid_date.any():
            raise UploadValidationError(
                f"Validation failed: {int(invalid_amount.sum())} invalid amount(s), "
                f"{int(invalid_date.sum())} invalid or missing date row(s). No rows were loaded."
            )
        for column in date_columns:
            result[column] = result[column].dt.strftime("%Y-%m-%d")
        if dataset == "invoices":
            result["payment_date"] = pd.to_datetime(result["payment_date"], errors="coerce").dt.strftime("%Y-%m-%d")
            result["processing_days"] = pd.to_numeric(
                result["processing_days"], errors="coerce",
            ).fillna(0).astype(int)

    if result["supplier_id"].isna().any():
        raise UploadValidationError("Supplier IDs cannot be empty.")
    id_column = {
        "transactions": "transaction_id",
        "invoices": "invoice_id",
        "suppliers": "supplier_id",
    }[dataset]
    if result[id_column].duplicated().any():
        raise UploadValidationError(f"Duplicate {id_column} values found. No rows were loaded.")
    return result.where(pd.notna(result), None)


def ingest_dataframe(
    dataset: str,
    data: pd.DataFrame,
    *,
    source_name: str,
    actor: str = "demo.user",
    role: str = "Analyst",
    column_mapping: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    if dataset not in DATASETS:
        raise UploadValidationError("Dataset must be transactions, invoices, or suppliers.")
    table = DATASETS[dataset]
    prepared = prepare_dataset_frame(dataset, data, column_mapping)
    rows = prepared.to_dict(orient="records")
    try:
        loaded = write_rows(table, rows, replace=True)
    except SQLAlchemyError as exc:
        write_rows(ingestion_runs, [{
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "dataset": dataset, "rows_loaded": 0, "status": "Failed", "message": str(exc)[:800],
        }])
        log_event(
            "data.upload.failed",
            f"{dataset}: database load rejected ({type(exc).__name__})",
            actor=actor,
            role=role,
        )
        raise UploadValidationError(
            f"Database load failed; existing dataset was retained when possible: {exc}"
        ) from exc
    write_rows(ingestion_runs, [{
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset,
        "rows_loaded": loaded,
        "status": "Loaded",
        "message": f"Loaded from {source_name}",
    }])
    log_event("data.upload", f"{dataset}: loaded {loaded} rows from {source_name}", actor=actor, role=role)
    used_mapping = column_mapping or {
        field: suggestion["source"]
        for field, suggestion in suggest_column_mapping(dataset, data).items()
        if suggestion["source"] is not None
    }
    return {
        "dataset": dataset,
        "rows_loaded": loaded,
        "warnings": [],
        "column_mapping": used_mapping,
    }


def ingest_upload(
    dataset: str,
    filename: str,
    content: bytes,
    actor: str = "demo.user",
    role: str = "Analyst",
    column_mapping: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    data = read_upload_file(filename, content)
    return ingest_dataframe(
        dataset,
        data,
        source_name=filename,
        actor=actor,
        role=role,
        column_mapping=column_mapping,
    )
