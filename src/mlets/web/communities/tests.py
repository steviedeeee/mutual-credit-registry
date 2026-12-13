"""Web tests for period end: preview, charge, close."""

from __future__ import annotations

import json
from datetime import date

from django.db import connection as django_connection

from mlets.web.core.community import clear_cache
from mlets.web.core.testing import CommunityConfiguredTestCase


class PeriodEndTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        from django.contrib.auth import get_user_model

        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)

    def _open_period(self, label="2026 Q1"):
        self.client.post(
            "/periods/open/",
            {
                "label": label,
                "opens_on": "2026-01-01",
                "closes_on": "2026-03-31",
            },
        )
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT id FROM period WHERE label = %s", [label])
            return cursor.fetchone()[0]

    def _set_monthly_policy(self, policy_id):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "UPDATE community SET monthly_charge_policy_id = %s WHERE id = %s",
                [policy_id, self.community_id()],
            )
        clear_cache()

    def _make_policy(self, rate_bps=100, rounding="down"):
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO charge_policy (community_id, name, kind, rate_bps,
                                           applies_to, rounding)
                VALUES (%s, 'Demurrage', 'demurrage', %s, 'all', %s)
                RETURNING id
                """,
                [self.community_id(), rate_bps, rounding],
            )
            return cursor.fetchone()[0]

    def test_the_period_page_describes_the_cycle(self):
        response = self.client.get("/periods/")

        self.assertContains(response, "Every one, two or three months")
        self.assertContains(response, "payments are cleared and moved to the")
        self.assertContains(response, "journal")

    def test_opening_a_period_records_its_dates(self):
        period_id = self._open_period()

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT status, opens_on, closes_on FROM period WHERE id = %s",
                [period_id],
            )
            status, opens_on, closes_on = cursor.fetchone()

        self.assertEqual(status, "open")
        self.assertEqual(opens_on, date(2026, 1, 1))
        self.assertEqual(closes_on, date(2026, 3, 31))

    def test_the_preview_writes_nothing(self):
        period_id = self._open_period()
        policy_id = self._make_policy()
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.get(
            f"/periods/{period_id}/charge-preview/", {"policy": str(policy_id)}
        )

        self.assertEqual(response.status_code, 200)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM charge_run")
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("SELECT count(*) FROM payment")
            self.assertEqual(cursor.fetchone()[0], 1)  # only the trade

    def test_running_the_charges_moves_money_and_keeps_the_zero_sum(self):
        period_id = self._open_period()
        policy_id = self._make_policy()
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.post(
            f"/periods/{period_id}/run-charges/", {"policy": str(policy_id)}
        )

        self.assertEqual(response.status_code, 302)
        balances = self.balances()
        # Bob is in credit by 25.00 and pays 1% of it: 0.25.
        # Alice is in debt and is not charged at all.
        self.assertEqual(balances["Alice Aliceson"], -2500)
        self.assertEqual(balances["Bob Bobson"], 2475)

        with django_connection.cursor() as cursor:
            cursor.execute("SELECT net_minor FROM community_balance_check")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_a_charge_run_is_audited(self):
        period_id = self._open_period()
        policy_id = self._make_policy()
        self.post_payment(self.alice, self.bob, 2500, "bread")

        self.client.post(
            f"/periods/{period_id}/run-charges/", {"policy": str(policy_id)}
        )

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT actor, after FROM audit_event "
                "WHERE action = 'charge_run.applied' ORDER BY id DESC LIMIT 1"
            )
            actor, after = cursor.fetchone()
            after = json.loads(after)
            self.assertEqual(actor, "admin")
            self.assertEqual(after["members_charged"], 1)
            self.assertEqual(after["total_minor"], 25)

    def test_closing_the_period_writes_the_snapshots(self):
        period_id = self._open_period()
        self._set_monthly_policy(self._make_policy())
        self.post_payment(self.alice, self.bob, 2500, "bread")

        response = self.client.post(f"/periods/{period_id}/close/")

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT status FROM period WHERE id = %s", [period_id])
            self.assertEqual(cursor.fetchone()[0], "closed")
            cursor.execute(
                """
                SELECT opening_balance_minor, closing_balance_minor, transaction_count
                  FROM period_balance WHERE membership_id = %s
                """,
                [self.alice.id],
            )
            opening, closing, count = cursor.fetchone()
        self.assertEqual(opening, 0)
        self.assertEqual(closing, -2500)
        self.assertEqual(count, 1)

    def test_a_closed_period_refuses_further_charges(self):
        period_id = self._open_period()
        policy_id = self._make_policy()
        self.post_payment(self.alice, self.bob, 2500, "bread")
        self.client.post(f"/periods/{period_id}/run-charges/", {"policy": str(policy_id)})
        self.client.post(f"/periods/{period_id}/close/")

        response = self.client.post(
            f"/periods/{period_id}/run-charges/", {"policy": str(policy_id)}
        )

        # It refuses, and says so, rather than charging twice.
        self.assertEqual(response.status_code, 302)
        balances = self.balances()
        self.assertEqual(balances["Bob Bobson"], 2475)

    def test_opening_a_period_is_audited(self):
        period_id = self._open_period()

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT actor, action FROM audit_event WHERE object_id = %s",
                [str(period_id)],
            )
            rows = cursor.fetchall()

        self.assertIn(("admin", "period.opened"), rows)

    def test_closing_a_period_is_audited(self):
        period_id = self._open_period()
        self._set_monthly_policy(self._make_policy())
        self.client.post(f"/periods/{period_id}/close/")

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT actor, action FROM audit_event WHERE object_id = %s",
                [str(period_id)],
            )
            rows = cursor.fetchall()

        self.assertIn(("admin", "period.closed"), rows)


class ChargePolicyAuditTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )

    def test_creating_a_policy_is_audited(self):
        from django.contrib.admin.sites import AdminSite
        from django.test import RequestFactory

        from mlets.web.communities.admin import ChargePolicyAdmin
        from mlets.web.communities.models import ChargePolicy

        admin = ChargePolicyAdmin(ChargePolicy, AdminSite())
        request = RequestFactory().post("/admin/")
        request.user = self.user

        policy = ChargePolicy(
            community=self.community_id(),
            name="Demurrage 2%",
            kind="demurrage",
            rate_bps=200,
        )
        admin.save_model(request, policy, None, change=False)

        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT actor, action FROM audit_event "
                "WHERE object_type = 'charge_policy' AND object_id = %s "
                "ORDER BY id DESC LIMIT 1",
                [str(policy.pk)],
            )
            actor, action = cursor.fetchone()

        self.assertEqual(actor, "admin")
        self.assertEqual(action, "charge_policy.created")


class SettingsTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        from django.contrib.auth import get_user_model

        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)

    def _post_settings(self, **overrides):
        data = {
            "name": "Testville Mutual Credit",
            "unit_name": "Testville Credits",
            "contact_name": "Alice",
            "contact_email": "alice@example.org",
            "contact_phone": "555-0100",
            "address_line1": "1 Market Street",
            "address_line2": "",
            "town": "Testville",
            "postcode": "T1 1AA",
            "region": "Testshire",
            "monthly_flat_fee_policy": "",
            "monthly_charge_policy": "",
            "transaction_fee_kind": "none",
            "transaction_fee_rate": "0.00",
            "payer_share": "50",
            "receiver_share": "50",
        }
        data.update(overrides)
        return self.client.post("/settings/", data)

    def test_an_administrator_can_open_the_settings(self):
        response = self.client.get("/settings/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Administration settings")

    def test_a_member_cannot_open_the_settings(self):
        from django.contrib.auth import get_user_model

        member = get_user_model().objects.create_user(
            "member", "member@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(member)

        response = self.client.get("/settings/")

        self.assertEqual(response.status_code, 302)

    def test_system_details_are_saved(self):
        response = self._post_settings(
            name="New Name",
            address_line1="2 High Street",
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT name, address_line1, contact_email FROM community "
                "WHERE id = %s",
                [self.community_id()],
            )
            name, address, email = cursor.fetchone()

        self.assertEqual(name, "New Name")
        self.assertEqual(address, "2 High Street")
        self.assertEqual(email, "alice@example.org")

    def _policy(self, kind, name, rate_bps=0, flat_amount_minor=0):
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO charge_policy (community_id, name, kind, rate_bps,
                                           flat_amount_minor, applies_to)
                VALUES (%s, %s, %s, %s, %s, 'all')
                RETURNING id
                """,
                [self.community_id(), name, kind, rate_bps, flat_amount_minor],
            )
            return cursor.fetchone()[0]

    def test_a_monthly_flat_fee_policy_is_saved(self):
        flat = self._policy("flat_per_period", "Monthly fee", flat_amount_minor=100)

        response = self._post_settings(monthly_flat_fee_policy=str(flat))

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT monthly_flat_fee_policy_id FROM community WHERE id = %s",
                [self.community_id()],
            )
            self.assertEqual(str(cursor.fetchone()[0]), str(flat))

    def test_a_monthly_demurrage_policy_is_saved(self):
        demurrage = self._policy("demurrage", "Demurrage 1%", rate_bps=100)

        response = self._post_settings(monthly_charge_policy=str(demurrage))

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT monthly_charge_policy_id FROM community WHERE id = %s",
                [self.community_id()],
            )
            self.assertEqual(str(cursor.fetchone()[0]), str(demurrage))

    def test_a_demurrage_policy_cannot_be_chosen_as_the_flat_fee(self):
        demurrage = self._policy("demurrage", "Demurrage 1%", rate_bps=100)

        response = self._post_settings(monthly_flat_fee_policy=str(demurrage))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select a valid choice")

    def test_a_percentage_fee_is_saved(self):
        response = self._post_settings(
            transaction_fee_kind="percent",
            transaction_fee_rate="1.50",
            payer_share="50",
            receiver_share="50",
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT transaction_fee_kind, transaction_fee_rate_bps, "
                "transaction_fee_payer_share_bps "
                "FROM community WHERE id = %s",
                [self.community_id()],
            )
            kind, rate, payer = cursor.fetchone()

        self.assertEqual(kind, "percent")
        self.assertEqual(rate, 150)
        self.assertEqual(payer, 5_000)

    def test_the_shares_must_add_up_to_100(self):
        response = self._post_settings(
            transaction_fee_kind="percent",
            transaction_fee_rate="1.00",
            payer_share="60",
            receiver_share="50",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "must add up to 100%")
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT transaction_fee_kind FROM community WHERE id = %s",
                [self.community_id()],
            )
            self.assertEqual(cursor.fetchone()[0], "none")

    def test_a_percentage_fee_needs_a_rate(self):
        response = self._post_settings(
            transaction_fee_kind="percent",
            transaction_fee_rate="0.00",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "percentage fee needs a rate")


class ClosePeriodEndTests(CommunityConfiguredTestCase):
    """Close Period End is the monthly run: charge, then close, as one step."""

    def setUp(self) -> None:
        super().setUp()
        from django.contrib.auth import get_user_model

        self.admin = get_user_model().objects.create_superuser(
            "admin-close", "admin-close@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(self.admin)

    def _period(self):
        self.client.post(
            "/periods/open/",
            {"label": "2026 Q1", "opens_on": "2026-01-01", "closes_on": "2026-03-31"},
        )
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT id FROM period WHERE label = '2026 Q1'")
            return cursor.fetchone()[0]

    def _policy(self, *, kind="demurrage", name="Demurrage 1%", rate_bps=100,
                flat_amount_minor=0):
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO charge_policy (community_id, name, kind, rate_bps,
                                           flat_amount_minor, applies_to)
                VALUES (%s, %s, %s, %s, %s, 'all')
                RETURNING id
                """,
                [self.community_id(), name, kind, rate_bps, flat_amount_minor],
            )
            return cursor.fetchone()[0]

    def _set_monthly(self, demurrage_id=None, flat_id=None):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "UPDATE community SET monthly_charge_policy_id = %s, "
                "monthly_flat_fee_policy_id = %s WHERE id = %s",
                [demurrage_id, flat_id, self.community_id()],
            )
        clear_cache()

    def _admin_balance(self):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance_minor FROM account_balance WHERE name = %s",
                ["Administration Account #1"],
            )
            return cursor.fetchone()[0]

    def _status(self, period_id):
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT status FROM period WHERE id = %s", [period_id])
            return cursor.fetchone()[0]

    def _charge_runs(self, period_id):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM charge_run WHERE period_id = %s AND status = 'applied'",
                [period_id],
            )
            return cursor.fetchone()[0]

    def test_closing_applies_the_monthly_charge_and_closes(self):
        period_id = self._period()
        self._set_monthly(self._policy())
        self.post_payment(self.alice, self.bob, 10_000, "bread")

        response = self.client.post(f"/periods/{period_id}/close/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._status(period_id), "closed")
        self.assertEqual(self._charge_runs(period_id), 1)
        balances = self.balances()
        self.assertEqual(balances["Bob Bobson"], 9900)   # 1% of 100.00 charged
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT net_minor FROM community_balance_check")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_closing_refuses_without_a_monthly_charge(self):
        period_id = self._period()

        self.client.post(f"/periods/{period_id}/close/")

        self.assertEqual(self._status(period_id), "open")
        self.assertEqual(self._charge_runs(period_id), 0)

    def test_a_failed_close_rolls_back_the_charge(self):
        """If the period cannot close, the monthly charge must not stay applied."""
        from unittest.mock import patch

        from mlets.domain.errors import LedgerError
        from mlets.infra.charge_run import ChargeRunService

        period_id = self._period()
        self._set_monthly(self._policy())
        self.post_payment(self.alice, self.bob, 10_000, "bread")

        with patch.object(
            ChargeRunService, "close_period", side_effect=LedgerError("books do not balance")
        ):
            self.client.post(f"/periods/{period_id}/close/")

        self.assertEqual(self._status(period_id), "open")
        self.assertEqual(self._charge_runs(period_id), 0)
        self.assertEqual(self.balances()["Bob Bobson"], 10_000)

    def test_closing_again_does_not_charge_twice(self):
        period_id = self._period()
        self._set_monthly(self._policy())
        self.post_payment(self.alice, self.bob, 10_000, "bread")
        self.client.post(f"/periods/{period_id}/close/")

        # Reopen the period by hand to exercise the duplicate guard.
        with django_connection.cursor() as cursor:
            cursor.execute("UPDATE period SET status = 'open' WHERE id = %s", [period_id])
        self.client.post(f"/periods/{period_id}/close/")

        self.assertEqual(self._charge_runs(period_id), 1)
        self.assertEqual(self.balances()["Bob Bobson"], 9900)

    def test_the_monthly_policy_must_belong_to_this_community(self):
        import psycopg
        from psycopg.rows import dict_row

        from mlets.domain.errors import ValidationError
        from mlets.infra.ledger_repo import LedgerRepository
        from mlets.web.core.db import dsn

        with django_connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO community (slug, name, unit_name) VALUES (%s, %s, %s) RETURNING id",
                ["elsewhere-close", "Elsewhere", "Other"],
            )
            other = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO charge_policy (community_id, name, kind, rate_bps, applies_to) "
                "VALUES (%s, 'Foreign', 'demurrage', 100, 'all') RETURNING id",
                [other],
            )
            foreign_policy = cursor.fetchone()[0]

        conn = psycopg.connect(dsn(), row_factory=dict_row)
        try:
            repo = LedgerRepository(conn)
            community = repo.get_community(self.community_id())
            with self.assertRaises(ValidationError):
                repo.update_community_settings(
                    str(community.id),
                    name=community.name,
                    unit_name=community.unit_name,
                    contact_name=None,
                    contact_email=None,
                    contact_phone=None,
                    address_line1=None,
                    address_line2=None,
                    town=None,
                    postcode=None,
                    region=None,
                    transaction_fee_kind="none",
                    transaction_fee_rate_bps=0,
                    transaction_fee_payer_share_bps=5000,
                    transaction_fee_receiver_share_bps=5000,
                    monthly_charge_policy_id=str(foreign_policy),
                )
        finally:
            conn.rollback()
            conn.close()

    def test_flat_fee_is_applied_before_demurrage(self):
        period_id = self._period()
        flat = self._policy(kind="flat_per_period", name="Monthly fee", flat_amount_minor=100)
        demurrage = self._policy()
        self._set_monthly(demurrage_id=demurrage, flat_id=flat)
        self.post_payment(self.alice, self.bob, 10_000, "bread")

        self.client.post(f"/periods/{period_id}/close/")

        balances = self.balances()
        # Bob: 100.00 - 1.00 flat = 99.00; demurrage 1% of 99.00 = 0.99.
        self.assertEqual(balances["Bob Bobson"], 9801)
        # Alice: -100.00 - 1.00 flat; no demurrage on a debt.
        self.assertEqual(balances["Alice Aliceson"], -10_100)
        self.assertEqual(self._admin_balance(), 299)
        self.assertEqual(self._charge_runs(period_id), 2)

    def test_closing_with_only_a_flat_fee(self):
        period_id = self._period()
        flat = self._policy(kind="flat_per_period", name="Monthly fee", flat_amount_minor=100)
        self._set_monthly(flat_id=flat)
        self.post_payment(self.alice, self.bob, 10_000, "bread")

        self.client.post(f"/periods/{period_id}/close/")

        balances = self.balances()
        self.assertEqual(balances["Bob Bobson"], 9900)
        self.assertEqual(balances["Alice Aliceson"], -10_100)
        self.assertEqual(self._admin_balance(), 200)
        self.assertEqual(self._status(period_id), "closed")

    def test_demurrage_cannot_be_run_before_the_flat_fee(self):
        period_id = self._period()
        flat = self._policy(kind="flat_per_period", name="Monthly fee", flat_amount_minor=100)
        demurrage = self._policy()
        self._set_monthly(demurrage_id=demurrage, flat_id=flat)
        self.post_payment(self.alice, self.bob, 10_000, "bread")

        self.client.post(
            f"/periods/{period_id}/run-charges/", {"policy": str(demurrage)}
        )

        self.assertEqual(self._charge_runs(period_id), 0)
        self.assertEqual(self.balances()["Bob Bobson"], 10_000)
