"""Applying and upgrading the domain schema.

``db/schema.sql`` is the baseline: version 1, the shape of a fresh database.
Every later change is a new numbered file in ``db/migrations/``, applied once,
in order. A migration is never edited after it has been applied; a correction
is a further migration.

A database that already has the community table but no version record was
created before versioning existed, so it is treated as version 1 and only the
migrations after that are applied.

The runner takes a DB-API cursor, so the same code serves the Django
management command, the Django test runner and the pytest fixtures.
"""

from __future__ import annotations

import re
from pathlib import Path

from mlets.domain.errors import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[3]
BASELINE = REPO_ROOT / "db" / "schema.sql"
MIGRATIONS = REPO_ROOT / "db" / "migrations"
BASELINE_VERSION = 1

_NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")

VERSION_TABLE = """
CREATE TABLE IF NOT EXISTS schema_version (
    version     integer PRIMARY KEY,
    name        text NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT now()
);
"""


def migrations() -> list[tuple[int, str, Path]]:
    """Every migration file, in version order, checked for gaps and duplicates."""
    found: list[tuple[int, str, Path]] = []
    if MIGRATIONS.exists():
        for path in MIGRATIONS.glob("*.sql"):
            match = _NAME.match(path.name)
            if match is None:
                raise ValidationError(f"migration {path.name} must be named NNNN_name.sql")
            found.append((int(match.group(1)), match.group(2), path))
    found.sort()
    expected = list(range(BASELINE_VERSION + 1, BASELINE_VERSION + 1 + len(found)))
    if [version for version, _, _ in found] != expected:
        raise ValidationError(
            "migrations must be numbered consecutively from "
            f"{BASELINE_VERSION + 1}; found {[v for v, _, _ in found]}"
        )
    return found


def _scalar(cursor) -> object:
    row = cursor.fetchone()
    if isinstance(row, dict):
        return next(iter(row.values()))
    return row[0]


def _exists(cursor, name: str) -> bool:
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [name])
    return bool(_scalar(cursor))


def current_version(cursor) -> int:
    """The highest applied version, or 0 for an empty database."""
    if _exists(cursor, "schema_version"):
        cursor.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_version")
        return int(_scalar(cursor))
    if _exists(cursor, "community"):
        return BASELINE_VERSION
    return 0


def _record(cursor, version: int, name: str) -> None:
    cursor.execute(
        "INSERT INTO schema_version (version, name) VALUES (%s, %s)",
        [version, name],
    )


def apply_schema(cursor) -> list[int]:
    """Bring the database up to the newest version. Returns the versions applied.

    Safe to run more than once: an up-to-date database applies nothing.
    The caller owns the transaction and must commit.
    """
    applied: list[int] = []
    have = current_version(cursor)

    if have == 0:
        cursor.execute(VERSION_TABLE)
        cursor.execute(BASELINE.read_text())
        _record(cursor, BASELINE_VERSION, "baseline")
        applied.append(BASELINE_VERSION)
        have = BASELINE_VERSION
    elif not _exists(cursor, "schema_version"):
        cursor.execute(VERSION_TABLE)
        _record(cursor, BASELINE_VERSION, "baseline (pre-versioning)")

    for version, name, path in migrations():
        if version <= have:
            continue
        cursor.execute(path.read_text())
        _record(cursor, version, name)
        applied.append(version)
    return applied
