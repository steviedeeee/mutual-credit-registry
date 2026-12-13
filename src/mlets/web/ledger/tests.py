"""Web tests for recording, acknowledging and reversing payments."""

from __future__ import annotations

from django.db import connection as django_connection

from mlets.web.core.community import clear_cache
from mlets.web.core.testing import CommunityConfiguredTestCase


class PaymentViewTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self._admin())

    def _admin(self):
        from django.contrib.auth import get_user_model

        return get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )

    def _role_user(self, username, role, member=None):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user(
            username,
            f"{username}@example.org",
            "correct-horse-battery-staple",
            member=member,
        )
        user.role = role
        user.save()
        return user

    def _set_transaction_fee(
        self,
        *,
        kind="percent",
        rate_bps=100,
        payer_bps=10_000,
        receiver_bps=0,
    ):
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE community
                   SET transaction_fee_kind = %s,
                       transaction_fee_rate_bps = %s,
                       transaction_fee_payer_share_bps = %s,
                       transaction_fee_receiver_share_bps = %s
                 WHERE id = %s
                """,
                [
                    kind,
                    rate_bps,
                    payer_bps,
                    receiver_bps,
                    self.community_id(),
                ],
            )
        clear_cache()

    def _record_payment(self, amount="10.00", description="vegetables"):
        return self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": amount,
                "value_date": "2026-03-10",
                "description": description,
            },
        )

    def _admin_balance(self):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance_minor FROM account_balance WHERE name = %s",
                ["Administration Account #1"],
            )
            return cursor.fetchone()[0]

    def _line_count(self, description):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM payment_line pl "
                "JOIN payment p ON p.id = pl.payment_id "
                "WHERE p.description = %s",
                [description],
            )
            return cursor.fetchone()[0]

    def test_recording_a_payment_moves_the_balance(self):
        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": "12.50",
                "value_date": "2026-03-10",
                "description": "vegetables",
            },
        )

        self.assertEqual(response.status_code, 302)
        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], -1250)
        self.assertEqual(balances["Bob Bobson"], 1250)

    def test_a_member_cannot_pay_themselves(self):
        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.alice.id),
                "amount": "5.00",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "cannot pay themselves")

    def test_a_nonsense_amount_is_refused(self):
        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": "abc",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "cannot parse amount")

    def test_a_zero_amount_is_refused(self):
        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": "0",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "greater than zero")

    def test_the_payment_list_shows_the_recorded_payment(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get("/payments/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bread")

    def test_the_payment_list_shows_both_parties(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get("/payments/")

        self.assertContains(response, "<th>From</th>")
        self.assertContains(response, "<th>To</th>")
        self.assertContains(response, "Alice Aliceson")
        self.assertContains(response, "Bob Bobson")

    def test_the_payment_list_shows_the_amount_moved(self):
        """A balanced payment sums to zero; the amount is its positive legs."""
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get("/payments/")

        self.assertContains(response, "25.00")
        self.assertNotContains(response, '<td class="num">0.00</td>')

    def test_acknowledging_a_payment_records_the_receipt(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.post(
            f"/payments/{payment.id}/acknowledge/", {"outcome": "acknowledged"}
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT status FROM payment WHERE id = %s", [payment.id])
            self.assertEqual(cursor.fetchone()[0], "acknowledged")

    def test_disputing_a_payment_is_recorded(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")

        self.client.post(f"/payments/{payment.id}/acknowledge/", {"outcome": "disputed"})

        with django_connection.cursor() as cursor:
            cursor.execute("SELECT status FROM payment WHERE id = %s", [payment.id])
            self.assertEqual(cursor.fetchone()[0], "disputed")

    def test_a_payment_can_be_reversed_by_a_trustee(self):
        from django.contrib.auth import get_user_model

        payment = self.post_payment(self.alice, self.bob, 2500, "bread")

        trustee = get_user_model().objects.create_user(
            "trustee", "trustee@example.org", "correct-horse-battery-staple"
        )
        trustee.role = "trustee"
        trustee.save()
        self.client.force_login(trustee)

        response = self.client.post(f"/payments/{payment.id}/reverse/")

        self.assertEqual(response.status_code, 302)
        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], 0)
        self.assertEqual(balances["Bob Bobson"], 0)

    def test_an_ordinary_user_may_not_reverse_a_payment(self):
        from django.contrib.auth import get_user_model

        payment = self.post_payment(self.alice, self.bob, 2500, "bread")

        member = get_user_model().objects.create_user(
            "member", "member@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(member)

        self.client.post(f"/payments/{payment.id}/reverse/")

        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], -2500)

    # -- the original model: the back office enters transactions ---------

    def test_an_ordinary_member_may_not_record_a_payment(self):
        member_user = self._role_user("alice-user", "member", self.alice_member.id)
        self.client.force_login(member_user)

        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": "5.00",
            },
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM payment")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_a_recorder_may_record_a_payment(self):
        recorder = self._role_user("recorder", "recorder")
        self.client.force_login(recorder)

        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": "5.00",
                "value_date": "2026-03-10",
            },
        )

        self.assertEqual(response.status_code, 302)
        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], -500)
        self.assertEqual(balances["Bob Bobson"], 500)

    def test_an_accountant_may_not_record_a_payment(self):
        accountant = self._role_user("accountant", "accountant")
        self.client.force_login(accountant)

        response = self.client.post(
            "/payments/new/",
            {
                "giver": str(self.alice.id),
                "receiver": str(self.bob.id),
                "amount": "5.00",
            },
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM payment")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_a_member_may_not_acknowledge_a_payment(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        member_user = self._role_user("bob-user", "member", self.bob_member.id)
        self.client.force_login(member_user)

        response = self.client.post(
            f"/payments/{payment.id}/acknowledge/",
            {"outcome": "acknowledged"},
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT status FROM payment WHERE id = %s", [payment.id])
            self.assertEqual(cursor.fetchone()[0], "recorded")
            cursor.execute(
                "SELECT count(*) FROM acknowledgement WHERE payment_id = %s",
                [payment.id],
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_a_staff_acknowledgement_records_the_payee_and_the_actor(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")

        self.client.post(
            f"/payments/{payment.id}/acknowledge/",
            {"outcome": "acknowledged", "method": "phone", "note": "rang Bob"},
        )

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT acknowledged_by, method, note FROM acknowledgement "
                "WHERE payment_id = %s",
                [payment.id],
            )
            acknowledged_by, method, note = cursor.fetchone()
            cursor.execute(
                "SELECT actor, action FROM audit_event "
                "WHERE object_id = %s AND action = 'payment.acknowledged'",
                [str(payment.id)],
            )
            actor, action = cursor.fetchone()

        self.assertEqual(str(acknowledged_by), str(self.bob_member.id))
        self.assertEqual(method, "phone")
        self.assertEqual(note, "rang Bob")
        self.assertEqual(actor, "admin")
        self.assertEqual(action, "payment.acknowledged")

    def test_a_second_acknowledgement_is_refused(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        self.client.post(
            f"/payments/{payment.id}/acknowledge/", {"outcome": "acknowledged"}
        )

        response = self.client.post(
            f"/payments/{payment.id}/acknowledge/", {"outcome": "disputed"}
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*), min(outcome) FROM acknowledgement "
                "WHERE payment_id = %s",
                [payment.id],
            )
            count, outcome = cursor.fetchone()
        self.assertEqual(count, 1)
        self.assertEqual(outcome, "acknowledged")

    def test_a_reversed_payment_cannot_be_acknowledged(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        self.client.post(f"/payments/{payment.id}/reverse/")

        response = self.client.post(
            f"/payments/{payment.id}/acknowledge/", {"outcome": "acknowledged"}
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM acknowledgement WHERE payment_id = %s",
                [payment.id],
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    # -- clause 13: the trustee request flag -----------------------------

    def test_a_trustee_can_request_repayment(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        trustee = self._role_user("trustee", "trustee")
        self.client.force_login(trustee)

        response = self.client.post(
            f"/payments/{payment.id}/trustee-request/",
            {"requested": "true", "note": "please settle"},
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT trustee_requested, trustee_request_note, "
                "trustee_requested_by FROM payment WHERE id = %s",
                [payment.id],
            )
            requested, note, requested_by = cursor.fetchone()
            cursor.execute(
                "SELECT actor, action FROM audit_event "
                "WHERE object_id = %s AND action = 'payment.trustee_requested'",
                [str(payment.id)],
            )
            actor, action = cursor.fetchone()

        self.assertTrue(requested)
        self.assertEqual(note, "please settle")
        self.assertEqual(requested_by, "trustee")
        self.assertEqual(actor, "trustee")
        self.assertEqual(action, "payment.trustee_requested")

    def test_a_member_may_not_request_repayment(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        member = self._role_user("alice-user-2", "member", self.alice_member.id)
        self.client.force_login(member)

        response = self.client.post(
            f"/payments/{payment.id}/trustee-request/", {"requested": "true"}
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT trustee_requested FROM payment WHERE id = %s",
                [payment.id],
            )
            self.assertFalse(cursor.fetchone()[0])
            cursor.execute(
                "SELECT count(*) FROM audit_event "
                "WHERE action = 'payment.trustee_requested'"
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_a_trustee_can_clear_a_request(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        trustee = self._role_user("trustee-2", "trustee")
        self.client.force_login(trustee)
        self.client.post(
            f"/payments/{payment.id}/trustee-request/", {"requested": "true"}
        )

        self.client.post(
            f"/payments/{payment.id}/trustee-request/", {"requested": "false"}
        )

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT trustee_requested, trustee_request_note FROM payment "
                "WHERE id = %s",
                [payment.id],
            )
            requested, note = cursor.fetchone()
            cursor.execute(
                "SELECT count(*) FROM audit_event "
                "WHERE action = 'payment.trustee_request_cleared'"
            )
            self.assertEqual(cursor.fetchone()[0], 1)

        self.assertFalse(requested)
        self.assertEqual(note, "")

    def test_the_trustee_request_shows_on_the_payment_and_statement(self):
        payment = self.post_payment(self.alice, self.bob, 2500, "bread")
        trustee = self._role_user("trustee-3", "trustee")
        self.client.force_login(trustee)
        self.client.post(
            f"/payments/{payment.id}/trustee-request/", {"requested": "true"}
        )

        detail = self.client.get(f"/payments/{payment.id}/")
        statement = self.client.get(f"/members/{self.alice.id}/")

        self.assertContains(detail, "repayment sought")
        self.assertContains(statement, "trustee request")

    # -- transaction fees ------------------------------------------------

    def test_a_percentage_transaction_fee_is_taken_when_the_payment_is_recorded(self):
        self._set_transaction_fee(
            kind="percent", rate_bps=100, payer_bps=10_000, receiver_bps=0
        )

        response = self._record_payment()

        self.assertEqual(response.status_code, 302)
        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], -1010)
        self.assertEqual(balances["Bob Bobson"], 1000)
        self.assertEqual(self._admin_balance(), 10)
        self.assertEqual(self._line_count("vegetables"), 3)

    def test_a_percentage_transaction_fee_is_split(self):
        self._set_transaction_fee(
            kind="percent",
            rate_bps=100,
            payer_bps=5_000,
            receiver_bps=5_000,
        )

        self._record_payment()

        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], -1005)
        self.assertEqual(balances["Bob Bobson"], 995)
        self.assertEqual(self._admin_balance(), 10)

    def test_the_fee_is_capped_so_the_receiver_is_not_in_debt(self):
        # A 200% fee on 10.00 is 20.00, capped at 9.99. The receiver bears it
        # all, so Bob still receives 0.01.
        self._set_transaction_fee(
            kind="percent",
            rate_bps=20_000,
            payer_bps=0,
            receiver_bps=10_000,
        )

        self._record_payment()

        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], -1000)
        self.assertEqual(balances["Bob Bobson"], 1)
        self.assertEqual(self._admin_balance(), 999)

    def test_no_fee_means_two_lines(self):
        # The default community has no transaction fee.
        self._record_payment()

        self.assertEqual(self._line_count("vegetables"), 2)
        self.assertEqual(self._admin_balance(), 0)

    def test_a_reversal_refunds_the_transaction_fee(self):
        self._set_transaction_fee(kind="percent", rate_bps=100)
        self._record_payment()

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM payment WHERE description = %s", ["vegetables"]
            )
            payment_id = cursor.fetchone()[0]

        self.client.post(f"/payments/{payment_id}/reverse/")

        balances = self.balances()
        self.assertEqual(balances["Alice Aliceson"], 0)
        self.assertEqual(balances["Bob Bobson"], 0)
        self.assertEqual(self._admin_balance(), 0)
