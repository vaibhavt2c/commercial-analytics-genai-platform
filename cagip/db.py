from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import (
    Column, Integer, MetaData, Numeric, String, Table, Text, create_engine, func, select,
)
from sqlalchemy.engine import Engine

from cagip.settings import DATABASE_URL, ROOT

metadata = MetaData()

suppliers = Table(
    "suppliers", metadata,
    Column("supplier_id", String, primary_key=True),
    Column("supplier_name", String, nullable=False),
    Column("supplier_category", String, nullable=True),
    Column("country", String, nullable=True),
    Column("supplier_status", String, nullable=False),
)
transactions = Table(
    "transactions", metadata,
    Column("transaction_id", String, primary_key=True),
    Column("transaction_date", String, nullable=False, index=True),
    Column("supplier_id", String, nullable=False, index=True),
    Column("department", String, nullable=False),
    Column("category", String, nullable=False, index=True),
    Column("amount", Numeric(14, 2), nullable=False),
    Column("currency", String, nullable=False, default="USD"),
    Column("transaction_status", String, nullable=False),
)
invoices = Table(
    "invoices", metadata,
    Column("invoice_id", String, primary_key=True),
    Column("invoice_number", String, nullable=False, index=True),
    Column("supplier_id", String, nullable=False, index=True),
    Column("department", String, nullable=False),
    Column("invoice_date", String, nullable=False, index=True),
    Column("due_date", String, nullable=False),
    Column("invoice_amount", Numeric(14, 2), nullable=False),
    Column("invoice_status", String, nullable=False, index=True),
    Column("payment_date", String, nullable=True),
    Column("processing_days", Integer, nullable=False, default=0),
)
audit_events = Table(
    "audit_events", metadata,
    Column("event_id", Integer, primary_key=True, autoincrement=True),
    Column("event_time", String, nullable=False),
    Column("actor", String, nullable=False),
    Column("role", String, nullable=False),
    Column("action", String, nullable=False),
    Column("detail", Text, nullable=False),
)
anomaly_reviews = Table(
    "anomaly_reviews", metadata,
    Column("review_id", Integer, primary_key=True, autoincrement=True),
    Column("transaction_id", String, nullable=False),
    Column("status", String, nullable=False),
    Column("note", Text, nullable=False, default=""),
    Column("reviewed_by", String, nullable=False),
    Column("updated_at", String, nullable=False),
)
ingestion_runs = Table(
    "ingestion_runs", metadata,
    Column("run_id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", String, nullable=False),
    Column("dataset", String, nullable=False),
    Column("rows_loaded", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("message", Text, nullable=False),
)
reports = Table(
    "reports", metadata,
    Column("report_id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", String, nullable=False),
    Column("report_type", String, nullable=False),
    Column("period", String, nullable=False),
    Column("created_by", String, nullable=False),
    Column("content", Text, nullable=False),
)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    if DATABASE_URL.startswith("sqlite:///"):
        db_path = DATABASE_URL.removeprefix("sqlite:///")
        path = Path(db_path)
        if not path.is_absolute():
            path = ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        return create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False})
    return create_engine(DATABASE_URL, pool_pre_ping=True)


def init_db(engine: Engine | None = None) -> None:
    metadata.create_all(engine or get_engine())


def frame(table: Table, engine: Engine | None = None) -> pd.DataFrame:
    active_engine = engine or get_engine()
    with active_engine.connect() as connection:
        return pd.read_sql(select(table), connection)


def row_count(table: Table, engine: Engine | None = None) -> int:
    with (engine or get_engine()).connect() as connection:
        return int(connection.scalar(select(func.count()).select_from(table)) or 0)


def write_rows(table: Table, rows: list[dict[str, Any]], *, replace: bool = False, engine: Engine | None = None) -> int:
    active_engine = engine or get_engine()
    with active_engine.begin() as connection:
        if replace:
            connection.execute(table.delete())
        if rows:
            connection.execute(table.insert(), rows)
    return len(rows)


def insert_report(row: dict[str, Any], engine: Engine | None = None) -> int:
    active_engine = engine or get_engine()
    with active_engine.begin() as connection:
        result = connection.execute(reports.insert().values(**row))
        return int(result.inserted_primary_key[0])


def log_event(action: str, detail: str, actor: str = "demo.user", role: str = "Analyst") -> None:
    from datetime import datetime, timezone

    write_rows(audit_events, [{
        "event_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "actor": actor,
        "role": role,
        "action": action,
        "detail": detail[:1000],
    }])
