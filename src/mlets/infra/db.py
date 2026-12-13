"""Postgres access helpers.

Deliberately ORM-free and framework-free: this layer speaks SQL directly so
that the whole ledger stack can be developed and tested before committing to
a web framework. When a framework is chosen, this module is the seam that
gets replaced (or wrapped).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

DEFAULT_DSN = os.environ.get(
    "DATABASE_URL", "postgres://mlets:mlets@localhost:5432/mlets"
)

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "db" / "schema.sql"


class Database:
    """A thin wrapper around a psycopg connection."""

    def __init__(self, dsn: str = DEFAULT_DSN) -> None:
        self.dsn = dsn

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection]:
        conn = psycopg.connect(self.dsn, row_factory=dict_row)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[psycopg.Connection]:
        """Run a block inside one transaction.

        The deferred constraint triggers only fire at COMMIT, so the whole
        posting must happen inside this block for the balance check to be
        meaningful.
        """
        with self.connection() as conn, conn.transaction():
            yield conn

    def apply_schema(self, schema_path: Path | None = None) -> None:
        """Create the schema from db/schema.sql. Idempotent enough for dev."""
        sql = (schema_path or SCHEMA_PATH).read_text()
        with self.connection() as conn:
            conn.execute(sql)
            conn.commit()

    def reset(self, schema_path: Path | None = None) -> None:
        """Drop and recreate everything. Development and test only."""
        sql = (schema_path or SCHEMA_PATH).read_text()
        with self.connection() as conn:
            conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
            conn.execute(sql)
            conn.commit()


def truncate_all(conn: psycopg.Connection) -> None:
    """Empty every table. Used between tests."""
    tables = (
        "idempotency_record",
        "audit_event",
        "announcement",
        "listing",
        "listing_category",
        "period_balance",
        "charge_run_item",
        "charge_run",
        "charge_policy",
        "acknowledgement",
        "payment_line",
        "payment",
        "period",
        "account_balance",
        "membership",
        "ledger_account",
        "member",
        "community",
    )
    conn.execute(f"TRUNCATE {', '.join(tables)} CASCADE;")
    conn.commit()
