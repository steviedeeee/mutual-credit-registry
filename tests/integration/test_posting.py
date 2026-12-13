"""Integration tests: the database must enforce the ledger rules.

These prove the guarantees are not merely application conventions:

  * an unbalanced payment cannot be committed (deferred constraint trigger)
  * a payment crossing communities is rejected
  * a self-transfer is rejected
  * the community always nets to zero
  * a reversal restores the previous balances
  * an idempotency key cannot be reused
  * balances are derived from the journal, never stored

Note on transactions: the balance constraint is a DEFERRABLE constraint
trigger, so it fires at COMMIT rather than at INSERT. These tests therefore
commit explicitly where the deferred check is the thing under test, and
leave the connection uncommitted otherwise (the fixture rolls back).
"""

from __future__ import annotations

import uuid
from datetime import date

import psycopg
import pytest

from mlets.domain.errors import DuplicatePaymentError, UnknownAccountError, ValidationError
from mlets.domain.models import AcknowledgementOutcome, PaymentLine
from mlets.domain.money import Money

pytestmark = pytest.mark.integration


def line(account_id: str, minor: int) -> PaymentLine:
    return PaymentLine(account_id=account_id, amount=Money(minor, scale=2))


def insert_payment_raw(
    conn,
    community_id: str,
    account_ids: list[str],
    amounts: list[int],
) -> str:
    """Insert a payment straight into the tables, bypassing the domain layer.

    The application already refuses malformed payments, so to prove the
    *database* also refuses them we have to bypass the application.
    """
    payment_id = conn.execute(
        "INSERT INTO payment (community_id, value_date) VALUES (%s, CURRENT_DATE) "
        "RETURNING id",
        (community_id,),
    ).fetchone()["id"]
    for account_id, amount in zip(account_ids, amounts, strict=True):
        conn.execute(
            "INSERT INTO payment_line (payment_id, account_id, amount_minor) "
            "VALUES (%s, %s, %s)",
            (payment_id, account_id, amount),
        )
    return payment_id


def test_a_trade_moves_value_between_two_members(repo, conn, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob

    repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=(
            line(alice_membership.account_id, -2500),
            line(bob_membership.account_id, 2500),
        ),
        description="bread",
        created_by="alice",
    )
    conn.commit()

    assert repo.account_balance(alice_membership.account_id).balance.minor == -2500
    assert repo.account_balance(bob_membership.account_id).balance.minor == 2500
    assert repo.community_net_minor(community.id) == 0


def test_the_application_refuses_an_unbalanced_payment(repo, community, alice, bob):
    """Defence in depth: the domain layer catches it before the database does."""
    from mlets.domain.errors import UnbalancedPaymentError

    _, alice_membership = alice
    _, bob_membership = bob

    with pytest.raises(UnbalancedPaymentError):
        repo.post_payment(
            community_id=community.id,
            value_date=date(2026, 3, 1),
            lines=(
                line(alice_membership.account_id, -2500),
                line(bob_membership.account_id, 2400),
            ),
        )


def test_the_database_refuses_an_unbalanced_payment(conn, community, alice, bob):
    """Even with the application bypassed, the constraint trigger stops it."""
    _, alice_membership = alice
    _, bob_membership = bob

    insert_payment_raw(
        conn,
        community.id,
        [alice_membership.account_id, bob_membership.account_id],
        [-2500, 2400],
    )
    # the violation surfaces at COMMIT, which is where the deferred
    # constraint trigger runs
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.commit()


def test_the_database_refuses_a_self_transfer(conn, community, alice):
    _, alice_membership = alice

    insert_payment_raw(
        conn,
        community.id,
        [alice_membership.account_id, alice_membership.account_id],
        [-2500, 2500],
    )
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.commit()


def test_the_database_refuses_a_payment_spanning_two_communities(
    conn, repo, community, alice
):
    other = repo.create_community(
        slug=f"otherville-{uuid.uuid4().hex[:8]}",
        name="Otherville",
        unit_name="Other Credits",
    )
    outsider = repo.create_member(member_number=f"X1-{uuid.uuid4().hex[:6]}")
    other_membership = repo.create_membership(
        community_id=other.id, member_id=outsider.id, member_number=outsider.member_number
    )
    _, alice_membership = alice

    # The community guard is a BEFORE trigger, so it fires at insert time.
    with pytest.raises(psycopg.errors.CheckViolation):
        insert_payment_raw(
            conn,
            community.id,
            [alice_membership.account_id, other_membership.account_id],
            [-2500, 2500],
        )


def test_a_reversal_restores_the_previous_balances(repo, conn, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob

    payment = repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=(
            line(alice_membership.account_id, -2500),
            line(bob_membership.account_id, 2500),
        ),
    )
    conn.commit()

    repo.reverse_payment(payment.id, created_by="trustee")
    conn.commit()

    assert repo.account_balance(alice_membership.account_id).balance.minor == 0
    assert repo.account_balance(bob_membership.account_id).balance.minor == 0
    assert repo.community_net_minor(community.id) == 0
    assert repo.get_payment(payment.id).status.value == "reversed"


def test_an_idempotency_key_cannot_be_reused(repo, conn, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob
    lines = (
        line(alice_membership.account_id, -2500),
        line(bob_membership.account_id, 2500),
    )

    repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=lines,
        idempotency_key="client-uuid-1",
    )
    conn.commit()

    with pytest.raises(DuplicatePaymentError):
        repo.post_payment(
            community_id=community.id,
            value_date=date(2026, 3, 1),
            lines=lines,
            idempotency_key="client-uuid-1",
        )


def test_acknowledgement_updates_the_payment_status(repo, conn, community, alice, bob):
    _, alice_membership = alice
    bob_member, bob_membership = bob

    payment = repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=(
            line(alice_membership.account_id, -2500),
            line(bob_membership.account_id, 2500),
        ),
    )
    conn.commit()

    repo.acknowledge_payment(
        payment.id,
        acknowledged_by=bob_member.id,
        outcome=AcknowledgementOutcome.ACKNOWLEDGED,
    )
    conn.commit()

    assert repo.get_payment(payment.id).status.value == "acknowledged"


def test_a_dispute_is_recorded(repo, conn, community, alice, bob):
    _, alice_membership = alice
    bob_member, bob_membership = bob

    payment = repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=(
            line(alice_membership.account_id, -2500),
            line(bob_membership.account_id, 2500),
        ),
    )
    conn.commit()

    repo.acknowledge_payment(
        payment.id,
        acknowledged_by=bob_member.id,
        outcome=AcknowledgementOutcome.DISPUTED,
        note="I never received this",
    )
    conn.commit()

    assert repo.get_payment(payment.id).status.value == "disputed"


def test_balances_are_derived_not_stored(repo, conn, community, alice, bob):
    """The balance comes from the journal; there is no counter to drift."""
    _, alice_membership = alice
    _, bob_membership = bob

    repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=(
            line(alice_membership.account_id, -1000),
            line(bob_membership.account_id, 1000),
        ),
    )
    repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 2),
        lines=(
            line(bob_membership.account_id, -400),
            line(alice_membership.account_id, 400),
        ),
    )
    conn.commit()

    alice_balance = repo.account_balance(alice_membership.account_id)
    assert alice_balance.balance.minor == -600
    assert alice_balance.turnover.minor == 1400
    assert alice_balance.transaction_count == 2
    assert repo.community_net_minor(community.id) == 0

    # And there is genuinely no stored counter to disagree with the journal:
    # account_balance is a VIEW over payment_line, not a table.
    stored = conn.execute(
        "SELECT table_type FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_name = 'account_balance'"
    ).fetchone()
    assert stored["table_type"] == "VIEW"


def test_an_unknown_account_is_rejected(repo, conn, community, alice):
    _, alice_membership = alice
    with pytest.raises(UnknownAccountError):
        repo.post_payment(
            community_id=community.id,
            value_date=date(2026, 3, 1),
            lines=(
                line(alice_membership.account_id, -2500),
                line("00000000-0000-0000-0000-000000000000", 2500),
            ),
        )


def test_the_system_analysis_report_always_reads_zero(repo, conn, community, alice, bob):
    """The legacy manual's section 6, automated."""
    _, alice_membership = alice
    _, bob_membership = bob

    repo.post_payment(
        community_id=community.id,
        value_date=date(2026, 3, 1),
        lines=(
            line(alice_membership.account_id, -1250),
            line(bob_membership.account_id, 1250),
        ),
    )
    conn.commit()

    check = repo.conn.execute(
        "SELECT net_minor, payments FROM community_balance_check WHERE community_id = %s",
        (community.id,),
    ).fetchone()
    assert check["net_minor"] == 0
    assert check["payments"] == 1


def test_a_community_is_fixed_at_two_decimals(repo):
    """The internal currency is 1:1 with the national currency, which is 2dp."""
    with pytest.raises(ValidationError):
        repo.create_community(
            slug=f"three-dp-{uuid.uuid4().hex[:8]}",
            name="Three Decimal Place",
            unit_name="Units",
            decimal_scale=3,
        )


def test_the_database_refuses_a_community_with_a_different_scale(conn):
    """The 2dp rule is structural, not only a check in the repository."""
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            """
            INSERT INTO community (slug, name, unit_name, decimal_scale)
            VALUES (%s, 'Three Decimal Place', 'Units', 3)
            """,
            [f"three-dp-{uuid.uuid4().hex[:8]}"],
        )
