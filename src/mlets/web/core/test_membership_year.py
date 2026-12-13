"""The calendar membership year."""

from __future__ import annotations

import json
from datetime import date

from django.core.management import call_command
from django.db import connection

from mlets.web.core.testing import CommunityConfiguredTestCase


class MembershipYearTests(CommunityConfiguredTestCase):
    def _create(self, opened_on: date):
        conn = self.repo_connection()
        try:
            from mlets.infra.ledger_repo import LedgerRepository

            repo = LedgerRepository(conn)
            with conn.transaction():
                member = repo.create_member(
                    member_number="Y1",
                    first_name="Year",
                    last_name="Tester",
                )
                return repo.create_membership(
                    community_id=str(self.community_id()),
                    member_id=str(member.id),
                    member_number="Y1",
                    opened_on=opened_on,
                )
        finally:
            conn.close()

    def test_a_membership_expires_at_the_end_of_the_join_year(self):
        membership = self._create(date(2026, 3, 1))

        self.assertEqual(membership.expires_on, date(2026, 12, 31))

    def test_a_december_join_expires_at_the_end_of_the_following_year(self):
        membership = self._create(date(2026, 12, 3))

        self.assertEqual(membership.expires_on, date(2027, 12, 31))

    def test_expiry_is_listed_but_not_written_on_a_dry_run(self):
        membership = self._create(date(2025, 2, 1))

        call_command("expire_memberships", "--on", "2026-01-15")

        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM membership WHERE id = %s", [membership.id])
            self.assertEqual(cursor.fetchone()[0], "active")

    def test_expiry_is_recorded_with_apply(self):
        membership = self._create(date(2025, 2, 1))

        call_command("expire_memberships", "--apply", "--on", "2026-01-15")

        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM membership WHERE id = %s", [membership.id])
            self.assertEqual(cursor.fetchone()[0], "expired")
            cursor.execute(
                "SELECT action, after FROM audit_event "
                "WHERE object_id = %s ORDER BY id DESC LIMIT 1",
                [str(membership.id)],
            )
            action, after = cursor.fetchone()
            self.assertEqual(action, "membership.expired")
            self.assertEqual(json.loads(after)["status"], "expired")

    def test_a_current_membership_is_not_expired(self):
        membership = self._create(date(2026, 2, 1))

        call_command("expire_memberships", "--apply", "--on", "2026-01-15")

        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM membership WHERE id = %s", [membership.id])
            self.assertEqual(cursor.fetchone()[0], "active")

    def test_the_statement_page_shows_the_expiry_date(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(
            get_user_model().objects.create_superuser(
                "year-admin", "year@example.org", "a-long-password-123"
            )
        )

        response = self.client.get(f"/members/{self.alice.id}/")

        self.assertContains(response, "expires")
        self.assertContains(response, "31 Dec 2027")
