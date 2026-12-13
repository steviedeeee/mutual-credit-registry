"""Resolving the community this request administers.

The schema has always been multi-community: ``community_id`` is on every
table. The web layer now resolves the community from the URL path
(``/c/<slug>/``), and the middleware sets it for the duration of the request.
``current_community()`` reads that request-scoped value; outside a request it
falls back to the configured single community.

The single-community deployment remains a setup option: it uses the community
named by ``MLETS_COMMUNITY_SLUG`` and redirects ``/`` to that community's
canonical path.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from functools import lru_cache

from django.conf import settings

from .db import query_one

_MISSING = object()
_current: ContextVar = ContextVar("mlets_current_community", default=_MISSING)


@lru_cache(maxsize=64)
def _community_row(slug: str):
    if not slug:
        return None
    return query_one(
        "SELECT id, slug, name, unit_name, decimal_scale, status, "
        "balance_visibility, contact_name, contact_email, contact_phone, "
        "address_line1, address_line2, town, postcode, region, "
        "transaction_fee_kind, transaction_fee_rate_bps, "
        "transaction_fee_payer_share_bps, transaction_fee_receiver_share_bps, "
        "administration_account_id, monthly_flat_fee_policy_id, "
        "monthly_charge_policy_id "
        "FROM community WHERE slug = %s",
        [slug],
    )


def community_by_slug(slug: str | None) -> dict | None:
    if not slug:
        return None
    return _community_row(slug)


def set_current_community(community: dict | None) -> Token:
    return _current.set(community)


def reset_current_community(token: Token) -> None:
    _current.reset(token)


def current_community() -> dict | None:
    """The community for this request, or the configured one outside a request."""
    value = _current.get()
    if value is not _MISSING:
        return value
    return community_by_slug(settings.MLETS_COMMUNITY_SLUG)


def community_id() -> str | None:
    row = current_community()
    return str(row["id"]) if row else None


def clear_cache() -> None:
    """Forget the cached communities. Call after creating or changing one."""
    _community_row.cache_clear()
