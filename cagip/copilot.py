from __future__ import annotations

import json
from typing import Any

import pandas as pd

from cagip.analytics import ap_summary, detect_anomalies, load_invoices, load_transactions, supplier_summary
from cagip.db import log_event

SUPPORTED = [
    "What was total spend?",
    "Which suppliers have the highest spend?",
    "Which invoices are overdue?",
    "Summarize accounts payable performance.",
    "Explain the largest flagged transactions.",
    "Which departments spend the most?",
]


def _records(data: pd.DataFrame) -> list[dict[str, Any]]:
    if data.empty:
        return []
    return json.loads(data.to_json(orient="records", date_format="iso"))


def answer_question(question: str, actor: str = "demo.user", role: str = "Analyst") -> dict[str, Any]:
    text = question.strip().lower()
    if not text:
        return {"supported": False, "answer": "Enter a business question to get started.", "evidence": [], "rows": []}
    prohibited = ("select ", "drop ", "delete ", "update ", "insert ", "pragma", "sqlite_master", "password", "ssn")
    if any(token in text for token in prohibited):
        return {"supported": False, "answer": "I can’t run SQL, inspect private identifiers, or execute database commands. Try one of the supported business questions.", "evidence": [], "rows": []}
    tx = load_transactions()
    inv = load_invoices()
    result: dict[str, Any]
    if ("spend" in text or "spending" in text or "expenditure" in text) and any(
        word in text for word in ("total", "how much", "summary", "overall")
    ):
        total = float(tx.amount.sum()) if not tx.empty else 0
        result = {
            "answer": f"Recorded spend across {len(tx):,} transactions is **${total:,.0f}**. This is the total in the currently loaded synthetic dataset; it is not restricted to a period.",
            "evidence": ["transactions.amount summed over loaded rows"],
            "rows": [{"measure": "Total spend", "value_usd": round(total, 2), "transactions": len(tx)}],
            "recipe": "SELECT SUM(amount), COUNT(*) FROM transactions",
        }
    elif "supplier" in text and any(word in text for word in ("top", "highest", "rank", "most")):
        top = supplier_summary(tx).head(5)
        records = _records(top[["supplier_name", "spend", "share_pct"]])
        result = {
            "answer": "These five suppliers account for the largest share of recorded transaction spend. Review concentration alongside contract and sourcing context.",
            "evidence": ["Transactions grouped by supplier; share uses all loaded spend."],
            "rows": records,
            "recipe": "SELECT supplier_id, SUM(amount) FROM transactions GROUP BY supplier_id ORDER BY SUM(amount) DESC LIMIT 5",
        }
    elif "overdue" in text or "late invoice" in text:
        overdue = inv[(inv.invoice_status == "Overdue") | ((inv.invoice_status != "Paid") & (inv.due_date < pd.Timestamp.today().normalize()))] if not inv.empty else inv
        top = overdue.groupby("supplier_id", as_index=False).agg(invoices=("invoice_id", "size"), outstanding=("invoice_amount", "sum")).sort_values("outstanding", ascending=False).head(5) if not overdue.empty else pd.DataFrame()
        answer = f"There are **{len(overdue):,}** unpaid invoices past due, totaling **${overdue.invoice_amount.sum():,.0f}**." if not overdue.empty else "No unpaid overdue invoices are present in the loaded dataset."
        result = {
            "answer": answer + " Confirm invoice status and contractual terms before taking action.",
            "evidence": ["Unpaid invoices with status Overdue or due date earlier than today."],
            "rows": _records(top) if not top.empty else [],
            "recipe": "SELECT supplier_id, COUNT(*), SUM(invoice_amount) FROM invoices WHERE invoice_status = 'Overdue' GROUP BY supplier_id",
        }
    elif "ap " in text or "accounts payable" in text or "invoice" in text:
        summary = ap_summary(inv)
        result = {
            "answer": f"AP contains **{summary['invoice_count']:,}** invoices. Outstanding is **${summary['outstanding']:,.0f}**, including **${summary['overdue_amount']:,.0f}** past due. Paid rate: **{summary['paid_rate_pct']:.1f}%**; **{summary['on_time_paid_pct']:.1f}%** of settled invoices were paid on or before due date.",
            "evidence": ["Invoice status and amount fields in the current dataset."],
            "rows": [summary],
            "recipe": "SELECT invoice_status, COUNT(*), SUM(invoice_amount) FROM invoices GROUP BY invoice_status",
        }
    elif "anomal" in text or "unusual" in text or "flagged" in text:
        alerts = detect_anomalies(tx).head(3)
        rows = _records(alerts[["transaction_id", "transaction_date", "category", "amount", "reason"]]) if not alerts.empty else []
        result = {
            "answer": f"The explainable high-value rule flagged **{len(detect_anomalies(tx))}** transaction(s). The largest three appear below. These are review leads, not evidence of wrongdoing.",
            "evidence": ["Rule: amount >= $20,000 and >= 8× the category median."],
            "rows": rows,
            "recipe": "Rule-based outlier filter on transaction amount and category median; no SQL is executed.",
        }
    elif "department" in text and any(word in text for word in ("spend", "highest", "most")):
        rows = _records(tx.groupby("department", as_index=False).amount.sum().sort_values("amount", ascending=False).head(5)) if not tx.empty else []
        result = {
            "answer": "Departments ranked by recorded transaction spend:",
            "evidence": ["Transactions grouped by department."],
            "rows": rows,
            "recipe": "SELECT department, SUM(amount) FROM transactions GROUP BY department ORDER BY SUM(amount) DESC LIMIT 5",
        }
    else:
        return {"supported": False, "answer": "That question is outside this demo’s supported analytics. Ask about total spend, top suppliers, department spend, overdue invoices, AP summary, or flagged transactions.", "evidence": [], "rows": []}
    result["supported"] = True
    result["mode"] = "Rule-based local analytics · no external LLM"
    log_event("copilot.query", f"Supported question intent answered: {question[:180]}", actor=actor, role=role)
    return result
