"""Web tests for the Account Holder's Agreement and the side-letter."""

from __future__ import annotations

import re
from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection as django_connection

from mlets.web.core.testing import CommunityConfiguredTestCase


def text_of(html: str) -> str:
    """The words a member would actually read.

    Templates wrap phrases in markup and line-wrap them, so assertions are
    made against the plain text rather than the source.
    """
    stripped = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", stripped)


#: The amendment to clause 6, in the words the members will sign.
AMENDED_CLAUSE_6 = (
    "for the convenience of pricing only",
    "not convertible into national currency and is not redeemable",
    "no obligation to exchange internal currency for national currency",
    "no member acquires any right to national currency in respect of any balance",
    "creates no entitlement to internal currency",
)

#: The original clause 6, which must survive only as the opening words.
ORIGINAL_CLAUSE_6 = (
    "One Unit of internal currency is considered to represent the nearest "
    "equivalent of one National Unit of currency"
)


class AgreementTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)

    def test_the_agreement_carries_the_amended_clause_six(self):
        response = self.client.get("/agreements/account-holders-agreement/")

        self.assertEqual(response.status_code, 200)
        content = text_of(response.content.decode())
        for phrase in AMENDED_CLAUSE_6:
            self.assertIn(phrase, content)

    def test_the_original_clause_six_survives_as_the_opening_words(self):
        response = self.client.get("/agreements/account-holders-agreement/")

        content = text_of(response.content.decode())
        self.assertIn(ORIGINAL_CLAUSE_6, content)
        # The parity statement must not stand alone as the whole clause.
        self.assertIn("for the convenience of pricing only", content)

    def test_all_thirteen_clauses_are_present(self):
        response = self.client.get("/agreements/account-holders-agreement/")

        content = text_of(response.content.decode())
        for marker in (
            "information exchange that supports trading",
            "Noticeboard",
            "or by the Administration applying service charges",
            "maintaining a balance of zero in the system as a whole",
            "The Trustee may decline to record",
            "Any account holder may know the trading number",
            "recording their internal currency income for tax purposes",
            "not responsible for the quality of goods or services",
            "levy charges on member's accounts",
            "returning their balance to zero",
            "collective debt of the LETS membership",
            "make up their commitment to the community",
        ):
            self.assertIn(marker, content)

    def test_the_agreement_can_be_rendered_as_a_pdf(self):
        response = self.client.get("/agreements/account-holders-agreement/?format=pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertGreater(len(response.content), 5000)

    def test_the_agreement_requires_a_signed_in_user(self):
        self.client.logout()
        response = self.client.get("/agreements/account-holders-agreement/")
        self.assertEqual(response.status_code, 302)


class SideLetterTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)

    def test_the_side_letter_names_the_member(self):
        response = self.client.get(f"/agreements/side-letter/{self.alice.id}/")

        self.assertEqual(response.status_code, 200)
        content = text_of(response.content.decode())
        self.assertIn("Alice", content)
        self.assertIn("A1", content)

    def test_the_side_letter_states_the_currency_position(self):
        response = self.client.get(f"/agreements/side-letter/{self.alice.id}/")

        content = text_of(response.content.decode())
        for phrase in (
            "not convertible into national currency and is not redeemable",
            "no obligation to exchange",
            "not a deposit",
            "unit of account",
            "not a payment instrument",
            "the Agreement prevails",
        ):
            self.assertIn(phrase, content)

    def test_the_side_letter_can_be_rendered_as_a_pdf(self):
        response = self.client.get(f"/agreements/side-letter/{self.alice.id}/?format=pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_a_side_letter_for_an_unknown_member_is_not_found(self):
        response = self.client.get(
            "/agreements/side-letter/00000000-0000-0000-0000-000000000000/"
        )
        self.assertEqual(response.status_code, 404)


class DashboardTests(CommunityConfiguredTestCase):
    """The home page's summary figures."""

    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)

    def test_turnover_shows_the_amount_traded(self):
        """A balanced payment sums to zero; turnover is its positive legs."""
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get("/c/test-community/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "25.00")

    def test_the_dashboard_offers_to_close_the_current_period(self):
        today = date.today()
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO period (community_id, label, opens_on, closes_on, status)
                VALUES (%s, 'This month', %s, %s, 'open')
                """,
                [self.community_id(), today.replace(day=1), today],
            )

        response = self.client.get("/c/test-community/")

        self.assertContains(response, "Close Period End")
        self.assertContains(response, "This month")
