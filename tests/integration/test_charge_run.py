"""Period end, end to end.

Proves that a charge run:

  * charges only the members in credit
  * charges nobody who is in debt
  * leaves the community netting to exactly zero
  * records what it did
  * cannot be run twice for the same period and policy
  * writes opening and closing snapshots when the period closes
"""

from __future__ import annotations

from datetime import date

import pytest

from mlets.domain.errors import DuplicatePaymentError, LedgerError, PeriodClosedError
from mlets.domain.models import ChargeKind
from mlets.infra.charge_run import ChargeRunService

pytestmark = pytest.mark.integration


@pytest.fixture()
def service(repo):
    return ChargeRunService(repo)


def pay(repo, community, sender_account, receiver_account, minor, when=date(2026, 3, 1)):
    from mlets.domain.models import PaymentLine
    from mlets.domain.money import Money

    return repo.post_payment(
        community_id=community.id,
        value_date=when,
        lines=(
            PaymentLine(account_id=sender_account, amount=Money(-minor, scale=2)),
            PaymentLine(account_id=receiver_account, amount=Money(minor, scale=2)),
        ),
    )


def test_closing_a_community_that_does_not_net_to_zero_is_refused(
    repo, service, community, monkeypatch
):
    """The books must balance before anything is frozen."""
    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )

    monkeypatch.setattr(repo, "community_net_minor", lambda community_id: 500)

    with pytest.raises(LedgerError):
        service.close_period(community_id=community.id, period_id=period.id)

    status = repo.conn.execute(
        "SELECT status FROM period WHERE id = %s", (period.id,)
    ).fetchone()["status"]
    assert status == "open"


def test_a_charge_run_charges_only_members_in_credit(
    repo, service, community, alice, bob, system_account
):
    _, alice_membership = alice
    _, bob_membership = bob

    # Bob pays Alice 100.00, so Bob is in debt and Alice is in credit.
    pay(repo, community, bob_membership.account_id, alice_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )

    result = service.run_charges(
        community_id=community.id, period_id=period.id, policy_id=policy.id
    )
    repo.conn.commit()

    # Only Alice is in credit, so only Alice is charged: 1% of 100.00.
    assert result.members_charged == 1
    assert result.total_minor == 100

    assert repo.account_balance(alice_membership.account_id).balance.minor == 9900
    assert repo.account_balance(bob_membership.account_id).balance.minor == -10_000

    # And the community still nets to exactly zero.
    assert repo.community_net_minor(community.id) == 0


def test_nobody_in_debt_is_charged(repo, service, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob

    # Alice goes 100.00 into debt; Bob is in credit.
    pay(repo, community, alice_membership.account_id, bob_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )

    result = service.run_charges(
        community_id=community.id, period_id=period.id, policy_id=policy.id
    )
    repo.conn.commit()

    assert result.members_charged == 1  # Bob, who is in credit
    assert repo.account_balance(alice_membership.account_id).balance.minor == -10_000
    assert repo.account_balance(bob_membership.account_id).balance.minor == 9900


def test_a_charge_run_cannot_be_run_twice(repo, service, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob
    pay(repo, community, bob_membership.account_id, alice_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )

    service.run_charges(
        community_id=community.id, period_id=period.id, policy_id=policy.id
    )
    repo.conn.commit()

    with pytest.raises(DuplicatePaymentError):
        service.run_charges(
            community_id=community.id, period_id=period.id, policy_id=policy.id
        )


def test_a_dry_run_writes_nothing(repo, service, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob
    pay(repo, community, bob_membership.account_id, alice_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )

    result = service.run_charges(
        community_id=community.id,
        period_id=period.id,
        policy_id=policy.id,
        dry_run=True,
    )
    repo.conn.commit()

    assert result.dry_run is True
    assert result.members_charged == 1
    assert result.total_minor == 100

    # Nothing was written: no charge run for this period, no payments,
    # balances unchanged.
    runs = repo.conn.execute(
        "SELECT count(*) n FROM charge_run WHERE period_id = %s", (period.id,)
    ).fetchone()
    assert runs["n"] == 0
    assert repo.account_balance(alice_membership.account_id).balance.minor == 10_000


def test_closing_a_period_writes_the_snapshots(repo, service, community, alice, bob):
    _, alice_membership = alice
    _, bob_membership = bob
    pay(repo, community, bob_membership.account_id, alice_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )
    service.run_charges(
        community_id=community.id, period_id=period.id, policy_id=policy.id
    )
    repo.conn.commit()

    result = service.close_period(
        community_id=community.id, period_id=period.id, closed_by="accountant"
    )
    repo.conn.commit()

    assert result.net_minor == 0
    snapshots = {s.membership_id: s for s in result.balances}
    alice_snapshot = snapshots[alice_membership.id]
    # Opening was before the charge; closing is after it.
    assert alice_snapshot.opening_balance.minor == 10_000
    assert alice_snapshot.closing_balance.minor == 9900
    # The trade and the charge both fall inside the period.
    assert alice_snapshot.transaction_count == 2
    assert alice_snapshot.balance_to_turnover_bp is not None

    # A closed period refuses further work.
    with pytest.raises(PeriodClosedError):
        service.run_charges(
            community_id=community.id, period_id=period.id, policy_id=policy.id
        )


def test_the_charge_is_credited_to_the_administration_account(
    repo, service, community, alice, bob
):
    _, alice_membership = alice
    _, bob_membership = bob
    pay(repo, community, bob_membership.account_id, alice_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )
    service.run_charges(
        community_id=community.id, period_id=period.id, policy_id=policy.id
    )
    repo.conn.commit()

    admin = repo.administration_account(str(community.id))
    assert repo.account_balance(admin.id).balance.minor == 100
    assert admin.name == "Administration Account #1"


def test_the_rounding_dust_is_reported_not_posted(repo, service, community, alice, bob):
    """Only one community account is in use, so the dust is a reported figure."""
    _, alice_membership = alice
    _, bob_membership = bob
    pay(repo, community, bob_membership.account_id, alice_membership.account_id, 10_000)
    repo.conn.commit()

    period = service.open_period(
        community_id=community.id,
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    policy = repo.create_charge_policy(
        community_id=community.id,
        name="Demurrage 1%",
        kind=ChargeKind.DEMURRAGE,
        rate_bps=100,
    )
    result = service.run_charges(
        community_id=community.id, period_id=period.id, policy_id=policy.id
    )
    repo.conn.commit()

    assert result.dust_numerator == 0
    # No second community account was created.
    accounts = repo.conn.execute(
        "SELECT count(*) n FROM ledger_account WHERE community_id = %s AND kind = 'system'",
        (community.id,),
    ).fetchone()
    assert accounts["n"] == 1
