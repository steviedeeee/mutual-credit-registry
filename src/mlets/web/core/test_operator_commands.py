"""The operator commands: system analysis, audit view and manual backup."""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError

from mlets.web.core.testing import CommunityConfiguredTestCase


class SystemAnalysisTests(CommunityConfiguredTestCase):
    def test_a_clean_community_balances(self):
        output = StringIO()

        call_command("system_analysis", stdout=output)

        text = output.getvalue()
        self.assertIn("System analysis: 0.00", text)
        self.assertIn("Payments: 0", text)

    def test_a_payment_still_balances(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")
        output = StringIO()

        call_command("system_analysis", stdout=output)

        text = output.getvalue()
        self.assertIn("Payments: 1", text)
        self.assertIn("Members in credit: 1", text)
        self.assertIn("Members in debt:   1", text)
        self.assertIn("System analysis: 0.00", text)

    def test_an_unknown_community_is_an_error(self):
        with self.assertRaises(CommandError):
            call_command("system_analysis", "--community", "no-such-community")


class ShowAuditTests(CommunityConfiguredTestCase):
    def test_a_payment_appears_in_the_audit_log(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")
        output = StringIO()

        call_command("show_audit", stdout=output)

        text = output.getvalue()
        self.assertIn("payment.posted", text)
        self.assertIn("test", text)

    def test_the_action_filter_narrows_the_view(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")
        output = StringIO()

        call_command("show_audit", "--action", "membership", stdout=output)

        self.assertIn("No audit events matched", output.getvalue())

    def test_the_limit_is_applied(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")
        self.post_payment(self.bob, self.alice, 500, "eggs")
        output = StringIO()

        call_command("show_audit", "--limit", "1", stdout=output)

        self.assertEqual(output.getvalue().count("payment.posted"), 1)


class BackupCommandTests(CommunityConfiguredTestCase):
    def test_a_successful_backup_is_reported(self):
        outcome = SimpleNamespace(
            ok=True,
            log=SimpleNamespace(path="/backups/one.dump", size_bytes=1234),
        )
        output = StringIO()

        with patch(
            "mlets.web.core.management.commands.backup_database.create_backup",
            return_value=outcome,
        ):
            call_command("backup_database", stdout=output)

        self.assertIn("/backups/one.dump", output.getvalue())
        self.assertIn("1234", output.getvalue())

    def test_a_failed_backup_exits_non_zero(self):
        outcome = SimpleNamespace(ok=False, error="pg_dump is missing", log=None)

        with patch(
            "mlets.web.core.management.commands.backup_database.create_backup",
            return_value=outcome,
        ), self.assertRaises(CommandError):
            call_command("backup_database")
