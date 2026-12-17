from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from cagip.analytics import ap_summary, quality_summary, spend_summary, supplier_summary
from cagip.db import insert_report, log_event


def build_report(report_type: str, period: str = "All available data", actor: str = "demo.user") -> dict[str, Any]:
    if report_type not in {"Executive Summary", "Spend Report", "Supplier Performance", "AP Performance", "Data Quality"}:
        raise ValueError("Unsupported report type.")
    spend = spend_summary()
    ap = ap_summary()
    quality = quality_summary()
    suppliers = supplier_summary().head(5)
    payload: dict[str, Any] = {
        "report_type": report_type,
        "period": period,
        "scope_note": "The period field is a user-supplied label only; report calculations cover all rows currently loaded in the local database.",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "synthetic_data": True,
        "spend": spend,
        "ap": ap,
        "data_quality": quality,
        "top_suppliers": suppliers[["supplier_name", "spend", "share_pct"]].to_dict("records") if not suppliers.empty else [],
        "disclaimer": "Synthetic demonstration data. Outputs support human review and are not financial advice or payment instructions.",
    }
    if report_type == "Spend Report":
        payload = {key: value for key, value in payload.items() if key in {"report_type", "period", "generated_at", "synthetic_data", "spend", "top_suppliers", "disclaimer"}}
    elif report_type == "AP Performance":
        payload = {key: value for key, value in payload.items() if key in {"report_type", "period", "generated_at", "synthetic_data", "ap", "disclaimer"}}
    elif report_type == "Data Quality":
        payload = {key: value for key, value in payload.items() if key in {"report_type", "period", "generated_at", "synthetic_data", "data_quality", "disclaimer"}}
    elif report_type == "Supplier Performance":
        payload = {key: value for key, value in payload.items() if key in {"report_type", "period", "generated_at", "synthetic_data", "top_suppliers", "disclaimer"}}
    def normalize(value: Any) -> Any:
        if hasattr(value, "item"):
            return value.item()
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value

    text = json.dumps(normalize(payload), indent=2, default=str)
    report_id = insert_report({
        "created_at": payload["generated_at"],
        "report_type": report_type,
        "period": period,
        "created_by": actor,
        "content": text,
    })
    log_event("report.generated", f"{report_type} · {period} · report {report_id}",
              actor=actor, role=actor.rsplit(".", 1)[-1].title())
    payload["report_id"] = report_id
    payload["content"] = text
    return payload
