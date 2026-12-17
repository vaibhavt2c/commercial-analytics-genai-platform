from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import pandas as pd

from cagip.db import ingestion_runs, invoices, log_event, suppliers, transactions, write_rows
from cagip.settings import MAX_UPLOAD_MB

DATASETS = {
    "transactions": (transactions, {"transaction_id", "transaction_date", "supplier_id", "department", "category", "amount", "currency", "transaction_status"}),
    "invoices": (invoices, {"invoice_id", "invoice_number", "supplier_id", "department", "invoice_date", "due_date", "invoice_amount", "invoice_status"}),
    "suppliers": (suppliers, {"supplier_id", "supplier_name", "supplier_category", "country", "supplier_status"}),
}
ALIASES = {
    "transaction_amount": "amount",
    "transaction date": "transaction_date",
    "invoice amount": "invoice_amount",
    "supplier name": "supplier_name",
    "invoice number": "invoice_number",
    "invoice status": "invoice_status",
    "supplier id": "supplier_id",
    "invoice date": "invoice_date",
    "due date": "due_date",
}


class UploadValidationError(ValueError):
    pass


def _read_file(filename: str, content: bytes) -> pd.DataFrame:
    if not filename or len(content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadValidationError(f"Upload must be smaller than {MAX_UPLOAD_MB} MB.")
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if suffix == "csv":
            return pd.read_csv(BytesIO(content))
        if suffix == "xlsx":
            return pd.read_excel(BytesIO(content))
    except Exception as exc:
        raise UploadValidationError(f"Could not read the file: {exc}") from exc
    raise UploadValidationError("Only CSV and Excel (.xlsx) files are accepted.")


def ingest_upload(dataset: str, filename: str, content: bytes, actor: str = "demo.user",
                  role: str = "Analyst") -> dict[str, Any]:
    if dataset not in DATASETS:
        raise UploadValidationError("Dataset must be transactions, invoices, or suppliers.")
    table, required = DATASETS[dataset]
    data = _read_file(filename, content)
    if data.empty:
        raise UploadValidationError("The uploaded file contains no data rows.")
    data.columns = [ALIASES.get(str(column).strip().lower(), str(column).strip().lower().replace(" ", "_"))
                    for column in data.columns]
    missing_columns = sorted(required - set(data.columns))
    if missing_columns:
        raise UploadValidationError(f"Missing required columns: {', '.join(missing_columns)}.")
    if len(data) > 100_000:
        raise UploadValidationError("Uploads are limited to 100,000 rows per file.")
    critical = {
        "transactions": ["transaction_id", "transaction_date", "supplier_id", "department", "category", "amount"],
        "invoices": ["invoice_id", "invoice_number", "supplier_id", "department", "invoice_date", "due_date", "invoice_amount", "invoice_status"],
        "suppliers": ["supplier_id", "supplier_name", "supplier_status"],
    }[dataset]
    missing_critical = data[critical].isna().any(axis=1)
    for column in critical:
        if data[column].dtype == object:
            missing_critical |= data[column].astype(str).str.strip().eq("")
    if missing_critical.any():
        raise UploadValidationError(f"{int(missing_critical.sum())} row(s) have missing required values. No rows were loaded.")
    if dataset in {"transactions", "invoices"}:
        amount_column = "amount" if dataset == "transactions" else "invoice_amount"
        data[amount_column] = pd.to_numeric(data[amount_column], errors="coerce")
        date_columns = ["transaction_date"] if dataset == "transactions" else ["invoice_date", "due_date"]
        if dataset == "invoices" and "payment_date" in data:
            date_columns.append("payment_date")
        for column in date_columns:
            data[column] = pd.to_datetime(data[column], errors="coerce")
        invalid_amount = data[amount_column].isna() | (data[amount_column] <= 0)
        invalid_date = data[date_columns].isna().any(axis=1)
        if invalid_amount.any() or invalid_date.any():
            raise UploadValidationError(
                f"Validation failed: {int(invalid_amount.sum())} invalid amount(s), "
                f"{int(invalid_date.sum())} invalid or missing date row(s). No rows were loaded."
            )
        for column in date_columns:
            data[column] = data[column].dt.strftime("%Y-%m-%d")
        if dataset == "invoices":
            for column, default in (("payment_date", None), ("processing_days", 0)):
                if column not in data:
                    data[column] = default
            data["payment_date"] = pd.to_datetime(data["payment_date"], errors="coerce").dt.strftime("%Y-%m-%d")
            data["processing_days"] = pd.to_numeric(data["processing_days"], errors="coerce").fillna(0).astype(int)
    else:
        for column in required:
            if column != "supplier_id" and data[column].isna().any():
                # Missing descriptive supplier attributes are retained and surfaced in quality monitoring.
                continue
    if data["supplier_id"].isna().any():
        raise UploadValidationError("Supplier IDs cannot be empty.")
    id_column = {"transactions": "transaction_id", "invoices": "invoice_id", "suppliers": "supplier_id"}[dataset]
    if data[id_column].duplicated().any():
        raise UploadValidationError(f"Duplicate {id_column} values found. No rows were loaded.")
    rows = data.where(pd.notna(data), None).to_dict(orient="records")
    try:
        loaded = write_rows(table, rows, replace=True)
    except Exception as exc:
        write_rows(ingestion_runs, [{
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "dataset": dataset, "rows_loaded": 0, "status": "Failed", "message": str(exc)[:800],
        }])
        log_event("data.upload.failed", f"{dataset}: database load rejected ({type(exc).__name__})", actor=actor, role=role)
        raise UploadValidationError(f"Database load failed; existing dataset was retained when possible: {exc}") from exc
    write_rows(ingestion_runs, [{
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset, "rows_loaded": loaded, "status": "Loaded", "message": f"Loaded from {filename}",
    }])
    log_event("data.upload", f"{dataset}: loaded {loaded} rows from {filename}", actor=actor, role=role)
    return {"dataset": dataset, "rows_loaded": loaded, "warnings": []}
