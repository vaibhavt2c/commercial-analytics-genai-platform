from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any

import pandas as pd
from sqlalchemy import MetaData, Table, create_engine, inspect, select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError

from cagip.ingestion import MAX_UPLOAD_ROWS

SYSTEM_SCHEMAS = {
    "information_schema", "pg_catalog", "pg_toast", "sys", "mysql", "performance_schema",
}
MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_SOURCE_COLUMNS = 200


class SourceDatabaseError(ValueError):
    pass


@dataclass(frozen=True)
class SourceTable:
    name: str
    schema: str | None
    is_view: bool = False

    @property
    def label(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name

    @property
    def kind(self) -> str:
        return "view" if self.is_view else "table"


def _engine(database_url: str) -> Engine:
    if not database_url.strip():
        raise SourceDatabaseError("Set CAGIP_SOURCE_DATABASE_URL in the environment or Streamlit secrets.")
    try:
        url = make_url(database_url)
        if url.get_backend_name() == "sqlite":
            if not url.database or url.database == ":memory:":
                raise SourceDatabaseError("SQLite source connections must point to an existing database file.")
            path = Path(url.database)
            if not path.is_absolute():
                path = Path.cwd() / path
            if not path.is_file():
                raise SourceDatabaseError("The configured SQLite source file does not exist.")
            return create_engine(
                url,
                creator=lambda: sqlite3.connect(
                    f"{path.resolve().as_uri()}?mode=ro",
                    uri=True,
                    check_same_thread=False,
                ),
                pool_pre_ping=True,
            )
        return create_engine(url, pool_pre_ping=True)
    except (SQLAlchemyError, ImportError, ModuleNotFoundError) as exc:
        raise SourceDatabaseError(
            "Could not initialize the source database driver. Check the SQLAlchemy URL and install its driver."
        ) from exc


def _schemas(engine: Engine, inspector: Any) -> list[str | None]:
    try:
        schemas = inspector.get_schema_names()
    except NotImplementedError:
        return [inspector.default_schema_name]
    if engine.dialect.name in {"sqlite", "mysql", "mariadb"}:
        default = inspector.default_schema_name
        return [default] if default else [None]
    visible = [schema for schema in schemas if schema.lower() not in SYSTEM_SCHEMAS]
    default = inspector.default_schema_name
    if default and default.lower() not in SYSTEM_SCHEMAS and default not in visible:
        visible.insert(0, default)
    return sorted(set(visible))


def list_source_tables(database_url: str) -> list[SourceTable]:
    engine = _engine(database_url)
    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            tables: list[SourceTable] = []
            for schema in _schemas(engine, inspector):
                tables.extend(
                    SourceTable(name=name, schema=schema)
                    for name in inspector.get_table_names(schema=schema)
                )
                tables.extend(
                    SourceTable(name=name, schema=schema, is_view=True)
                    for name in inspector.get_view_names(schema=schema)
                )
            return sorted(tables, key=lambda source: (source.label.casefold(), source.is_view))
    except (SQLAlchemyError, ImportError, ModuleNotFoundError) as exc:
        raise SourceDatabaseError(
            "Could not inspect the source database. Verify connectivity and read permissions."
        ) from exc
    finally:
        engine.dispose()


def read_source_table(database_url: str, source: SourceTable) -> pd.DataFrame:
    engine = _engine(database_url)
    try:
        metadata = MetaData()
        table = Table(source.name, metadata, schema=source.schema, autoload_with=engine)
        if len(table.columns) > MAX_SOURCE_COLUMNS:
            raise SourceDatabaseError(
                f"Source has more than the {MAX_SOURCE_COLUMNS}-column import limit."
            )
        query = select(table).limit(MAX_UPLOAD_ROWS + 1)
        with engine.connect() as connection:
            result = connection.execute(query)
            rows = []
            estimated_bytes = 0
            while batch := result.fetchmany(1000):
                for row in batch:
                    record = dict(row._mapping)
                    if len(rows) >= MAX_UPLOAD_ROWS:
                        raise SourceDatabaseError(
                            f"Source exceeds the {MAX_UPLOAD_ROWS:,}-row import limit. Filter the source table or view first."
                        )
                    estimated_bytes += sum(
                        len(value) if isinstance(value, bytes) else len(str(value).encode("utf-8"))
                        for value in record.values()
                        if value is not None
                    )
                    if estimated_bytes > MAX_SOURCE_BYTES:
                        raise SourceDatabaseError(
                            "Source exceeds the 25 MB estimated import limit. Filter the source table or view first."
                        )
                    rows.append(record)
        return pd.DataFrame.from_records(
            rows,
            columns=table.columns.keys(),
        )
    except SourceDatabaseError:
        raise
    except (SQLAlchemyError, ImportError, ModuleNotFoundError) as exc:
        raise SourceDatabaseError(
            f"Could not read the selected source {source.kind}. Verify it still exists and is readable."
        ) from exc
    finally:
        engine.dispose()
