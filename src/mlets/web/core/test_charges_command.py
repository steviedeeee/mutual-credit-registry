"""Tests for the charge-run command and the membership closure warning."""

from __future__ import annotations

import json
from datetime import date, timedelta
from io import StringIO

import pytest
from django.contrib.admin.sites import AdminSite
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection as django_connection
from django.test import RequestFactory

from mlets.domain.models import ChargeKind
from mlets.web.accounts.admin import MembershipAdmin
from mlets.web.accounts.models import Membership
from mlets.web.core.db import query_one
from mlets.web.core.testing import CommunityConfiguredTestCase


class RunChargesCommandTests(CommunityConfiguredTestCase):
    """The charge run must be reachable without a browser."""

    def setUp(self) -> None:
        super().setUp()
        self.policy_name = "Demurrage 1%"
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO charge_policy (community_id, name, kind, rate_bps, applies_to)
                VALUES (%s, %s, 'demurrage', 100, 'all')
                """,
                [self.community_id(), self.policy_name],
            )
        self.post_payment(self.bob, self.alice, 10_000, "bread")
        # A period that always covers today. Anchoring it to the 1st and the
        # 28th fails on the 29th-31st, when no open period covers today.
        today = date.today()
        with django_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO period (community_id, label, opens_on, closes_on, status)
                VALUES (%s, 'This month', %s, %s, 'open')
                """,
                [
                    self.community_id(),
                    today - timedelta(days=1),
                    today + timedelta(days=1),
                ],
            )

    def _run(self, *args: str) -> tuple[str, Exception | None]:
        out = StringIO()
        try:
            call_command("run_charges", *args, stdout=out)
        except CommandError as exc:
            return out.getvalue(), exc
        return out.getvalue(), None

    def test_a_dry_run_reports_but_posts_nothing(self):
        output, error = self._run(
            "--current-period",
            "--policy",
            self.policy_name,
            "--dry-run",
        )
        assert error is None, error
        assert "Would charge 1 member" in output
        assert query_one("SELECT count(*) AS n FROM charge_run")["n"] == 0

    def test_the_charges_are_applied(self):
        output, error = self._run("--current-period", "--policy", self.policy_name)
        assert error is None, error
        assert "Charged 1 member" in output

        balances = self.balances()
        # Alice is in credit by 100.00 and pays 1% of it.
        assert balances["Alice Aliceson"] == 9900
        assert balances["Bob Bobson"] == -10_000

    def test_it_refuses_without_a_period(self):
        _, error = self._run("--policy", self.policy_name)
        assert error is not None
        assert "period" in str(error).lower()

    def test_it_refuses_an_unknown_policy(self):
        _, error = self._run("--current-period", "--policy", "No Such Policy")
        assert error is not None
        assert "policy" in str(error).lower()


class MembershipClosureWarningTests(CommunityConfiguredTestCase):
    """Clause 11: the software warns, it does not block."""

    def setUp(self) -> None:
        super().setUp()
        from django.contrib.auth import get_user_model

        self.admin = MembershipAdmin(Membership, AdminSite())
        self.factory = RequestFactory()
        self.user = get_user_model().objects.create_user(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )

    def _save(self, membership_id, status: str):
        """Save the membership through the admin, as an administrator would."""
        membership = Membership.objects.get(id=membership_id)
        request = self.factory.post("/admin/")
        request.user = self.user
        request.session = {}
        request._messages = FallbackStorage(request)
        membership.status = status
        self.admin.save_model(request, membership, None, change=True)
        return list(request._messages)

    def test_closing_a_membership_with_a_debt_warns_but_does_not_block(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        messages = self._save(self.alice.id, "closed")

        assert messages, "expected a warning"
        text = " ".join(str(m) for m in messages)
        assert "-25.00" in text
        assert "has not been written off" in text

        # And the membership really was closed.
        assert Membership.objects.get(id=self.alice.id).status == "closed"

    def test_closing_a_membership_in_credit_does_not_warn(self):
        messages = self._save(self.bob.id, "closed")

        assert not [m for m in messages if "still outstanding" in str(m)]

    def test_closing_a_membership_that_is_not_changing_status_does_not_warn(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")
        request = self.factory.post("/admin/")
        request.user = self.user
        request.session = {}
        request._messages = FallbackStorage(request)

        # The status is not changing, so save_model is not the hook under test.
        self.admin.save_model(request, Membership.objects.get(id=self.alice.id), None, change=True)

        assert not [m for m in request._messages if "still outstanding" in str(m)]

    def test_closing_a_membership_is_audited_with_the_debt(self):
        self.post_payment(self.alice, self.bob, 2500, "bread")

        self._save(self.alice.id, "closed")

        event = query_one(
            "SELECT actor, action, before, after FROM audit_event "
            "WHERE object_type = 'membership' AND object_id = %s "
            "ORDER BY id DESC LIMIT 1",
            [str(self.alice.id)],
        )

        assert event is not None
        assert event["actor"] == "admin"
        assert event["action"] == "membership.status_changed"

        before = json.loads(event["before"])
        after = json.loads(event["after"])
        assert before == {"status": "active"}
        assert after["status"] == "closed"
        assert after["balance_minor"] == -2500


@pytest.fixture(autouse=True)
def _charge_policy_kind_exists():
    """Guard against the enum and the schema drifting apart."""
    assert ChargeKind.DEMURRAGE.value == "demurrage"
