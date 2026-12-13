"""The member PWA and its JSON API."""

from __future__ import annotations

import json
from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection

from mlets.web.core.testing import CommunityConfiguredTestCase
from mlets.web.listings.models import Announcement

PASSWORD = "a-long-password-123"


class PwaTestCase(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = get_user_model().objects.create_user(
            "alice-app",
            "alice@example.org",
            PASSWORD,
            member=self.alice_member.id,
            membership=self.alice.id,
        )
        self.client.force_login(self.user)

    def _json(self, response):
        return json.loads(response.content.decode())


class ApiTests(PwaTestCase):
    def test_me_returns_the_members_own_account(self):
        response = self.client.get("/api/c/test-community/me")

        self.assertEqual(response.status_code, 200)
        data = self._json(response)
        self.assertEqual(data["membership"]["member_number"], "A1")
        self.assertEqual(data["member"]["first_name"], "Alice")
        self.assertEqual(data["balance_minor"], 0)

    def test_an_anonymous_api_request_is_not_redirected(self):
        self.client.logout()

        response = self.client.get("/api/c/test-community/me")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self._json(response)["error"], "Sign in required.")

    def test_a_login_from_another_community_is_refused(self):
        conn = self.repo_connection()
        try:
            from mlets.infra.ledger_repo import LedgerRepository

            repo = LedgerRepository(conn)
            with conn.transaction():
                community = repo.create_community(
                    slug="other", name="Otherville", unit_name="Others"
                )
                member = repo.create_member(member_number="O1", first_name="Other")
                membership = repo.create_membership(
                    community_id=str(community.id),
                    member_id=str(member.id),
                    member_number="O1",
                )
        finally:
            conn.close()
        from mlets.web.core.community import clear_cache

        clear_cache()
        outsider = get_user_model().objects.create_user(
            "outsider",
            "other@example.org",
            PASSWORD,
            member=member.id,
            membership=membership.id,
        )
        self.client.force_login(outsider)

        response = self.client.get("/api/c/test-community/me")

        self.assertEqual(response.status_code, 403)

    def test_member_lookup_returns_only_number_balance_and_turnover(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get("/api/c/test-community/members/B1")

        self.assertEqual(response.status_code, 200)
        data = self._json(response)
        self.assertEqual(
            set(data),
            {"member_number", "balance_minor", "turnover_minor", "unit_name"},
        )
        self.assertEqual(data["member_number"], "B1")
        self.assertEqual(data["balance_minor"], 2500)
        self.assertNotIn("Bob", response.content.decode())

    def test_a_payment_is_recorded_as_the_payer(self):
        response = self.client.post(
            "/api/c/test-community/payments/",
            data=json.dumps(
                {
                    "to": "B1",
                    "amount": "25.00",
                    "description": "bread",
                    "value_date": "2026-03-01",
                }
            ),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.balances()["Alice Aliceson"], -2500)
        self.assertEqual(self.balances()["Bob Bobson"], 2500)

    def test_a_duplicate_payment_is_reported_as_done(self):
        payload = json.dumps(
            {"to": "B1", "amount": "10.00", "idempotency_key": "same-key"}
        )
        first = self.client.post(
            "/api/c/test-community/payments/",
            data=payload,
            content_type="application/json",
        )
        second = self.client.post(
            "/api/c/test-community/payments/",
            data=payload,
            content_type="application/json",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(self._json(second)["duplicate"])

    def test_a_payment_to_an_unknown_number_is_refused(self):
        response = self.client.post(
            "/api/c/test-community/payments/",
            data=json.dumps({"to": "NOPE", "amount": "1.00"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 404)

    def test_own_details_can_be_edited_but_not_the_trading_number(self):
        response = self.client.patch(
            "/api/c/test-community/me",
            data=json.dumps({"town": "Newtown", "member_number": "HACK"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        data = self._json(response)
        self.assertEqual(data["member"]["town"], "Newtown")
        self.assertEqual(data["member"]["member_number"], "A1")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT town FROM member WHERE id = %s", [self.alice_member.id]
            )
            self.assertEqual(cursor.fetchone()[0], "Newtown")

    def test_the_statement_returns_the_members_rows(self):
        self.post_payment(self.alice, self.bob, 2500, "bread", when=date(2026, 3, 1))

        response = self.client.get("/api/c/test-community/statement?period=all")

        self.assertEqual(response.status_code, 200)
        data = self._json(response)
        self.assertEqual(data["closing_minor"], -2500)
        self.assertEqual(data["rows"][0]["description"], "bread")

    def test_the_member_can_post_edit_and_archive_a_listing(self):
        created = self.client.post(
            "/api/c/test-community/listings/",
            data=json.dumps(
                {"kind": "offer", "title": "Apples", "body": "A bag for 3 credits"}
            ),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201)
        listing_id = self._json(created)["id"]

        edited = self.client.patch(
            f"/api/c/test-community/listings/{listing_id}",
            data=json.dumps(
                {"kind": "offer", "title": "Apples and pears", "body": "A bag"}
            ),
            content_type="application/json",
        )
        self.assertEqual(edited.status_code, 200)

        archived = self.client.delete(f"/api/c/test-community/listings/{listing_id}")
        self.assertEqual(archived.status_code, 200)

        mine = self._json(self.client.get("/api/c/test-community/listings?mine=1"))
        self.assertEqual(mine["listings"][0]["title"], "Apples and pears")

    def test_announcements_are_listed(self):
        Announcement.objects.create(
            community=self.community_id(),
            title="Market day",
            body="Saturday in the hall.",
            published_on=date(2026, 3, 1),
            author_id=self.alice_member.id,
        )

        response = self.client.get("/api/c/test-community/announcements")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._json(response)["announcements"][0]["title"], "Market day")

    def test_the_qr_carries_the_community_and_trading_number(self):
        response = self.client.get("/api/c/test-community/qr")

        self.assertEqual(response.status_code, 200)
        data = self._json(response)
        self.assertIn("/c/test-community/pay?to=A1", data["url"])
        self.assertIn("<svg", data["svg"])


class PwaShellTests(PwaTestCase):
    def test_the_shell_is_served_with_the_manifest_and_api_base(self):
        response = self.client.get("/c/test-community/app/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/c/test-community/app/manifest.webmanifest")
        self.assertContains(response, 'data-api-base="/api/c/test-community"')
        self.assertContains(response, "/static/css/pwa.css")

    def test_the_manifest_uses_the_community(self):
        response = self.client.get("/c/test-community/app/manifest.webmanifest")

        self.assertEqual(response.status_code, 200)
        data = self._json(response)
        self.assertEqual(data["start_url"], "/c/test-community/app/")
        self.assertEqual(data["theme_color"], "#2f6f4e")

    def test_the_service_worker_caches_the_shell_not_the_api(self):
        response = self.client.get("/c/test-community/app/sw.js")

        self.assertEqual(response.status_code, 200)
        self.assertIn("application/javascript", response["Content-Type"])
        self.assertIn("/c/test-community/app/", response.content.decode())
        self.assertIn('url.pathname.startsWith("/api/")', response.content.decode())

    def test_a_login_without_a_membership_is_told_the_app_is_for_members(self):
        staff = get_user_model().objects.create_user(
            "staff-only", "staff@example.org", PASSWORD, is_staff=True
        )
        self.client.force_login(staff)

        response = self.client.get("/c/test-community/app/")

        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response, "The member app is for members", status_code=403
        )

    def test_a_qr_link_opens_the_prefilled_payment_form(self):
        response = self.client.get("/c/test-community/pay?to=B1")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], "/c/test-community/app/#/pay?to=B1"
        )

    def test_login_honours_a_safe_next_path(self):
        self.client.logout()

        response = self.client.post(
            "/login/",
            {
                "username": "alice-app",
                "password": PASSWORD,
                "next": "/c/test-community/app/",
            },
        )

        self.assertRedirects(
            response, "/c/test-community/app/", fetch_redirect_response=False
        )

    def test_login_refuses_an_external_next_path(self):
        self.client.logout()

        response = self.client.post(
            "/login/",
            {
                "username": "alice-app",
                "password": PASSWORD,
                "next": "https://example.org/elsewhere",
            },
        )

        self.assertRedirects(
            response, "/c/test-community/", fetch_redirect_response=False
        )
