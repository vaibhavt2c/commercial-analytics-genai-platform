from io import BytesIO

import pandas as pd
from fastapi.testclient import TestClient

from cagip.api import app
from cagip.synthetic import seed_database


def test_api_core_workflows_and_role_gates(local_database):
    seed_database(force=True, seed=15)
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        status = client.get("/api/v1/data/status").json()
        assert status["datasets"]["transactions"] == 14_000
        summary = client.get("/api/v1/spend/summary").json()
        assert summary["total_spend"] > 0
        copilot = client.post("/api/v1/ai/chat", json={"question": "Which suppliers have the highest spend?"})
        assert copilot.status_code == 200
        assert len(copilot.json()["rows"]) == 5
        assert client.get("/api/v1/ap/duplicates").json()
        forecast = client.post("/api/v1/ml/forecast", json={"periods": 3}).json()
        assert len(forecast["forecast"]) == 3
        report = client.post("/api/v1/reports/generate", json={"report_type": "AP Performance"})
        assert report.status_code == 200
        assert report.json()["report_id"] == 1
        assert client.get("/api/v1/admin/audit").status_code == 403
        assert client.get("/api/v1/admin/audit", headers={"X-Demo-Role": "Admin"}).status_code == 200
        denied = client.post(
            "/api/v1/data/upload",
            headers={"X-Demo-Role": "Manager"},
            data={"dataset": "suppliers"},
            files={"file": ("sample.csv", b"supplier_id,supplier_name,supplier_category,country,supplier_status\nS1,Example,Tech,US,Active\n", "text/csv")},
        )
        assert denied.status_code == 403


def test_upload_validation_does_not_replace_rows(local_database):
    seed_database(force=True)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/data/upload",
            headers={"X-Demo-Role": "Analyst"},
            data={"dataset": "transactions"},
            files={"file": ("bad.csv", b"transaction_id,transaction_date,supplier_id,department,category,amount,currency,transaction_status\nTX-1,2026-01-05,SUP-0001,Finance,Technology,-1,USD,Posted\n", "text/csv")},
        )
        assert response.status_code == 422
        assert client.get("/api/v1/data/status").json()["datasets"]["transactions"] == 14_000


def test_valid_upload_replaces_only_the_selected_dataset(local_database):
    seed_database(force=True)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/data/upload",
            headers={"X-Demo-Role": "Analyst"},
            data={"dataset": "transactions"},
            files={"file": (
                "transactions.csv",
                b"Txn ID,Transaction Date,Vendor ID,Business Unit,Spend Category,Spend Amount,Currency Code,Payment Status\nTX-IMPORT,2026-01-05,SUP-0001,Finance,Technology,450.25,USD,Posted\n",
                "text/csv",
            )},
        )
        assert response.status_code == 200, response.text
        assert response.json()["rows_loaded"] == 1
        assert response.json()["column_mapping"]["amount"] == "Spend Amount"
        status = client.get("/api/v1/data/status").json()["datasets"]
        assert status == {"suppliers": 90, "transactions": 1, "invoices": 2400}


def test_xlsx_supplier_upload_is_supported(local_database):
    seed_database(force=True)
    workbook = BytesIO()
    pd.DataFrame([{
        "supplier_id": "SUP-XLSX", "supplier_name": "Example Supplier",
        "supplier_category": "Technology", "country": "United States", "supplier_status": "Active",
    }]).to_excel(workbook, index=False)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/data/upload",
            headers={"X-Demo-Role": "Analyst"},
            data={"dataset": "suppliers"},
            files={"file": ("suppliers.xlsx", workbook.getvalue(),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert response.status_code == 200
        assert response.json()["rows_loaded"] == 1
        assert client.get("/api/v1/data/status").json()["datasets"]["suppliers"] == 1

