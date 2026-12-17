import pytest
from sqlalchemy import create_engine, text

import cagip.sources as sources
from cagip.sources import SourceDatabaseError, list_source_tables, read_source_table


def _create_source_database(path):
    database_url = f"sqlite:///{path.as_posix()}"
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE spend_export (transaction_id TEXT, transaction_date TEXT, amount REAL)"
        ))
        connection.execute(text(
            "INSERT INTO spend_export VALUES ('TX-1', '2026-03-10', 1250.5), "
            "('TX-2', '2026-03-11', 980.0)"
        ))
        connection.execute(text(
            "CREATE VIEW spend_view AS SELECT transaction_id, amount FROM spend_export"
        ))
    engine.dispose()
    return database_url


def test_source_database_discovers_and_reads_table_read_only(tmp_path):
    database_url = _create_source_database(tmp_path / "source.db")

    tables = list_source_tables(database_url)
    selected = next(table for table in tables if table.name == "spend_export")
    data = read_source_table(database_url, selected)

    assert selected.kind == "table"
    assert data["transaction_id"].tolist() == ["TX-1", "TX-2"]
    assert data["amount"].tolist() == [1250.5, 980.0]
    source_view = next(table for table in tables if table.name == "spend_view")
    assert source_view.kind == "view"
    assert read_source_table(database_url, source_view)["transaction_id"].tolist() == ["TX-1", "TX-2"]


def test_source_database_rejects_tables_over_row_limit(tmp_path, monkeypatch):
    database_url = _create_source_database(tmp_path / "large-source.db")
    selected = next(table for table in list_source_tables(database_url) if table.name == "spend_export")
    monkeypatch.setattr(sources, "MAX_UPLOAD_ROWS", 1)

    with pytest.raises(SourceDatabaseError, match="row import limit"):
        read_source_table(database_url, selected)


def test_missing_sqlite_source_does_not_create_a_database_file(tmp_path):
    missing_file = tmp_path / "missing.db"
    database_url = f"sqlite:///{missing_file.as_posix()}"

    with pytest.raises(SourceDatabaseError, match="does not exist"):
        list_source_tables(database_url)

    assert not missing_file.exists()
