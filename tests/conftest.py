"""Shared pytest fixtures.

Unit and property tests need no database. Integration tests need Postgres;
they are skipped automatically if none is reachable, so ``pytest`` still
works on a laptop without Docker.
"""

from __future__ import annotations

import os
import uuid

import pytest

from mlets.infra.db import Database
from mlets.infra.ledger_repo import LedgerRepository
from mlets.infra.schema import apply_schema

BASE_DSN = os.environ.get(
    "TEST_DATABASE_URL",
    os.environ.get("DATABASE_URL", "postgres://mlets:mlets@localhost:5432/mlets"),
)
TEST_SCHEMA = "mlets_test"


def _postgres_available(dsn: str) -> bool:
    import psycopg

    try:
        with psycopg.connect(dsn, connect_timeout=3):
            return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def dsn() -> str:
    if not _postgres_available(BASE_DSN):
        pytest.skip(f"Postgres not available at {BASE_DSN}")
    return BASE_DSN


@pytest.fixture(scope="session")
def database(dsn: str):
    """A Database bound to an isolated schema, created fresh for the run."""
    admin = Database(dsn)

    with admin.connection() as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE;")
        conn.execute(f"CREATE SCHEMA {TEST_SCHEMA};")
        conn.execute(f"SET search_path TO {TEST_SCHEMA}, public;")
        with conn.cursor() as cursor:
            apply_schema(cursor)
        conn.commit()

    sep = "&" if "?" in dsn else "?"
    scoped = f"{dsn}{sep}options=-csearch_path%3D{TEST_SCHEMA}%2Cpublic"
    db = Database(scoped)
    db.base_dsn = dsn  # type: ignore[attr-defined]

    yield db

    with admin.connection() as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE;")
        conn.commit()


@pytest.fixture()
def conn(database):
    """A connection whose work is rolled back at the end of the test."""
    with database.connection() as connection:
        yield connection
        connection.rollback()


@pytest.fixture()
def repo(conn) -> LedgerRepository:
    return LedgerRepository(conn)


@pytest.fixture()
def community(repo):
    # A unique slug per test: some tests commit, so data can outlive the
    # test's own transaction.
    return repo.create_community(
        slug=f"testville-{uuid.uuid4().hex[:8]}",
        name="Testville Mutual Credit",
        unit_name="Testville Credits",
        decimal_scale=2,
    )


@pytest.fixture()
def system_account(repo, community):
    """The community's own account — where charges are credited."""
    return repo.create_system_account(community.id, "Membership Fund")


@pytest.fixture()
def alice(repo, community):
    member = repo.create_member(
        member_number=f"A1-{uuid.uuid4().hex[:6]}",
        first_name="Alice",
        last_name="Anders",
        email="alice@example.org",
    )
    membership = repo.create_membership(
        community_id=community.id,
        member_id=member.id,
        member_number=member.member_number,
        account_name="Alice Anders",
    )
    return member, membership


@pytest.fixture()
def bob(repo, community):
    member = repo.create_member(
        member_number=f"B1-{uuid.uuid4().hex[:6]}",
        first_name="Bob",
        last_name="Brown",
        email="bob@example.org",
    )
    membership = repo.create_membership(
        community_id=community.id,
        member_id=member.id,
        member_number=member.member_number,
        account_name="Bob Brown",
    )
    return member, membership
