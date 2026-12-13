"""Security and access tests.

Covers the five defects found in review: community scoping, double-submit
protection, member privacy, login throttling and the production settings guard.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection as django_connection
from django.test import override_settings

from mlets.infra.ledger_repo import LedgerRepository
from mlets.web.core import throttle
from mlets.web.core.testing import CommunityConfiguredTestCase

PASSWORD = "correct-horse-battery-staple"


def _user(username, role="member", member=None, superuser=False):
    users = get_user_model().objects
    if superuser:
        return users.create_superuser(username, f"{username}@example.org", PASSWORD)
    user = users.create_user(username, f"{username}@example.org", PASSWORD, member=member)
    user.role = role
    user.save()
    return user


class MemberPrivacyTests(CommunityConfiguredTestCase):
    """Ordinary members see balances; only staff and the member see statements."""

    def setUp(self) -> None:
        super().setUp()
        self.alice_user = _user("alice-priv", member=self.alice_member.id)
        self.staff = _user("recorder-priv", role="recorder")
        self.post_payment(self.alice, self.bob, 2500, "private bread")

    def test_a_member_sees_another_members_balance_but_not_their_statement(self):
        self.client.force_login(self.alice_user)

        response = self.client.get(f"/members/{self.bob.id}/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Turnover")
        self.assertContains(response, "25.00")
        self.assertNotContains(response, "private bread")
        self.assertNotContains(response, "<h2>Statement</h2>")

    def test_a_member_sees_their_own_statement(self):
        self.client.force_login(self.alice_user)

        response = self.client.get(f"/members/{self.alice.id}/")

        self.assertContains(response, "private bread")

    def test_staff_see_any_statement(self):
        self.client.force_login(self.staff)

        response = self.client.get(f"/members/{self.alice.id}/")

        self.assertContains(response, "private bread")

    def test_the_statement_has_a_running_balance(self):
        self.post_payment(self.bob, self.alice, 1000, "return")
        self.client.force_login(self.staff)

        response = self.client.get(f"/members/{self.alice.id}/")

        content = response.content.decode()
        self.assertIn("-25.00", content)
        self.assertIn("-15.00", content)

    def test_a_member_cannot_open_another_members_side_letter(self):
        self.client.force_login(self.alice_user)

        response = self.client.get(f"/agreements/side-letter/{self.bob.id}/")

        self.assertEqual(response.status_code, 403)

    def test_a_member_can_open_their_own_side_letter(self):
        self.client.force_login(self.alice_user)

        response = self.client.get(f"/agreements/side-letter/{self.alice.id}/")

        self.assertEqual(response.status_code, 200)

    def test_a_member_sees_only_payments_they_are_party_to(self):
        carol = self._third_member()
        self.post_payment(self.bob, carol, 700, "between others")
        self.client.force_login(self.alice_user)

        response = self.client.get("/payments/")

        self.assertContains(response, "private bread")
        self.assertNotContains(response, "between others")

    def test_a_member_cannot_open_a_payment_between_others(self):
        carol = self._third_member()
        payment = self.post_payment(self.bob, carol, 700, "between others")
        self.client.force_login(self.alice_user)

        response = self.client.get(f"/payments/{payment.id}/")

        self.assertEqual(response.status_code, 403)

    def test_a_member_cannot_see_period_end(self):
        self.client.force_login(self.alice_user)

        response = self.client.get("/periods/")

        self.assertRedirects(
            response, "/c/test-community/", fetch_redirect_response=False
        )

    def _third_member(self):
        conn = self.repo_connection()
        try:
            repo = LedgerRepository(conn)
            with conn.transaction():
                member = repo.create_member(member_number="C1-priv", first_name="Carol")
                membership = repo.create_membership(
                    community_id=str(self.community_id()),
                    member_id=str(member.id),
                    member_number="C1-priv",
                    account_name="Carol Carolson",
                )
            return membership
        finally:
            conn.close()


class CommunityScopingTests(CommunityConfiguredTestCase):
    """A record in another community is not found, even with its UUID."""

    def setUp(self) -> None:
        super().setUp()
        self.staff = _user("recorder-scope", role="recorder")
        self.client.force_login(self.staff)
        self.other = self._other_community()

    def _other_community(self):
        conn = self.repo_connection()
        try:
            repo = LedgerRepository(conn)
            with conn.transaction():
                community = repo.create_community(
                    slug="elsewhere-scope", name="Elsewhere", unit_name="Other"
                )
                member = repo.create_member(member_number="X1-scope", first_name="Xavier")
                membership = repo.create_membership(
                    community_id=str(community.id),
                    member_id=str(member.id),
                    member_number="X1-scope",
                    account_name="Xavier Xu",
                )
            return str(community.id), membership
        finally:
            conn.close()

    def test_a_membership_from_another_community_is_not_found(self):
        _, membership = self.other

        self.assertEqual(self.client.get(f"/members/{membership.id}/").status_code, 404)
        self.assertEqual(
            self.client.get(f"/members/{membership.id}/balance/").status_code, 404
        )

    def test_a_payment_from_another_community_is_not_found(self):
        from mlets.domain.models import PaymentLine
        from mlets.domain.money import Money

        other_id, membership = self.other
        conn = self.repo_connection()
        try:
            repo = LedgerRepository(conn)
            with conn.transaction():
                admin_account = repo.administration_account(other_id).id
                payment = repo.post_payment(
                    community_id=other_id,
                    value_date=date(2026, 3, 1),
                    lines=(
                        PaymentLine(account_id=str(membership.account_id), amount=Money(-100, 2)),
                        PaymentLine(account_id=str(admin_account), amount=Money(100, 2)),
                    ),
                    description="elsewhere",
                )
        finally:
            conn.close()

        self.assertEqual(self.client.get(f"/payments/{payment.id}/").status_code, 404)

    def test_recording_a_payment_to_another_communitys_member_is_refused(self):
        _, membership = self.other

        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(membership.id),
                "amount": "5.00",
                "idempotency_key": "scope-test-key",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "does not exist")

    def test_the_balance_fragment_is_scoped(self):
        _, membership = self.other

        response = self.client.get(
            "/payments/balance-lookup/", {"membership": str(membership.id)}
        )

        self.assertEqual(response.status_code, 404)


class DoubleSubmitTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.recorder = _user("recorder-dup", role="recorder")
        self.client.force_login(self.recorder)

    def _payment_data(self, key):
        return {
            "giver": str(self.alice.id),
            "receiver": str(self.bob.id),
            "amount": "10.00",
            "value_date": "2026-03-10",
            "description": "bread",
            "idempotency_key": key,
        }

    def test_the_payment_form_carries_an_idempotency_key(self):
        response = self.client.get("/payments/new/")

        self.assertContains(response, 'name="idempotency_key"')

    def test_submitting_the_same_payment_twice_records_it_once(self):
        self.client.post("/payments/new/", self._payment_data("key-once"))
        response = self.client.post("/payments/new/", self._payment_data("key-once"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.balances()["Bob Bobson"], 1000)
        self.assertEqual(self.balances()["Alice Aliceson"], -1000)

    def test_a_second_submission_is_told_it_was_already_recorded(self):
        self.client.post("/payments/new/", self._payment_data("key-told"))
        response = self.client.post(
            "/payments/new/", self._payment_data("key-told"), follow=True
        )

        self.assertContains(response, "already recorded")

    def test_a_different_key_is_a_different_payment(self):
        self.client.post("/payments/new/", self._payment_data("key-a"))
        self.client.post("/payments/new/", self._payment_data("key-b"))

        self.assertEqual(self.balances()["Bob Bobson"], 2000)

    def test_a_listing_posted_twice_is_posted_once(self):
        member = _user("alice-dup", member=self.alice_member.id)
        self.client.force_login(member)
        data = {"kind": "offer", "title": "Bread", "body": "", "idempotency_key": "list-1"}

        self.client.post("/bulletin/new/", data)
        self.client.post("/bulletin/new/", data)

        with django_connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM listing WHERE title = 'Bread'")
            self.assertEqual(cursor.fetchone()[0], 1)


class LoginThrottleTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        _user("alice-login", member=self.alice_member.id)

    def _attempt(self, username, password, ip="10.0.0.1"):
        return self.client.post(
            "/login/",
            {"username": username, "password": password},
            REMOTE_ADDR=ip,
        )

    def test_five_failures_from_one_address_lock_it_out(self):
        for _ in range(5):
            self._attempt("nobody", "wrong", ip="10.1.1.1")

        response = self._attempt("alice-login", PASSWORD, ip="10.1.1.1")

        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Too many sign-in attempts", status_code=429)

    def test_ten_failures_for_one_username_lock_that_username_from_any_address(self):
        for n in range(10):
            self._attempt("alice-login", "wrong", ip=f"10.2.0.{n + 1}")

        response = self._attempt("alice-login", PASSWORD, ip="10.9.9.9")

        self.assertEqual(response.status_code, 429)

    def test_a_locked_response_does_not_reveal_whether_the_user_exists(self):
        for _ in range(5):
            self._attempt("ghost-user", "wrong", ip="10.3.3.3")
        locked_unknown = self._attempt("ghost-user", "wrong", ip="10.3.3.3")
        for _ in range(5):
            self._attempt("alice-login", "wrong", ip="10.4.4.4")
        locked_known = self._attempt("alice-login", "wrong", ip="10.4.4.4")

        self.assertEqual(locked_unknown.status_code, locked_known.status_code)
        self.assertEqual(
            locked_unknown.content.decode().count("Too many"),
            locked_known.content.decode().count("Too many"),
        )

    def test_a_successful_sign_in_resets_the_username_count(self):
        for n in range(9):
            self._attempt("alice-login", "wrong", ip=f"10.5.0.{n + 1}")
        self.assertEqual(self._attempt("alice-login", PASSWORD, ip="10.5.9.1").status_code, 302)
        for n in range(9):
            self._attempt("alice-login", "wrong", ip=f"10.6.0.{n + 1}")

        response = self._attempt("alice-login", PASSWORD, ip="10.6.9.1")

        self.assertEqual(response.status_code, 302)

    def test_a_locked_attempt_is_not_recorded(self):
        from mlets.web.core.models import LoginAttempt

        for _ in range(5):
            self._attempt("x", "wrong", ip="10.7.7.7")
        before = LoginAttempt.objects.count()

        self._attempt("x", "wrong", ip="10.7.7.7")

        self.assertEqual(LoginAttempt.objects.count(), before)

    def test_the_failures_are_per_fixed_hour(self):
        from datetime import datetime

        earlier = datetime(2026, 12, 1, 9, 50, tzinfo=UTC)
        for _ in range(5):
            throttle.record("10.8.8.8", "y", succeeded=False)
        from mlets.web.core.models import LoginAttempt

        LoginAttempt.objects.update(at=earlier)

        self.assertFalse(throttle.is_locked("10.8.8.8", "y", now=datetime(2026, 12, 1, 10, 5, tzinfo=UTC)))
        self.assertTrue(throttle.is_locked("10.8.8.8", "y", now=datetime(2026, 12, 1, 9, 59, tzinfo=UTC)))

    def test_the_unlock_command_clears_a_lockout(self):
        for _ in range(5):
            self._attempt("x", "wrong", ip="10.9.1.1")

        out = StringIO()
        call_command("unlock_login", "--ip", "10.9.1.1", stdout=out)

        self.assertIn("Cleared 5", out.getvalue())
        self.assertNotEqual(
            self._attempt("alice-login", PASSWORD, ip="10.9.1.1").status_code, 429
        )

    def test_the_unlock_command_needs_an_ip_or_a_username(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("unlock_login", stdout=StringIO())

    @override_settings(MLETS_TRUST_PROXY=True)
    def test_behind_a_proxy_the_forwarded_address_is_counted(self):
        for _ in range(5):
            self.client.post(
                "/login/",
                {"username": "z", "password": "wrong"},
                REMOTE_ADDR="172.18.0.2",
                HTTP_X_FORWARDED_FOR="198.51.100.9",
            )

        from mlets.web.core.models import LoginAttempt

        self.assertTrue(LoginAttempt.objects.filter(ip="198.51.100.9").exists())
        self.assertFalse(LoginAttempt.objects.filter(ip="172.18.0.2").exists())


class SettingsGuardTests(CommunityConfiguredTestCase):
    """Production must not start with the placeholder key."""

    def test_settings_refuse_to_start_without_a_key_when_debug_is_off(self):
        import mlets

        src = Path(mlets.__file__).resolve().parents[1]
        env = {
            **os.environ,
            "DJANGO_SECRET_KEY": "",
            "DJANGO_DEBUG": "0",
            "PYTHONPATH": str(src),
        }
        result = subprocess.run(
            [sys.executable, "-c", "import mlets.web.config.settings"],
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY must be set", result.stderr)

    def test_debug_mode_may_run_without_a_key(self):
        import mlets

        src = Path(mlets.__file__).resolve().parents[1]
        env = {
            **os.environ,
            "DJANGO_SECRET_KEY": "",
            "DJANGO_DEBUG": "1",
            "PYTHONPATH": str(src),
        }
        result = subprocess.run(
            [sys.executable, "-c", "import mlets.web.config.settings"],
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)


class AdminBrandingTests(CommunityConfiguredTestCase):
    """The admin uses the application's look, name and password change."""

    def setUp(self) -> None:
        super().setUp()
        self.admin = _user("admin-ui", superuser=True)
        self.client.force_login(self.admin)

    def test_the_admin_is_branded_as_system_administration(self):
        from django.contrib import admin

        self.assertEqual(admin.site.site_header, "System Administration")

        response = self.client.get("/admin/")

        self.assertContains(response, "System Administration")
        self.assertNotContains(response, "Django administration")

    def test_the_admin_uses_the_application_stylesheet_and_no_dark_theme(self):
        response = self.client.get("/admin/")

        self.assertContains(response, "css/admin.css")
        self.assertNotContains(response, "dark_mode.css")

    def test_the_admin_header_has_no_change_password_link(self):
        response = self.client.get("/admin/")

        self.assertNotContains(response, "/admin/password_change/")

    def test_the_settings_page_links_to_password_change(self):
        response = self.client.get("/settings/")

        self.assertContains(response, "/settings/password/")

    def test_a_user_can_change_their_password(self):
        response = self.client.post(
            "/settings/password/",
            {
                "old_password": PASSWORD,
                "new_password1": "a-new-long-password-123",
                "new_password2": "a-new-long-password-123",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.client.logout()
        self.assertTrue(
            self.client.login(
                username="admin-ui", password="a-new-long-password-123"
            )
        )
