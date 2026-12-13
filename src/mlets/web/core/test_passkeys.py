"""Passkey registration, sign-in and administrator recovery."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings

from mlets.web.core.models import PasskeyCredential
from mlets.web.core.passkeys import issue_recovery_link
from mlets.web.core.testing import CommunityConfiguredTestCase

PASSWORD = "a-long-password-123"
CREDENTIAL_ID = "Y3JlZC0x"  # base64url of b"cred-1"


def _user(membership=None, username="passkey-user", superuser=False):
    if superuser:
        return get_user_model().objects.create_superuser(
            username, f"{username}@example.org", PASSWORD
        )
    return get_user_model().objects.create_user(
        username,
        f"{username}@example.org",
        PASSWORD,
        member=membership.member_id if membership else None,
        membership=membership.id if membership else None,
    )


@override_settings(MLETS_RP_ID="testserver")
class PasskeyRegistrationTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = _user(self.alice, "passkey-owner")
        self.client.force_login(self.user)

    def test_the_registration_options_are_served(self):
        response = self.client.post("/settings/passkeys/options/")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["rp"]["id"], "testserver")
        self.assertIn("challenge", body)
        self.assertEqual(body["user"]["name"], "passkey-owner")

    def test_a_credential_is_stored(self):
        self.client.post("/settings/passkeys/options/")

        with patch(
            "mlets.web.core.passkeys.verify_registration_response",
            return_value=SimpleNamespace(
                credential_id=b"cred-1",
                credential_public_key=b"public-key",
                sign_count=0,
                credential_backed_up=False,
            ),
        ):
            response = self.client.post(
                "/settings/passkeys/register/",
                data={
                    "credential": {
                        "id": "cred-1",
                        "rawId": CREDENTIAL_ID,
                        "type": "public-key",
                        "response": {
                            "clientDataJSON": "e30",
                            "attestationObject": "e30",
                            "transports": ["internal"],
                        },
                    },
                    "name": "My phone",
                },
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        credential = PasskeyCredential.objects.get(user=self.user)
        self.assertEqual(bytes(credential.credential_id), b"cred-1")
        self.assertEqual(credential.name, "My phone")
        self.assertEqual(credential.transports, "internal")

    def test_a_credential_requires_a_challenge(self):
        response = self.client.post(
            "/settings/passkeys/register/",
            data={
                "credential": {
                    "id": "cred-1",
                    "rawId": CREDENTIAL_ID,
                    "type": "public-key",
                    "response": {
                        "clientDataJSON": "e30",
                        "attestationObject": "e30",
                    },
                }
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(PasskeyCredential.objects.exists())

    def test_a_passkey_can_be_removed(self):
        self.client.post("/settings/passkeys/options/")
        with patch(
            "mlets.web.core.passkeys.verify_registration_response",
            return_value=SimpleNamespace(
                credential_id=b"cred-1",
                credential_public_key=b"public-key",
                sign_count=0,
                credential_backed_up=False,
            ),
        ):
            self.client.post(
                "/settings/passkeys/register/",
                data={
                    "credential": {
                        "id": "cred-1",
                        "rawId": CREDENTIAL_ID,
                        "type": "public-key",
                        "response": {
                            "clientDataJSON": "e30",
                            "attestationObject": "e30",
                        },
                    }
                },
                content_type="application/json",
            )
        credential = PasskeyCredential.objects.get(user=self.user)

        response = self.client.post(f"/settings/passkeys/{credential.id}/delete/")

        self.assertEqual(response.status_code, 302)
        self.assertFalse(PasskeyCredential.objects.exists())


@override_settings(MLETS_RP_ID="testserver")
class PasskeyLoginTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = _user(self.alice, "passkey-owner")
        self.credential = PasskeyCredential.objects.create(
            user=self.user,
            credential_id=b"cred-1",
            public_key=b"public-key",
            sign_count=0,
            name="Phone",
        )

    def test_options_for_a_known_username_include_the_credential(self):
        response = self.client.post(
            "/login/passkey/options/",
            data={"username": "passkey-owner"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["allowCredentials"][0]["id"], CREDENTIAL_ID)

    def test_a_valid_assertion_signs_the_user_in(self):
        self.client.post(
            "/login/passkey/options/",
            data={"username": "passkey-owner"},
            content_type="application/json",
        )

        with patch(
            "mlets.web.core.passkeys.verify_authentication_response",
            return_value=SimpleNamespace(
                new_sign_count=7, credential_backed_up=False
            ),
        ):
            response = self.client.post(
                "/login/passkey/verify/",
                data={
                    "credential": {
                        "id": "cred-1",
                        "rawId": CREDENTIAL_ID,
                        "type": "public-key",
                        "response": {
                            "clientDataJSON": "e30",
                            "authenticatorData": "e30",
                            "signature": "e30",
                            "userHandle": None,
                        },
                    }
                },
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["redirect"], "/c/test-community/")
        self.assertIn("_auth_user_id", self.client.session)
        self.credential.refresh_from_db()
        self.assertEqual(self.credential.sign_count, 7)

    def test_an_unknown_credential_is_refused(self):
        self.client.post(
            "/login/passkey/options/",
            data={"username": "passkey-owner"},
            content_type="application/json",
        )

        response = self.client.post(
            "/login/passkey/verify/",
            data={
                "credential": {
                    "id": "not-here",
                    "rawId": "bm90LWhlcmU",
                    "type": "public-key",
                    "response": {
                        "clientDataJSON": "e30",
                        "authenticatorData": "e30",
                        "signature": "e30",
                    },
                }
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_failed_assertion_is_recorded_against_the_throttle(self):
        self.client.post(
            "/login/passkey/options/",
            data={"username": "passkey-owner"},
            content_type="application/json",
        )

        with patch(
            "mlets.web.core.passkeys.verify_authentication_response",
            side_effect=RuntimeError("bad signature"),
        ):
            response = self.client.post(
                "/login/passkey/verify/",
                data={
                    "credential": {
                        "id": "cred-1",
                        "rawId": CREDENTIAL_ID,
                        "type": "public-key",
                        "response": {
                            "clientDataJSON": "e30",
                            "authenticatorData": "e30",
                            "signature": "e30",
                        },
                    }
                },
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 400)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM login_attempt WHERE succeeded = false"
            )
            self.assertEqual(cursor.fetchone()[0], 1)


class RecoveryTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = _user(self.alice, "recovering-user")

    def test_a_one_time_link_lets_the_user_set_a_password(self):
        token = issue_recovery_link(self.user)

        page = self.client.get(f"/recovery/{token}/")
        response = self.client.post(
            f"/recovery/{token}/",
            {
                "new_password1": "a-brand-new-password-1",
                "new_password2": "a-brand-new-password-1",
            },
        )

        self.assertEqual(page.status_code, 200)
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("a-brand-new-password-1"))

    def test_the_link_works_only_once(self):
        token = issue_recovery_link(self.user)
        self.client.post(
            f"/recovery/{token}/",
            {
                "new_password1": "a-brand-new-password-1",
                "new_password2": "a-brand-new-password-1",
            },
        )

        response = self.client.get(f"/recovery/{token}/")

        self.assertEqual(response.status_code, 400)

    def test_an_unknown_link_is_refused(self):
        response = self.client.get("/recovery/not-a-real-token/")

        self.assertEqual(response.status_code, 400)
