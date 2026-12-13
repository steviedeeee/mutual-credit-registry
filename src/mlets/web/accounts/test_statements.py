"""Statements of Account and account certificates."""

from __future__ import annotations

from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection

from mlets.web.core.testing import CommunityConfiguredTestCase


class StatementTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "statement-admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)
        self.post_payment(self.alice, self.bob, 2500, "bread", when=date(2026, 3, 1))
        self.post_payment(self.bob, self.alice, 1000, "eggs", when=date(2026, 3, 10))
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO period (community_id, label, opens_on, closes_on)
                VALUES (%s, 'March 2026', '2026-03-01', '2026-03-31')
                RETURNING id
                """,
                [self.community_id()],
            )
            self.period_id = cursor.fetchone()[0]

    def test_the_statement_page_shows_the_period_rows(self):
        response = self.client.get(
            f"/members/{self.alice.id}/statement/?period={self.period_id}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Statement of Account")
        self.assertContains(response, "March 2026")
        self.assertContains(response, "bread")
        self.assertContains(response, "eggs")
        self.assertContains(response, "B1 — Bob Bobson")
        self.assertContains(response, "Brought forward")
        self.assertContains(response, "Carried forward")
        self.assertContains(response, "30 days")

    def test_the_period_statement_carries_the_running_balance(self):
        response = self.client.get(
            f"/members/{self.alice.id}/statement/?period={self.period_id}"
        )

        # Alice pays 25.00, then receives 10.00; she closes at -15.00.
        self.assertContains(response, "-25.00")
        self.assertContains(response, "-15.00")
        self.assertContains(response, "10.00")

    def test_the_statement_csv_uses_the_same_rows(self):
        response = self.client.get(
            f"/members/{self.alice.id}/statement/?period={self.period_id}&format=csv"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        text = response.content.decode()
        self.assertIn("Statement of Account", text)
        self.assertIn("Brought forward", text)
        self.assertIn("B1 — Bob Bobson", text)
        self.assertIn("-25.00", text)
        self.assertIn("Carried forward", text)
        self.assertIn("Lifetime totals", text)
        self.assertIn("30 days", text)

    def test_the_statement_pdf_is_a_pdf(self):
        response = self.client.get(
            f"/members/{self.alice.id}/statement/?period={self.period_id}&format=pdf"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_all_transactions_is_available(self):
        response = self.client.get(
            f"/members/{self.alice.id}/statement/?period=all&format=csv"
        )

        self.assertIn("To date", response.content.decode())

    def test_a_member_may_see_their_own_statement(self):
        member_login = get_user_model().objects.create_user(
            "alice-login", "alice@example.org", "a-long-password-123",
            member=self.alice_member.id,
        )
        self.client.force_login(member_login)

        response = self.client.get(f"/members/{self.alice.id}/statement/")

        self.assertEqual(response.status_code, 200)

    def test_a_member_cannot_see_another_members_statement(self):
        member_login = get_user_model().objects.create_user(
            "alice-login", "alice@example.org", "a-long-password-123",
            member=self.alice_member.id,
        )
        self.client.force_login(member_login)

        response = self.client.get(f"/members/{self.bob.id}/statement/")

        self.assertEqual(response.status_code, 403)

    def test_the_certificate_shows_balance_and_turnover(self):
        response = self.client.get(f"/members/{self.alice.id}/certificate/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Certificate of Account")
        self.assertContains(response, "-15.00")
        self.assertContains(response, "35.00")

    def test_the_certificate_is_available_as_csv_and_pdf(self):
        csv_response = self.client.get(
            f"/members/{self.alice.id}/certificate/?format=csv"
        )
        pdf_response = self.client.get(
            f"/members/{self.alice.id}/certificate/?format=pdf"
        )

        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("Trading number", csv_response.content.decode())
        self.assertIn("Balance", csv_response.content.decode())
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))
