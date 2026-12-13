"""Backups taken before sign-out."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings

from mlets.web.core.backup import BackupOutcome, create_backup, prune_backups
from mlets.web.core.models import BackupLog
from mlets.web.core.testing import CommunityConfiguredTestCase

PASSWORD = "correct-horse-battery-staple"


class LogoutBackupTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = get_user_model().objects.create_user(
            "operator", "operator@example.org", PASSWORD
        )
        self.client.force_login(self.user)

    @override_settings(MLETS_BACKUP_ON_LOGOUT=True)
    def test_a_successful_backup_lets_the_sign_out_complete(self):
        with patch(
            "mlets.web.config.views.create_backup",
            return_value=BackupOutcome(log=SimpleNamespace(status="success")),
        ) as mocked:
            response = self.client.post("/logout/")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)
        mocked.assert_called_once()

    @override_settings(MLETS_BACKUP_ON_LOGOUT=True)
    def test_a_failed_backup_stops_the_sign_out(self):
        with patch(
            "mlets.web.config.views.create_backup",
            return_value=BackupOutcome(
                log=SimpleNamespace(status="failed", path="/backups/one.dump"),
                error="disk is full",
            ),
        ):
            response = self.client.post("/logout/")

        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "disk is full", status_code=503)
        self.assertContains(response, "Continue signing out without a backup", status_code=503)
        self.assertIn("_auth_user_id", self.client.session)

    @override_settings(MLETS_BACKUP_ON_LOGOUT=True)
    def test_the_override_signs_out_and_is_audited(self):
        response = self.client.post(
            "/logout/", {"override": "yes", "reason": "disk is full"}
        )

        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT action, actor, after FROM audit_event "
                "WHERE action = 'backup.override' ORDER BY id DESC LIMIT 1"
            )
            action, actor, after = cursor.fetchone()
            self.assertEqual(action, "backup.override")
            self.assertEqual(actor, "operator")
            self.assertIn("disk is full", str(after))

    @override_settings(MLETS_BACKUP_ON_LOGOUT=False)
    def test_no_backup_is_taken_when_it_is_switched_off(self):
        with patch("mlets.web.config.views.create_backup") as mocked:
            response = self.client.post("/logout/")

        self.assertEqual(response.status_code, 302)
        mocked.assert_not_called()

    @override_settings(MLETS_BACKUP_ON_LOGOUT=False)
    def test_a_get_cannot_trigger_a_sign_out(self):
        response = self.client.get("/logout/")

        self.assertEqual(response.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)


class BackupRecordTests(CommunityConfiguredTestCase):
    @override_settings(MLETS_PG_DUMP="/nonexistent/pg_dump")
    def test_a_missing_pg_dump_is_recorded_as_a_failure(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(
            MLETS_BACKUP_DIR=directory
        ):
            outcome = create_backup(actor="operator")

        self.assertFalse(outcome.ok)
        self.assertIn("not found", outcome.error or "")
        log = BackupLog.objects.get(pk=outcome.log.pk)
        self.assertEqual(log.status, "failed")
        self.assertEqual(log.actor, "operator")
        self.assertTrue(log.error)

    def test_pruning_keeps_the_newest_and_removes_the_files(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index in range(3):
                path = Path(directory) / f"backup-{index}.dump"
                path.write_bytes(b"data")
                paths.append(path)
                BackupLog.objects.create(
                    started_at=datetime(2026, 1, index + 1, tzinfo=UTC),
                    finished_at=datetime(
                        2026, 1, index + 1, 0, 0, 1, tzinfo=UTC
                    ),
                    path=str(path),
                    size_bytes=4,
                    status="success",
                )

            removed = prune_backups(keep=1)

            self.assertEqual(removed, 2)
            self.assertEqual(BackupLog.objects.filter(status="success").count(), 1)
            self.assertFalse(paths[0].exists())
            self.assertFalse(paths[1].exists())
            self.assertTrue(paths[2].exists())
