"""Database access for the web layer.

Two kinds of connection are in play:

* **Django's** — for reads that the ORM can express, and for its own tables.
* **The domain's** — a plain psycopg connection handed to
  :class:`mlets.infra.ledger_repo.LedgerRepository` for anything that writes
  to the ledger.

Writes go through the domain layer so that its rules and the database's
constraints both apply. This module never writes to the ledger itself.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from django.conf import settings
from django.db import connection as django_connection
from psycopg.rows import dict_row

from mlets.infra.ledger_repo import LedgerRepository

# ---------------------------------------------------------------------
# Django's connection, with dict-shaped rows
# ---------------------------------------------------------------------


def query_all(sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    """Run a query and return rows as dictionaries."""
    with django_connection.cursor() as cursor:
        cursor.execute(sql, list(params or []))
        columns = [c.name for c in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def query_one(sql: str, params: Sequence[Any] | None = None) -> dict | None:
    """Run a query and return the first row as a dictionary, or None."""
    with django_connection.cursor() as cursor:
        cursor.execute(sql, list(params or []))
        columns = [c.name for c in cursor.description]
        row = cursor.fetchone()
        return dict(zip(columns, row, strict=True)) if row else None


# ---------------------------------------------------------------------
# The domain's connection
# ---------------------------------------------------------------------


def dsn() -> str:
    """Build a connection string from the Django database settings."""
    db = settings.DATABASES["default"]
    return (
        f"host={db['HOST']} port={db['PORT']} dbname={db['NAME']} "
        f"user={db['USER']} password={db['PASSWORD']}"
    )


@contextmanager
def ledger_repo() -> Iterator[LedgerRepository]:
    """A repository on its own connection, inside one transaction.

    The transaction matters: the balance constraint is a deferred trigger,
    so it only runs when the transaction commits.
    """
    conn = psycopg.connect(dsn(), row_factory=dict_row)
    try:
        with conn.transaction():
            yield LedgerRepository(conn)
    finally:
        conn.close()


@contextmanager
def raw_connection() -> Iterator[psycopg.Connection]:
    """A plain psycopg connection, for reads the ORM does not cover."""
    conn = psycopg.connect(dsn(), row_factory=dict_row)
    try:
        yield conn
    finally:
        conn.close()
