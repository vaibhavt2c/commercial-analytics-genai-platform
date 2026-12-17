from datetime import date

from cagip.analytics import detect_anomalies, duplicate_invoices, forecast_spend, monthly_spend
from cagip.synthetic import build_synthetic_data, seed_database


def test_synthetic_scenarios_are_deterministic_and_present():
    first = build_synthetic_data(seed=7, supplier_count=30, transaction_count=800, invoice_count=300, today=date(2026, 12, 1))
    second = build_synthetic_data(seed=7, supplier_count=30, transaction_count=800, invoice_count=300, today=date(2026, 12, 1))
    assert first["transactions"].equals(second["transactions"])
    assert first["transactions"].amount.max() >= 27_500
    assert first["invoices"].duplicated(["supplier_id", "invoice_number"], keep=False).any()
    paid = first["invoices"].query("invoice_status == 'Paid'")
    assert (paid["payment_date"] > paid["due_date"]).sum() >= 120
    assert first["suppliers"][["country", "supplier_category"]].isna().any().any()


def test_seeded_database_has_explainable_anomalies_and_duplicate_pairs(local_database):
    seed_database(force=True, seed=10)
    alerts = detect_anomalies()
    assert len(alerts) >= 6
    assert alerts.reason.str.contains("above the typical").all()
    duplicates = duplicate_invoices()
    assert len(duplicates) >= 8
    history = monthly_spend()
    prediction, metrics = forecast_spend(history, 4)
    assert len(prediction) == 4
    assert (prediction.lower <= prediction.forecast).all()
    assert (prediction.forecast <= prediction.upper).all()
    assert metrics["mae"] >= 0

