"""Database backups taken before a sign-out completes.

The dump is PostgreSQL's custom format, so it can be restored with
``pg_restore``. Each attempt is recorded in ``backup_log``, including a
failure: the administrator sees the reason on the override screen, and the
audit log records the override if they choose to continue without a backup.

Only the last ``MLETS_BACKUP_KEEP`` successful backups are kept. A pruned
backup's file is removed with its record.
"""

from __future__ import annotations

import os
import subprocess
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from .models import BackupLog


@dataclass(frozen=True)
class BackupOutcome:
    """The result of one backup attempt."""

    log: BackupLog
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.log.status == "success"


def _dump_command(path: Path) -> list[str]:
    db = settings.DATABASES["default"]
    command = [
        settings.MLETS_PG_DUMP,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--file",
        str(path),
        "--host",
        str(db["HOST"] or ""),
        "--port",
        str(db["PORT"] or "5432"),
        "--username",
        str(db["USER"] or ""),
        "--dbname",
        str(db["NAME"]),
    ]
    return [part for part in command if part != ""]


def create_backup(actor: str = "") -> BackupOutcome:
    """Take one backup. Never raises for a failed dump; the log carries it."""
    directory = Path(settings.MLETS_BACKUP_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = directory / f"mlets-{stamp}.dump"

    log = BackupLog.objects.create(
        started_at=timezone.now(),
        status="running",
        actor=actor,
        path=str(path),
    )

    env = os.environ.copy()
    password = settings.DATABASES["default"].get("PASSWORD")
    if password:
        env["PGPASSWORD"] = str(password)

    try:
        result = subprocess.run(
            _dump_command(path),
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
            check=False,
        )
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "pg_dump failed").strip()
            raise RuntimeError(message)
        if not path.exists():
            raise RuntimeError("pg_dump reported success but wrote no file")
        log.path = str(path)
        log.size_bytes = path.stat().st_size
        log.status = "success"
        log.finished_at = timezone.now()
        log.save()
        prune_backups()
        return BackupOutcome(log=log)
    except FileNotFoundError:
        error = (
            f"{settings.MLETS_PG_DUMP!r} was not found. Install the PostgreSQL "
            "client tools or set MLETS_PG_DUMP to its full path."
        )
    except Exception as exc:
        error = str(exc)

    # A partial dump is not a backup; do not leave it looking like one.
    with suppress(OSError):
        path.unlink(missing_ok=True)

    log.status = "failed"
    log.error = error
    log.finished_at = timezone.now()
    log.size_bytes = None
    log.save()
    return BackupOutcome(log=log, error=error)


def prune_backups(keep: int | None = None) -> int:
    """Delete all but the newest ``keep`` successful backups. Returns the count."""
    keep = settings.MLETS_BACKUP_KEEP if keep is None else keep
    successful = list(BackupLog.objects.filter(status="success").order_by("-started_at"))
    removed = 0
    for old in successful[keep:]:
        with suppress(OSError):
            Path(old.path).unlink(missing_ok=True)
        old.delete()
        removed += 1
    return removed
