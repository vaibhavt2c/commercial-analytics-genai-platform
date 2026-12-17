import pandas as pd

from cagip.db import frame, transactions
from cagip.ingestion import detect_dataset, ingest_dataframe, prepare_dataset_frame, suggest_column_mapping


def _transaction_export():
    return pd.DataFrame([{
        "Txn ID": "TX-ALIAS-1",
        "Transaction Date": "2026-03-10",
        "Vendor ID": "SUP-1",
        "Business Unit": "Operations",
        "Spend Category": "Travel",
        "Spend Amount": "1,250.50",
        "Currency Code": "USD",
        "Payment Status": "Posted",
    }])


def test_brain_engine_detects_dataset_and_common_header_aliases():
    source = _transaction_export()

    detected, scores = detect_dataset(source)
    suggestions = suggest_column_mapping("transactions", source)
    prepared = prepare_dataset_frame(
        "transactions",
        source,
        {field: match["source"] for field, match in suggestions.items()},
    )

    assert detected == "transactions"
    assert scores["transactions"] == 100
    assert suggestions["supplier_id"]["source"] == "Vendor ID"
    assert suggestions["amount"]["source"] == "Spend Amount"
    assert prepared.loc[0, "amount"] == 1250.5
    assert prepared.loc[0, "transaction_date"] == "2026-03-10"


def test_import_uses_detected_mapping_and_replaces_target_dataset(local_database):
    result = ingest_dataframe("transactions", _transaction_export(), source_name="ERP export.csv")

    loaded = frame(transactions, local_database)
    assert result["rows_loaded"] == 1
    assert result["column_mapping"]["transaction_id"] == "Txn ID"
    assert loaded.loc[0, "transaction_id"] == "TX-ALIAS-1"
    assert float(loaded.loc[0, "amount"]) == 1250.5


def test_manual_mapping_cannot_reuse_one_source_column():
    source = _transaction_export()
    mapping = {
        "transaction_id": "Txn ID",
        "transaction_date": "Transaction Date",
        "supplier_id": "Vendor ID",
        "department": "Business Unit",
        "category": "Business Unit",
        "amount": "Spend Amount",
        "currency": "Currency Code",
        "transaction_status": "Payment Status",
    }

    try:
        prepare_dataset_frame("transactions", source, mapping)
    except ValueError as exc:
        assert "only be mapped to one target field" in str(exc)
    else:
        raise AssertionError("Duplicate source mappings should be rejected.")
