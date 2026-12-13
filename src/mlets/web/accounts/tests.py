"""Web tests for the member roster and statements."""

from __future__ import annotations

from django.contrib.auth import get_user_model

from mlets.web.core.testing import CommunityConfiguredTestCase


class LoggedInTestCase(CommunityConfiguredTestCase):
    """A community test case with an administrator signed in."""

    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)


class MemberListTests(LoggedInTestCase):
    def test_the_roster_shows_every_member_and_their_balance(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get("/members/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice")
        self.assertContains(response, "Bob")
        self.assertContains(response, "A1")

    def test_the_roster_can_be_searched(self):
        response = self.client.get("/members/?q=Alice")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice")
        self.assertNotContains(response, "Bobson")

    def test_an_unauthenticated_visitor_is_sent_to_the_login_page(self):
        self.client.logout()
        response = self.client.get("/members/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])


class MemberStatementTests(LoggedInTestCase):
    def test_the_statement_lists_the_transactions(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get(f"/members/{self.alice.id}/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bread")
        self.assertContains(response, "-25.00")

    def test_a_balance_is_shown_as_a_debt_when_negative(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get(f"/members/{self.alice.id}/")

        self.assertContains(response, "debt")
