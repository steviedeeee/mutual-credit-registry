"""Who may see what.

Two rules, both from the decisions recorded in docs/06:

* Every lookup of a community's records is limited to that community. A UUID
  in a URL is never enough on its own.
* Ordinary members may see anyone's balance and turnover (clause 7), but only
  staff may see another member's statement. A member sees their own statement.

Staff are the administrator, recorder, accountant, trustee and superuser.
"""

from __future__ import annotations

from django.db import connection

from .roles import effective_membership, effective_role

STAFF_ROLES = {"administrator", "recorder", "accountant", "trustee"}


def is_staff_user(user) -> bool:
    return user.is_superuser or effective_role(user) in STAFF_ROLES


def is_own_membership(user, membership) -> bool:
    current = effective_membership(user)
    if current is not None:
        return str(current.id) == str(membership.id)
    return user.member is not None and str(user.member) == str(membership.member_id)


def acting_member_id(user) -> object | None:
    current = effective_membership(user)
    if current is not None:
        return current.member_id
    return user.member


def can_view_statement(user, membership) -> bool:
    """Staff, or the member themself, may see a statement."""
    return is_staff_user(user) or is_own_membership(user, membership)


def can_view_payment(user, payment_id, community_id) -> bool:
    """Staff, or a member who is one of the parties to the payment."""
    if is_staff_user(user):
        return True
    member_id = acting_member_id(user)
    if member_id is None:
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT 1
              FROM payment_line pl
              JOIN ledger_account a ON a.id = pl.account_id
              JOIN membership ms ON ms.account_id = a.id
             WHERE pl.payment_id = %s
               AND ms.member_id = %s
               AND ms.community_id = %s
             LIMIT 1
            """,
            [payment_id, member_id, community_id],
        )
        return cursor.fetchone() is not None
