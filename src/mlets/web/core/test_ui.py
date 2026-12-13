"""The masthead, account menu and post-login landing page."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import override_settings

from mlets.web.core.testing import CommunityConfiguredTestCase

PASSWORD = "correct-horse-battery-staple"


class MastheadTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "ui-admin", "admin@example.org", PASSWORD
        )
        self.client.force_login(self.admin)

    def test_the_menu_uses_the_new_labels(self):
        response = self.client.get("/c/test-community/")

        self.assertContains(response, ">Overview<")
        self.assertContains(response, ">Period End<")
        self.assertContains(response, ">Marketplace<")
        self.assertNotContains(response, ">Period end<")
        self.assertNotContains(response, ">Bulletin board<")

    def test_the_currency_unit_is_not_in_the_masthead(self):
        response = self.client.get("/c/test-community/")

        self.assertNotContains(response, 'class="unit"')

    def test_the_brand_is_not_shown(self):
        response = self.client.get("/c/test-community/")

        self.assertNotContains(response, 'class="brand"')
        self.assertNotContains(response, ">mlets</a>")

    def test_the_footer_names_the_rebuild_and_links_the_repository(self):
        response = self.client.get("/c/test-community/")

        self.assertContains(response, "Multi-LETS Registry Mutual Credit System Rebuild")
        self.assertContains(response, "https://github.com/steviedeeee/mlets")

    def test_the_account_menu_holds_the_settings_and_sign_out(self):
        response = self.client.get("/c/test-community/")

        self.assertContains(response, "System Settings")
        self.assertContains(response, "Registry Settings")
        self.assertContains(response, "Sign Out")
        self.assertContains(response, 'href="/admin/"')
        content = response.content.decode()
        self.assertLess(
            content.index("Registry Settings"), content.index("System Settings")
        )

    def test_a_staff_login_sees_system_settings_but_not_registry_settings(self):
        staff = get_user_model().objects.create_user(
            "staff-login",
            "staff@example.org",
            PASSWORD,
            is_staff=True,
            member=self.alice_member.id,
            membership=self.alice.id,
        )
        self.client.force_login(staff)

        response = self.client.get("/c/test-community/")

        self.assertContains(response, "System Settings")
        self.assertNotContains(response, "Registry Settings")

    def test_a_staff_login_can_open_system_settings(self):
        staff = get_user_model().objects.create_user(
            "staff-login",
            "staff@example.org",
            PASSWORD,
            is_staff=True,
            member=self.alice_member.id,
            membership=self.alice.id,
        )
        self.client.force_login(staff)

        response = self.client.get("/c/test-community/settings/")

        self.assertEqual(response.status_code, 200)

    def test_a_plain_member_does_not_see_the_settings_links(self):
        member = get_user_model().objects.create_user(
            "plain-login",
            "plain@example.org",
            PASSWORD,
            member=self.alice_member.id,
            membership=self.alice.id,
        )
        self.client.force_login(member)

        response = self.client.get("/c/test-community/")

        self.assertNotContains(response, "System Settings")
        self.assertNotContains(response, "Registry Settings")

    def test_the_period_page_is_called_period_end(self):
        response = self.client.get("/c/test-community/periods/")

        self.assertContains(response, "<h1>Period End</h1>")

    def test_the_board_is_called_the_marketplace(self):
        response = self.client.get("/c/test-community/bulletin/")

        self.assertContains(response, "<h1>Marketplace</h1>")


class LoginLandingTests(CommunityConfiguredTestCase):
    def test_signing_in_lands_on_the_overview(self):
        get_user_model().objects.create_superuser(
            "landing-admin", "admin@example.org", PASSWORD
        )

        response = self.client.post(
            "/login/", {"username": "landing-admin", "password": PASSWORD}
        )

        self.assertRedirects(
            response, "/c/test-community/", fetch_redirect_response=False
        )

    @override_settings(MLETS_DEPLOYMENT_MODE="multi")
    def test_signing_in_still_lands_on_an_overview_in_multi_mode(self):
        get_user_model().objects.create_superuser(
            "landing-admin", "admin@example.org", PASSWORD
        )

        response = self.client.post(
            "/login/", {"username": "landing-admin", "password": PASSWORD}
        )

        self.assertRedirects(
            response, "/c/test-community/", fetch_redirect_response=False
        )

    def test_a_signed_in_user_visiting_the_login_page_is_sent_to_the_overview(self):
        user = get_user_model().objects.create_superuser(
            "landing-admin", "admin@example.org", PASSWORD
        )
        self.client.force_login(user)

        response = self.client.get("/login/")

        self.assertRedirects(
            response, "/c/test-community/", fetch_redirect_response=False
        )
