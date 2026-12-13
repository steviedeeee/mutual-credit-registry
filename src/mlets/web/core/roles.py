"""The effective role for the current request.

A role belongs to a membership, not to a login. The middleware resolves the
membership selected by the URL and sets these context variables; the ``User``
properties then answer questions such as ``can_record_transactions`` for that
community. Outside a request the login's global role is the fallback, which
keeps management commands and the admin working.

Keeping the context in a variable rather than passing it through every view
means an existing permission check does not have to change when the same
person belongs to a second community.
"""

from __future__ import annotations

from contextvars import ContextVar, Token

ROLE_MEMBER = "member"
ROLE_RECORDER = "recorder"
ROLE_ACCOUNTANT = "accountant"
ROLE_TRUSTEE = "trustee"
ROLE_ADMINISTRATOR = "administrator"

ROLES = (ROLE_MEMBER, ROLE_RECORDER, ROLE_ACCOUNTANT, ROLE_TRUSTEE, ROLE_ADMINISTRATOR)

_MISSING = object()
_membership: ContextVar = ContextVar("mlets_effective_membership", default=_MISSING)
_role: ContextVar = ContextVar("mlets_effective_role", default=_MISSING)


def set_effective(membership, role: str) -> tuple[Token, Token]:
    return (_membership.set(membership), _role.set(role))


def reset_effective(tokens: tuple[Token, Token]) -> None:
    membership_token, role_token = tokens
    _membership.reset(membership_token)
    _role.reset(role_token)


def effective_membership(user):
    """The membership resolved for this request, if any."""
    value = _membership.get()
    if value is not _MISSING:
        return value
    return None


def effective_role(user) -> str:
    """The role this login holds in the selected community.

    A superuser is treated as an administrator everywhere; the explicit
    ``is_superuser`` checks remain alongside this.
    """
    value = _role.get()
    if value is not _MISSING:
        return value
    return getattr(user, "role", ROLE_MEMBER) or ROLE_MEMBER
