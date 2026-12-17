from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from cagip.db import frame, invoices, suppliers, transactions


def load_transactions() -> pd.DataFrame:
    data = frame(transactions)
    if not data.empty:
        data["transaction_date"] = pd.to_datetime(data["transaction_date"], errors="coerce")
        data["amount"] = pd.to_numeric(data["amount"], errors="coerce").fillna(0)
    return data


def load_invoices() -> pd.DataFrame:
    data = frame(invoices)
    if not data.empty:
        for column in ("invoice_date", "due_date", "payment_date"):
            data[column] = pd.to_datetime(data[column], errors="coerce")
        data["invoice_amount"] = pd.to_numeric(data["invoice_amount"], errors="coerce").fillna(0)
    return data


def load_suppliers() -> pd.DataFrame:
    return frame(suppliers)


def filter_transactions(data: pd.DataFrame, start: str | date | None = None,
                        end: str | date | None = None, department: str | None = None,
                        supplier_id: str | None = None, category: str | None = None) -> pd.DataFrame:
    if data.empty:
        return data.copy()
    result = data.copy()
    if start:
        result = result[result.transaction_date >= pd.Timestamp(start)]
    if end:
        result = result[result.transaction_date < pd.Timestamp(end) + pd.Timedelta(days=1)]
    if department and department != "All departments":
        result = result[result.department == department]
    if supplier_id and supplier_id != "All suppliers":
        result = result[result.supplier_id == supplier_id]
    if category and category != "All categories":
        result = result[result.category == category]
    return result


def spend_summary(data: pd.DataFrame | None = None) -> dict[str, Any]:
    data = data if data is not None else load_transactions()
    if data.empty:
        return {"total_spend": 0.0, "transaction_count": 0, "average_transaction": 0.0, "monthly_growth_pct": 0.0}
    monthly = data.assign(month=data.transaction_date.dt.to_period("M")).groupby("month").amount.sum().sort_index()
    growth = 0.0
    if len(monthly) > 1 and monthly.iloc[-2] != 0:
        growth = float((monthly.iloc[-1] / monthly.iloc[-2] - 1) * 100)
    return {
        "total_spend": float(data.amount.sum()),
        "transaction_count": int(len(data)),
        "average_transaction": float(data.amount.mean()),
        "monthly_growth_pct": growth,
    }


def monthly_spend(data: pd.DataFrame | None = None) -> pd.DataFrame:
    data = data if data is not None else load_transactions()
    if data.empty:
        return pd.DataFrame(columns=["month", "amount"])
    result = (data.assign(month=data.transaction_date.dt.to_period("M").dt.to_timestamp())
              .groupby("month", as_index=False).amount.sum().sort_values("month"))
    return result


def supplier_summary(tx: pd.DataFrame | None = None, supplier_data: pd.DataFrame | None = None) -> pd.DataFrame:
    tx = tx if tx is not None else load_transactions()
    supplier_data = supplier_data if supplier_data is not None else load_suppliers()
    if tx.empty:
        return pd.DataFrame(columns=["supplier_id", "supplier_name", "spend", "transactions", "share_pct"])
    totals = tx.groupby("supplier_id", as_index=False).agg(spend=("amount", "sum"), transactions=("amount", "size"))
    totals = totals.merge(supplier_data[["supplier_id", "supplier_name", "supplier_category", "country"]],
                          on="supplier_id", how="left")
    total = totals.spend.sum()
    totals["share_pct"] = totals.spend / total * 100 if total else 0
    return totals.sort_values("spend", ascending=False).reset_index(drop=True)


def ap_summary(data: pd.DataFrame | None = None, today: date | None = None) -> dict[str, Any]:
    data = data if data is not None else load_invoices()
    today = today or date.today()
    if data.empty:
        return {"invoice_count": 0, "invoice_total": 0.0, "outstanding": 0.0, "overdue_amount": 0.0,
                "overdue_count": 0, "paid_rate_pct": 0.0, "on_time_paid_pct": 0.0,
                "late_paid_count": 0, "avg_processing_days": 0.0}
    unpaid = data.invoice_status.isin(["Open", "Overdue"])
    overdue = unpaid & ((data.invoice_status == "Overdue") | (data.due_date.dt.date < today))
    count = len(data)
    paid = data.invoice_status == "Paid"
    late_paid = paid & data.payment_date.notna() & (data.payment_date > data.due_date)
    paid_count = int(paid.sum())
    return {
        "invoice_count": int(count),
        "invoice_total": float(data.invoice_amount.sum()),
        "outstanding": float(data.loc[unpaid, "invoice_amount"].sum()),
        "overdue_amount": float(data.loc[overdue, "invoice_amount"].sum()),
        "overdue_count": int(overdue.sum()),
        "paid_rate_pct": float((data.invoice_status == "Paid").mean() * 100),
        "on_time_paid_pct": float((1 - late_paid.sum() / paid_count) * 100) if paid_count else 0.0,
        "late_paid_count": int(late_paid.sum()),
        "avg_processing_days": float(data.processing_days.mean()) if "processing_days" in data else 0.0,
    }


def duplicate_invoices(data: pd.DataFrame | None = None) -> pd.DataFrame:
    data = data if data is not None else load_invoices()
    if data.empty:
        return data.copy()
    dup_mask = data.duplicated(["supplier_id", "invoice_number"], keep=False)
    return data.loc[dup_mask].sort_values(["supplier_id", "invoice_number"])


def detect_anomalies(data: pd.DataFrame | None = None) -> pd.DataFrame:
    """Transparent high-value rule; alerts are leads for human review, never a fraud claim."""
    data = data if data is not None else load_transactions()
    if data.empty:
        result = data.copy()
        result["reason"] = pd.Series(dtype=str)
        return result
    category_medians = data.groupby("category").amount.median()
    thresholds = data.category.map(category_medians).fillna(0) * 8
    mask = (data.amount >= 20_000) & (data.amount >= thresholds)
    result = data.loc[mask].copy()
    result["reason"] = result.apply(
        lambda row: f"Amount ${row.amount:,.0f} is materially above the typical {row.category.lower()} transaction.",
        axis=1,
    )
    return result.sort_values("amount", ascending=False)


def anomaly_review_map() -> dict[str, dict[str, Any]]:
    from cagip.db import anomaly_reviews, frame

    return {row.transaction_id: row._asdict() for row in frame(anomaly_reviews).itertuples(index=False)}


def forecast_spend(history: pd.DataFrame | None = None, periods: int = 6) -> tuple[pd.DataFrame, dict[str, float]]:
    """Seasonal-naive baseline: average prior observations for each calendar month."""
    history = history if history is not None else monthly_spend()
    if history.empty:
        return pd.DataFrame(columns=["month", "forecast", "lower", "upper"]), {"mae": 0.0, "rmse": 0.0}
    history = history.copy().sort_values("month")
    history["month"] = pd.to_datetime(history.month)
    history["month_num"] = history.month.dt.month
    seasonal = history.groupby("month_num").amount.mean()
    recent = history.amount.tail(12)
    residual_scale = float((history.groupby("month_num").amount.std().replace([np.inf], np.nan)).median() or 0)
    if not np.isfinite(residual_scale) or residual_scale == 0:
        residual_scale = float(history.amount.std() or history.amount.mean() * .15)
    last_month = history.month.max()
    future = pd.date_range(last_month + pd.offsets.MonthBegin(1), periods=periods, freq="MS")
    overall = float(recent.mean()) if not recent.empty else float(history.amount.mean())
    values = [float(seasonal.get(month.month, overall)) for month in future]
    forecast = pd.DataFrame({
        "month": future,
        "forecast": values,
        "lower": [max(0, value - 1.96 * residual_scale) for value in values],
        "upper": [value + 1.96 * residual_scale for value in values],
    })
    # One-step seasonal-naive backtest: each actual is compared only with earlier same-month observations.
    errors = []
    for index in range(12, len(history)):
        prior = history.iloc[:index]
        month_num = int(history.iloc[index].month_num)
        candidates = prior[prior.month_num == month_num].amount
        if not candidates.empty:
            errors.append(float(history.iloc[index].amount - candidates.mean()))
    mae = float(np.mean(np.abs(errors))) if errors else 0.0
    rmse = float(np.sqrt(np.mean(np.square(errors)))) if errors else 0.0
    return forecast, {"mae": mae, "rmse": rmse}


def quality_summary() -> dict[str, Any]:
    tx, inv, sup = load_transactions(), load_invoices(), load_suppliers()
    required_gaps = 0
    expected_cells = 4 * len(tx) + 5 * len(inv) + 3 * len(sup)
    if not tx.empty:
        required_gaps += int(tx[["transaction_date", "supplier_id", "amount", "category"]].isna().sum().sum())
    if not inv.empty:
        required_gaps += int(inv[["invoice_number", "supplier_id", "invoice_date", "invoice_amount"]].isna().sum().sum())
    if not sup.empty:
        required_gaps += int(sup[["supplier_name", "supplier_category", "country"]].isna().sum().sum())
    dupes = int(duplicate_invoices(inv).shape[0])
    detected = int(len(detect_anomalies(tx)))
    rows = len(tx) + len(inv) + len(sup)
    supplier_ids = set(sup.supplier_id.dropna()) if not sup.empty else set()
    orphan_refs = 0
    if supplier_ids and not tx.empty:
        orphan_refs += int((~tx.supplier_id.isin(supplier_ids)).sum())
    if supplier_ids and not inv.empty:
        orphan_refs += int((~inv.supplier_id.isin(supplier_ids)).sum())
    return {
        "records_processed": int(rows),
        "missing_values": required_gaps,
        "missing_pct": (required_gaps / max(expected_cells, 1)) * 100,
        "duplicate_invoice_rows": dupes,
        "unmatched_supplier_references": orphan_refs,
        "flagged_transactions": detected,
        "status": "Review" if required_gaps or dupes or detected or orphan_refs else "Healthy",
        "last_refresh": str(max(tx.transaction_date.max(), inv.invoice_date.max()).date())
        if not tx.empty and not inv.empty else "No data",
    }
