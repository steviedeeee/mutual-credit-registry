"""The schema runner: a fresh database, an older one, and a repeat run.

These use their own schema, so they do not disturb the shared test schema.
"""

from __future__ import annotations

import psycopg
import pytest

from mlets.infra.schema import BASELINE, apply_schema, current_version, migrations

pytestmark = pytest.mark.integration

SCHEMA = "mlets_upgrade_test"


@pytest.fixture()
def fresh(dsn):
    with psycopg.connect(dsn) as admin:
        admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        admin.execute(f"CREATE SCHEMA {SCHEMA}")
        admin.commit()
    conn = psycopg.connect(dsn)
    conn.execute(f"SET search_path TO {SCHEMA}, public")
    yield conn
    conn.rollback()
    conn.close()
    with psycopg.connect(dsn) as admin:
        admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        admin.commit()


def _has_column(conn, table, column) -> bool:
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = %s AND column_name = %s)",
        (SCHEMA, table, column),
    ).fetchone()[0]


def test_migrations_are_numbered_from_two_without_gaps():
    found = migrations()
    assert [version for version, _, _ in found] == list(range(2, 2 + len(found)))


def test_a_fresh_database_gets_the_baseline_and_every_migration(fresh):
    with fresh.cursor() as cursor:
        applied = apply_schema(cursor)
        version = current_version(cursor)
    fresh.commit()

    assert applied == [1] + [v for v, _, _ in migrations()]
    assert version == applied[-1]
    assert _has_column(fresh, "community", "monthly_charge_policy_id")
    assert _has_column(fresh, "membership", "expires_on")
    assert _has_column(fresh, "membership", "role")


def test_an_older_database_is_upgraded_without_losing_data(fresh):
    # A database created before versioning: the baseline shape, no version table.
    fresh.execute(BASELINE.read_text())
    fresh.execute(
        "INSERT INTO community (slug, name, unit_name) VALUES ('kept', 'Kept', 'Units')"
    )
    fresh.commit()
    assert not _has_column(fresh, "community", "monthly_charge_policy_id")

    with fresh.cursor() as cursor:
        applied = apply_schema(cursor)
    fresh.commit()

    assert applied == [v for v, _, _ in migrations()]
    assert _has_column(fresh, "community", "monthly_charge_policy_id")
    assert fresh.execute("SELECT name FROM community WHERE slug = 'kept'").fetchone()[0] == "Kept"


def test_running_it_again_applies_nothing(fresh):
    with fresh.cursor() as cursor:
        apply_schema(cursor)
        applied_again = apply_schema(cursor)
    fresh.commit()

    assert applied_again == []
