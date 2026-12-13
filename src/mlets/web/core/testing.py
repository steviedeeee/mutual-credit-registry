"""Shared base class for the web tests.

Django's ``TestCase`` wraps each test in a transaction on Django's own
connection. The domain layer deliberately uses a *separate* psycopg
connection, because it has to be able to COMMIT for the deferred balance
constraint to fire. That means ``TransactionTestCase`` semantics: real
commits, and an explicit clean-up of the domain tables afterwards.
"""

from __future__ import annotations

from datetime import date

from django.db import connection as django_connection
from django.test import TransactionTestCase, override_settings

from mlets.domain.models import PaymentLine
from mlets.domain.money import Money
from mlets.infra.ledger_repo import LedgerRepository

from .community import clear_cache

#: Every domain table, so a test leaves nothing behind.
DOMAIN_TABLES = (
    "idempotency_record",
    "audit_event",
    "announcement",
    "listing",
    "listing_category",
    "period_balance",
    "charge_run_item",
    "charge_run",
    "charge_policy",
    "acknowledgement",
    "payment_line",
    "payment",
    "period",
    "membership",
    "ledger_account",
    "member",
    "community",
)


class MletsTestCase(TransactionTestCase):
    """A test case with a community, two members and a ledger account."""

    slug = "test-community"

    def setUp(self) -> None:
        super().setUp()
        self._flush_domain()
        self._seed()

    def tearDown(self) -> None:
        self._flush_domain()
        clear_cache()
        super().tearDown()

    # -- helpers ------------------------------------------------------

    def _flush_domain(self) -> None:
        with django_connection.cursor() as cursor:
            cursor.execute(f"TRUNCATE {', '.join(DOMAIN_TABLES)} CASCADE;")

    def _seed(self) -> None:
        # The domain layer uses its own connection, so the seed data has to be
        # committed on that connection too, not only on Django's. Creating the
        # community through the repository also creates its Administration
        # Account #1 and links it, which the charge run depends on.
        conn = self.repo_connection()
        try:
            repo = LedgerRepository(conn)
            with conn.transaction():
                community = repo.create_community(
                    slug=self.slug,
                    name="Testville Mutual Credit",
                    unit_name="Testville Credits",
                )
                community_id = str(community.id)
                self.alice_member, self.alice = self._make_member(
                    repo, community_id, "A1", "Alice"
                )
                self.bob_member, self.bob = self._make_member(
                    repo, community_id, "B1", "Bob"
                )
        finally:
            conn.close()
        clear_cache()

    def _make_member(self, repo, community_id, number, first_name):
        member = repo.create_member(
            member_number=number,
            first_name=first_name,
            last_name=f"{first_name}son",
            email=f"{first_name.lower()}@example.org",
        )
        membership = repo.create_membership(
            community_id=str(community_id),
            member_id=str(member.id),
            member_number=number,
            account_name=f"{first_name} {first_name}son",
        )
        return member, membership

    def repo_connection(self):
        """A psycopg connection for the domain layer, using Django's settings."""
        import psycopg
        from psycopg.rows import dict_row

        from mlets.web.core.db import dsn

        return psycopg.connect(dsn(), row_factory=dict_row)

    def community_id(self):
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT id FROM community WHERE slug = %s", [self.slug])
            return cursor.fetchone()[0]

    def post_payment(self, sender, receiver, minor, description="", when=date(2026, 3, 1)):
        """Record a payment through the domain layer."""
        conn = self.repo_connection()
        try:
            repo = LedgerRepository(conn)
            with conn.transaction():
                return repo.post_payment(
                    community_id=str(self.community_id()),
                    value_date=when,
                    lines=(
                        PaymentLine(account_id=str(sender.account_id), amount=Money(-minor, 2)),
                        PaymentLine(account_id=str(receiver.account_id), amount=Money(minor, 2)),
                    ),
                    description=description,
                    created_by="test",
                )
        finally:
            conn.close()

    def balances(self) -> dict[str, int]:
        with django_connection.cursor() as cursor:
            cursor.execute(
                "SELECT name, balance_minor FROM account_balance "
                "WHERE kind = 'member' ORDER BY name"
            )
            return {row[0]: row[1] for row in cursor.fetchall()}


@override_settings(
    MLETS_COMMUNITY_SLUG="test-community",
    MLETS_BACKUP_ON_LOGOUT=False,
    MLETS_SEND_STATEMENTS_ON_CLOSE=False,
)
class CommunityConfiguredTestCase(MletsTestCase):
    """A MletsTestCase with the community slug wired into the settings."""

    def setUp(self) -> None:
        super().setUp()
        clear_cache()
