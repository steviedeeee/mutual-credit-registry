"""Community selection, per-community roles and cross-community isolation."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import override_settings

from mlets.infra.ledger_repo import LedgerRepository
from mlets.web.core.community import clear_cache
from mlets.web.core.testing import CommunityConfiguredTestCase

PASSWORD = "a-long-password-123"


class CommunityPathTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            "path-admin", "admin@example.org", PASSWORD
        )
        self.client.force_login(self.admin)

    def test_the_canonical_path_serves_the_community(self):
        response = self.client.get("/c/test-community/members/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice")

    def test_the_root_redirects_to_the_one_community(self):
        response = self.client.get("/")

        self.assertRedirects(
            response, "/c/test-community/", fetch_redirect_response=False
        )

    def test_an_unknown_community_is_not_found(self):
        response = self.client.get("/c/no-such-community/")

        self.assertEqual(response.status_code, 404)

    def test_links_stay_inside_the_community(self):
        response = self.client.get("/c/test-community/members/")

        self.assertContains(response, 'href="/c/test-community/payments/"')
        self.assertContains(response, 'href="/c/test-community/periods/"')

    @override_settings(MLETS_DEPLOYMENT_MODE="multi")
    def test_multi_mode_sends_a_bare_path_to_the_chooser(self):
        response = self.client.get("/members/")

        self.assertRedirects(
            response, "/communities/", fetch_redirect_response=False
        )

    @override_settings(MLETS_DEPLOYMENT_MODE="multi")
    def test_multi_mode_serves_a_path_with_the_community(self):
        response = self.client.get("/c/test-community/members/")

        self.assertEqual(response.status_code, 200)

    def test_a_login_from_another_community_is_forbidden_here(self):
        _, _, second = self._second_community()
        user = self._user_for(second, "member", "second-login")
        self.client.force_login(user)

        response = self.client.get("/c/test-community/members/")

        self.assertEqual(response.status_code, 403)

    def test_a_login_may_enter_its_own_community(self):
        _, _, second = self._second_community()
        user = self._user_for(second, "member", "second-login")
        self.client.force_login(user)

        response = self.client.get("/c/second/members/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Second")

    def test_the_chooser_lists_the_users_community(self):
        user = self._user_for(self.alice, "member", "chooser-login")
        self.client.force_login(user)

        response = self.client.get("/communities/")

        self.assertContains(response, "Testville Mutual Credit")

    def test_a_superuser_sees_every_community_in_the_chooser(self):
        self._second_community()

        response = self.client.get("/communities/")

        self.assertContains(response, "Testville Mutual Credit")
        self.assertContains(response, "Secondville Mutual Credit")

    def test_a_superuser_can_register_a_community(self):
        response = self.client.post(
            "/communities/new/",
            {
                "slug": "new-town",
                "name": "New Town Credits",
                "unit_name": "Town Credits",
            },
        )

        self.assertRedirects(
            response, "/c/new-town/", fetch_redirect_response=False
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT administration_account_id FROM community WHERE slug = %s",
                ["new-town"],
            )
            self.assertIsNotNone(cursor.fetchone()[0])

    def test_a_non_superuser_cannot_register_a_community(self):
        user = self._user_for(self.alice, "administrator", "local-admin")
        self.client.force_login(user)

        response = self.client.post(
            "/communities/new/",
            {"slug": "sneaky", "name": "Sneaky", "unit_name": "Units"},
        )

        self.assertEqual(response.status_code, 302)
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM community WHERE slug = 'sneaky'")
            self.assertIsNone(cursor.fetchone())

    def test_the_settings_page_edits_the_selected_community(self):
        self._second_community()

        response = self.client.get("/c/second/settings/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Secondville Mutual Credit"')

    def test_a_member_of_one_community_cannot_open_another_members_record(self):
        _, _, second = self._second_community()

        response = self.client.get(f"/c/test-community/members/{second.id}/")

        self.assertEqual(response.status_code, 404)

    def _second_community(self):
        conn = self.repo_connection()
        try:
            repo = LedgerRepository(conn)
            with conn.transaction():
                community = repo.create_community(
                    slug="second",
                    name="Secondville Mutual Credit",
                    unit_name="Second Credits",
                )
                member = repo.create_member(
                    member_number="S1", first_name="Second", last_name="Person"
                )
                membership = repo.create_membership(
                    community_id=str(community.id),
                    member_id=str(member.id),
                    member_number="S1",
                    account_name="Second Person",
                )
        finally:
            conn.close()
        clear_cache()
        return community, member, membership

    def _user_for(self, membership, role, username):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE membership SET role = %s WHERE id = %s",
                [role, membership.id],
            )
        return get_user_model().objects.create_user(
            username,
            f"{username}@example.org",
            PASSWORD,
            member=membership.member_id,
            membership=membership.id,
        )


class RoleTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.post_payment(self.alice, self.bob, 2500, "bread")

    def _login(self, membership, role, username="role-user"):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE membership SET role = %s WHERE id = %s",
                [role, membership.id],
            )
        user = get_user_model().objects.create_user(
            username,
            f"{username}@example.org",
            PASSWORD,
            member=membership.member_id,
            membership=membership.id,
        )
        self.client.force_login(user)
        return user

    def test_a_recorder_membership_can_record_a_payment(self):
        self._login(self.alice, "recorder")

        response = self.client.get("/payments/new/")

        self.assertEqual(response.status_code, 200)

    def test_a_member_membership_cannot_record_a_payment(self):
        self._login(self.alice, "member")

        response = self.client.get("/payments/new/")

        self.assertRedirects(
            response, "/c/test-community/payments/", fetch_redirect_response=False
        )

    def test_a_trustee_membership_can_rescind(self):
        payment_id = self.post_payment(self.alice, self.bob, 500, "to reverse").id
        self._login(self.alice, "trustee")

        response = self.client.post(f"/payments/{payment_id}/reverse/")

        self.assertEqual(response.status_code, 302)
        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM payment WHERE id = %s", [payment_id])
            self.assertEqual(cursor.fetchone()[0], "reversed")

    def test_an_administrator_membership_can_change_settings(self):
        self._login(self.alice, "administrator")

        response = self.client.get("/settings/")

        self.assertEqual(response.status_code, 200)

    def test_a_member_membership_cannot_change_settings(self):
        self._login(self.alice, "member")

        response = self.client.get("/settings/")

        self.assertEqual(response.status_code, 302)

    def test_the_membership_role_beats_the_global_role(self):
        user = get_user_model().objects.create_user(
            "global-admin",
            "global@example.org",
            PASSWORD,
            member=self.alice_member.id,
            membership=self.alice.id,
        )
        user.role = "administrator"
        user.save()
        self.client.force_login(user)

        response = self.client.get("/settings/")

        self.assertEqual(response.status_code, 302)

    def test_a_superuser_is_global(self):
        superuser = get_user_model().objects.create_superuser(
            "root", "root@example.org", PASSWORD
        )
        self.client.force_login(superuser)

        response = self.client.get("/c/test-community/settings/")

        self.assertEqual(response.status_code, 200)

    def test_a_role_change_is_audited(self):
        admin = get_user_model().objects.create_superuser(
            "role-admin", "admin@example.org", PASSWORD
        )
        self.client.force_login(admin)

        response = self.client.post(
            f"/members/{self.alice.id}/role/", {"role": "accountant"}
        )

        self.assertEqual(response.status_code, 302)
        with connection.cursor() as cursor:
            cursor.execute("SELECT role FROM membership WHERE id = %s", [self.alice.id])
            self.assertEqual(cursor.fetchone()[0], "accountant")
            cursor.execute(
                "SELECT action, actor FROM audit_event "
                "WHERE action = 'membership.role_changed' ORDER BY id DESC LIMIT 1"
            )
            action, actor = cursor.fetchone()
            self.assertEqual(action, "membership.role_changed")
            self.assertEqual(actor, "role-admin")

    def test_a_member_cannot_change_a_role(self):
        self._login(self.alice, "member", "plain-member")

        response = self.client.post(
            f"/members/{self.bob.id}/role/", {"role": "administrator"}
        )

        self.assertEqual(response.status_code, 403)
        with connection.cursor() as cursor:
            cursor.execute("SELECT role FROM membership WHERE id = %s", [self.bob.id])
            self.assertEqual(cursor.fetchone()[0], "member")


class CreateMemberRoleTests(CommunityConfiguredTestCase):
    def test_the_command_links_the_login_to_the_membership_and_role(self):
        call_command(
            "create_member",
            "--community",
            "test-community",
            "--number",
            "R1",
            "--first",
            "Rita",
            "--last",
            "Recorder",
            "--username",
            "rita",
            "--password",
            PASSWORD,
            "--role",
            "recorder",
        )

        user = get_user_model().objects.get(username="rita")
        self.assertIsNotNone(user.membership)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT role, member_id FROM membership WHERE id = %s",
                [user.membership],
            )
            role, member_id = cursor.fetchone()
            self.assertEqual(role, "recorder")
            self.assertEqual(str(user.member), str(member_id))
