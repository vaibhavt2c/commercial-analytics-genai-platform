from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Any

import pandas as pd
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from cagip.analytics import (
    ap_summary, anomaly_review_map, detect_anomalies, duplicate_invoices, filter_transactions,
    forecast_spend, load_invoices, load_suppliers, load_transactions, monthly_spend,
    quality_summary, spend_summary, supplier_summary,
)
from cagip.auth import require_role
from cagip.db import (
    anomaly_reviews, audit_events, frame, ingestion_runs, init_db, invoices, log_event, reports,
    row_count, suppliers, transactions, write_rows,
)
from cagip.ingestion import UploadValidationError, ingest_upload
from cagip.copilot import answer_question
from cagip.reports import build_report
from cagip.settings import MAX_UPLOAD_MB
from cagip.synthetic import seed_database

@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_database()
    yield


app = FastAPI(
    title="CAGIP Commercial Intelligence API",
    description="Local-only analytics API over synthetic commercial and AP data.",
    version="0.1.0",
    lifespan=lifespan,
)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class ForecastRequest(BaseModel):
    periods: int = Field(default=6, ge=1, le=12)


class ReportRequest(BaseModel):
    report_type: str
    period: str = Field(default="All available data", max_length=80)


class ReviewRequest(BaseModel):
    status: str
    note: str = Field(default="", max_length=500)


def current_role(x_demo_role: str = Header(default="Analyst", alias="X-Demo-Role")) -> str:
    return x_demo_role


def _records(data: pd.DataFrame) -> list[dict[str, Any]]:
    if data.empty:
        return []
    return json.loads(data.to_json(orient="records", date_format="iso"))


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Any, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": "Internal service error.", "type": type(exc).__name__})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "synthetic-demo"}


@app.post("/api/v1/data/upload")
async def upload_data(
    dataset: str = Form(...),
    file: UploadFile = File(...),
    role: str = Depends(current_role),
) -> dict[str, Any]:
    require_role(role, "upload")
    content = await file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    try:
        result = ingest_upload(dataset, file.filename or "", content, actor=f"demo.{role.title()}", role=role.title())
    except UploadValidationError as exc:
        log_event("data.upload.failed", f"{dataset}: validation rejected ({str(exc)[:200]})", role=role)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result


@app.get("/api/v1/data/status")
def data_status(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    return {
        "datasets": {
            "suppliers": row_count(suppliers),
            "transactions": row_count(transactions),
            "invoices": row_count(invoices),
        },
        "last_ingestions": frame(ingestion_runs).tail(10).to_dict("records"),
        "mode": "synthetic-demo",
    }


@app.get("/api/v1/data/quality")
def data_quality(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    summary = quality_summary()
    summary["ingestion_runs"] = frame(ingestion_runs).tail(20).to_dict("records")
    return summary


@app.get("/api/v1/spend/summary")
def spend_summary_api(
    start: date | None = None, end: date | None = None,
    department: str | None = None, supplier_id: str | None = None,
    category: str | None = None, role: str = Depends(current_role),
) -> dict[str, Any]:
    require_role(role, "analytics")
    tx = filter_transactions(load_transactions(), start, end, department, supplier_id, category)
    result = spend_summary(tx)
    result["period"] = {"start": str(start) if start else None, "end": str(end) if end else None}
    return result


@app.get("/api/v1/spend/trends")
def spend_trends(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    result = monthly_spend()
    result["month"] = result.month.dt.strftime("%Y-%m-%d")
    return _records(result)


@app.get("/api/v1/spend/by-supplier")
def spend_by_supplier(limit: int = 20, role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100.")
    return _records(supplier_summary().head(limit))


@app.get("/api/v1/spend/by-department")
def spend_by_department(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    tx = load_transactions()
    if tx.empty:
        return []
    return _records(tx.groupby("department", as_index=False).amount.sum().sort_values("amount", ascending=False))


@app.get("/api/v1/suppliers/performance")
def suppliers_performance(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    summary = supplier_summary()
    if summary.empty:
        return []
    return _records(summary)


@app.get("/api/v1/suppliers")
def list_suppliers(limit: int = 100, role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 500.")
    return _records(load_suppliers().head(limit))


@app.get("/api/v1/suppliers/{supplier_id}")
def supplier_detail(supplier_id: str, role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    sup = load_suppliers()
    found = sup[sup.supplier_id == supplier_id]
    if found.empty:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    totals = supplier_summary()
    record = found.iloc[0].to_dict()
    matching = totals[totals.supplier_id == supplier_id]
    record.update(matching.iloc[0].to_dict() if not matching.empty else {"spend": 0.0, "transactions": 0})
    return record


@app.get("/api/v1/ap/summary")
def ap_summary_api(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    return ap_summary()


@app.get("/api/v1/ap/overdue")
def ap_overdue(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    data = load_invoices()
    if data.empty:
        return []
    overdue = data[(data.invoice_status == "Overdue") | ((data.invoice_status != "Paid") & (data.due_date < pd.Timestamp.today().normalize()))]
    result = overdue.sort_values("invoice_amount", ascending=False).head(500).assign(
        invoice_date=lambda x: x.invoice_date.dt.strftime("%Y-%m-%d"),
        due_date=lambda x: x.due_date.dt.strftime("%Y-%m-%d"),
    )
    return _records(result)


@app.get("/api/v1/ap/duplicates")
def ap_duplicates(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "analytics")
    data = duplicate_invoices()
    if data.empty:
        return []
    data = data.assign(invoice_date=data.invoice_date.dt.strftime("%Y-%m-%d"))
    return _records(data)


@app.get("/api/v1/ap/payment-performance")
def ap_payment_performance(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    summary = ap_summary()
    return {key: summary[key] for key in ("paid_rate_pct", "on_time_paid_pct", "late_paid_count", "avg_processing_days", "overdue_count", "outstanding")}


@app.post("/api/v1/ml/anomaly-detection")
def run_anomaly_detection(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    alerts = detect_anomalies()
    return {"algorithm": "Explainable high-value rule v1", "alerts": len(alerts), "items": _format_alerts(alerts)}


@app.post("/api/v1/ml/forecast")
def run_forecast(body: ForecastRequest, role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    forecast, metrics = forecast_spend(monthly_spend(), body.periods)
    return {
        "method": "Seasonal-naive baseline",
        "assumption": "Each forecast month uses the historical average for that calendar month; interval is an indicative ±1.96 historical seasonal standard deviations.",
        "metrics": metrics,
        "forecast": forecast.assign(month=forecast.month.dt.strftime("%Y-%m-%d")).to_dict("records"),
    }


@app.get("/api/v1/ml/results")
def ml_results(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    alerts = detect_anomalies()
    return {
        "alerts": _format_alerts(alerts),
        "reviews": frame(anomaly_reviews).to_dict("records"),
        "forecast": run_forecast(ForecastRequest(), role),
    }


@app.patch("/api/v1/ml/results/{transaction_id}/review")
def review_alert(transaction_id: str, body: ReviewRequest, role: str = Depends(current_role)) -> dict[str, Any]:
    normalized = require_role(role, "review")
    if body.status not in {"Open", "Investigating", "Resolved", "False positive"}:
        raise HTTPException(status_code=422, detail="Invalid review status.")
    alerts = detect_anomalies()
    if transaction_id not in set(alerts.transaction_id):
        raise HTTPException(status_code=404, detail="Flagged transaction not found.")
    from sqlalchemy import delete

    active = __import__("cagip.db", fromlist=["get_engine"]).get_engine()
    with active.begin() as connection:
        connection.execute(delete(anomaly_reviews).where(anomaly_reviews.c.transaction_id == transaction_id))
        connection.execute(anomaly_reviews.insert().values(
            transaction_id=transaction_id, status=body.status, note=body.note,
            reviewed_by=normalized, updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ))
    log_event("anomaly.review", f"{transaction_id} marked {body.status}", actor=f"demo.{normalized.lower()}", role=normalized)
    return {"transaction_id": transaction_id, "status": body.status, "reviewed_by": normalized}


def _format_alerts(alerts: pd.DataFrame) -> list[dict[str, Any]]:
    if alerts.empty:
        return []
    reviews = anomaly_review_map()
    output = alerts.head(500).copy()
    output["transaction_date"] = output.transaction_date.dt.strftime("%Y-%m-%d")
    output["review_status"] = output.transaction_id.map(lambda item: reviews.get(item, {}).get("status", "Open"))
    return _records(output)


@app.post("/api/v1/ai/chat")
@app.post("/api/v1/ai/query")
def ai_chat(body: QuestionRequest, role: str = Depends(current_role)) -> dict[str, Any]:
    normalized = require_role(role, "copilot")
    return answer_question(body.question, role=normalized)


@app.post("/api/v1/ai/documents/upload")
async def upload_document(role: str = Depends(current_role)) -> None:
    require_role(role, "upload")
    raise HTTPException(status_code=501, detail="Document ingestion and RAG are not implemented in this local demo.")


@app.get("/api/v1/ai/documents")
def list_documents(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "analytics")
    return {"enabled": False, "documents": [], "message": "RAG/document retrieval is not part of this demo."}


@app.post("/api/v1/reports/generate")
def generate_report(body: ReportRequest, role: str = Depends(current_role)) -> dict[str, Any]:
    normalized = require_role(role, "reports")
    try:
        report = build_report(body.report_type, body.period, actor=f"demo.{normalized.lower()}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {key: value for key, value in report.items() if key != "content"} | {"download_json": report["content"]}


@app.get("/api/v1/reports")
def list_reports(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "reports")
    data = frame(reports)
    if data.empty:
        return []
    return _records(data.drop(columns=["content"]).sort_values("created_at", ascending=False))


@app.get("/api/v1/reports/{report_id}")
def get_report(report_id: int, role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "reports")
    data = frame(reports)
    found = data[data.report_id == report_id]
    if found.empty:
        raise HTTPException(status_code=404, detail="Report not found.")
    result = found.iloc[0].to_dict()
    result["content"] = json.loads(result["content"])
    return result


@app.get("/api/v1/admin/audit")
def get_audit_log(role: str = Depends(current_role)) -> list[dict[str, Any]]:
    require_role(role, "audit")
    return frame(audit_events).tail(500).to_dict("records")


@app.get("/api/v1/admin/overview")
def admin_overview(role: str = Depends(current_role)) -> dict[str, Any]:
    require_role(role, "admin")
    return {"database": "connected", "mode": "synthetic-demo", "datasets": {
        "suppliers": row_count(suppliers), "transactions": row_count(transactions), "invoices": row_count(invoices),
    }, "roles": ["Admin", "Analyst", "Manager"]}
