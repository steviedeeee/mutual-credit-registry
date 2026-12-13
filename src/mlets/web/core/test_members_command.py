"""The create_member command, used for onboarding and for local testing."""

from __future__ import annotations

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection as django_connection

from mlets.web.core.testing import CommunityConfiguredTestCase


class CreateMemberCommandTests(CommunityConfiguredTestCase):
    def _create(self, *args):
        out = StringIO()
        call_command("create_member", *args, stdout=out)
        return out.getvalue()

    def test_it_creates_the_member_the_membership_and_the_account(self):
        output = self._create(
            "--community", self.slug,
            "--number", "M9",
            "--first", "Mia",
            "--last", "Mason",
            "--email", "mia@example.org",
        )

        self.assertIn("Member M9 created", output)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT id, email FROM member WHERE member_number = 'M9'")
            member_id, email = cursor.fetchone()
            cursor.execute(
                "SELECT account_id FROM membership WHERE member_id = %s AND community_id = %s",
                [member_id, self.community_id()],
            )
            account_id = cursor.fetchone()[0]
            cursor.execute(
                "SELECT count(*) FROM ledger_account WHERE id = %s AND kind = 'member'",
                [account_id],
            )
            self.assertEqual(cursor.fetchone()[0], 1)
        self.assertEqual(email, "mia@example.org")

    def test_it_can_create_a_login_for_the_member(self):
        self._create(
            "--community", self.slug,
            "--number", "M10",
            "--first", "Moe",
            "--username", "moe",
            "--password", "a-long-password",
        )

        user = get_user_model().objects.get(username="moe")
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT id FROM member WHERE member_number = 'M10'")
            member_id = cursor.fetchone()[0]
        self.assertEqual(str(user.member), str(member_id))
        self.assertEqual(user.role, "member")

    def test_it_refuses_a_duplicate_member_number(self):
        self._create("--community", self.slug, "--number", "M11", "--first", "One")

        with self.assertRaises(CommandError):
            self._create("--community", self.slug, "--number", "M11", "--first", "Two")

    def test_it_refuses_a_login_without_a_password(self):
        with self.assertRaises(CommandError):
            self._create(
                "--community", self.slug,
                "--number", "M12",
                "--username", "nopass",
            )
