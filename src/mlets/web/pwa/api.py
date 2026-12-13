"""JSON API for the member PWA.

Everything is scoped by the community in the path. The middleware has already
resolved it and checked that a membership-linked login belongs to it. A login
without a membership in this community gets 403, and an anonymous request gets
401; neither is redirected to an HTML login page.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from functools import wraps

from django.db import connection, transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from mlets.domain.errors import DuplicatePaymentError, LedgerError, ValidationError
from mlets.domain.fees import compute_transaction_fee
from mlets.domain.models import PaymentLine
from mlets.domain.money import Money
from mlets.web.accounts.models import Member
from mlets.web.communities.models import Period
from mlets.web.core.db import ledger_repo, query_all, query_one
from mlets.web.ledger.statements import CORRECTION_NOTICE, build_statement
from mlets.web.listings.models import Listing, ListingCategory

PROFILE_FIELDS = (
    "first_name",
    "last_name",
    "email",
    "phone",
    "alt_phone",
    "address_line1",
    "address_line2",
    "town",
    "postcode",
    "region",
)


def api_member(view):
    """Require a signed-in login linked to a membership in this community."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Sign in required."}, status=401)
        if getattr(request, "membership", None) is None:
            return JsonResponse(
                {"error": "This login is not linked to a membership in this community."},
                status=403,
            )
        return view(request, *args, **kwargs)

    return wrapper


def _body(request: HttpRequest) -> dict:
    try:
        payload = json.loads(request.body or b"{}")
    except (ValueError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _amount(minor: int) -> str:
    sign = "-" if minor < 0 else ""
    digits = str(abs(int(minor))).rjust(3, "0")
    return f"{sign}{digits[:-2]}.{digits[-2:]}"


def _summary(request) -> dict:
    membership = request.membership
    row = query_one(
        """
        SELECT COALESCE(balance_minor, 0)::bigint AS balance_minor,
               COALESCE(turnover_minor, 0)::bigint AS turnover_minor,
               COALESCE(transaction_count, 0)::integer AS transaction_count
          FROM account_balance WHERE membership_id = %s
        """,
        [membership.id],
    ) or {"balance_minor": 0, "turnover_minor": 0, "transaction_count": 0}
    community = request.community
    return {
        "community": {
            "slug": community["slug"],
            "name": community["name"],
            "unit_name": community["unit_name"],
            "decimal_scale": community["decimal_scale"],
            "contact_email": community["contact_email"],
            "town": community["town"],
            "region": community["region"],
        },
        "membership": {
            "id": str(membership.id),
            "member_number": membership.member_number,
            "role": membership.role,
            "expires_on": membership.expires_on.isoformat()
            if membership.expires_on
            else None,
        },
        "member": _member_payload(membership.member),
        "balance_minor": row["balance_minor"],
        "turnover_minor": row["turnover_minor"],
        "transaction_count": row["transaction_count"],
    }


def _member_payload(member: Member) -> dict:
    return {
        "id": str(member.id),
        "member_number": member.member_number,
        "first_name": member.first_name,
        "last_name": member.last_name,
        "display_name": member.display_name or member.full_name,
        "email": member.email,
        "phone": member.phone,
        "alt_phone": member.alt_phone,
        "address_line1": member.address_line1,
        "address_line2": member.address_line2,
        "town": member.town,
        "postcode": member.postcode,
        "region": member.region,
        "joined_on": member.joined_on.isoformat() if member.joined_on else None,
    }


@api_member
@require_http_methods(["GET", "PATCH"])
def me(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        return JsonResponse(_summary(request))
    return _update_me(request)


def _update_me(request: HttpRequest) -> HttpResponse:
    payload = _body(request)
    values = {field: payload.get(field) for field in PROFILE_FIELDS if field in payload}
    if not values:
        return JsonResponse({"error": "No editable fields were supplied."}, status=400)
    for field in ("first_name", "last_name"):
        if field in values and not str(values[field] or "").strip():
            return JsonResponse({"error": "A first and last name are required."}, status=400)
    with transaction.atomic():
        Member.objects.filter(id=request.membership.member_id).update(**values)
    request.membership.member = Member.objects.get(id=request.membership.member_id)
    return JsonResponse(_summary(request))


@api_member
@require_http_methods(["GET"])
def periods(request: HttpRequest) -> HttpResponse:
    rows = Period.objects.filter(community=request.community["id"]).order_by("-opens_on")
    return JsonResponse(
        {
            "periods": [
                {
                    "id": str(period.id),
                    "label": period.label,
                    "opens_on": period.opens_on.isoformat(),
                    "closes_on": period.closes_on.isoformat(),
                    "status": period.status,
                }
                for period in rows
            ]
        }
    )


@api_member
@require_http_methods(["GET"])
def statement(request: HttpRequest) -> HttpResponse:
    raw = request.GET.get("period", "")
    period = None
    if raw and raw != "all":
        period = get_object_or_404(
            Period, id=raw, community=request.community["id"]
        )
    data = build_statement(request.community, request.membership, period)
    return JsonResponse(
        {
            "period": (
                {"id": str(period.id), "label": period.label}
                if period is not None
                else None
            ),
            "opening_minor": data.opening_minor,
            "closing_minor": data.closing_minor,
            "period_credit_minor": data.period_credit_minor,
            "period_debit_minor": data.period_debit_minor,
            "lifetime_credit_minor": data.lifetime_credit_minor,
            "lifetime_debit_minor": data.lifetime_debit_minor,
            "transaction_count": data.transaction_count,
            "as_of": data.as_of.isoformat(),
            "correction_notice": CORRECTION_NOTICE,
            "rows": [
                {
                    "date": row.date.isoformat(),
                    "account_label": row.account_label,
                    "description": row.description,
                    "kind": row.kind,
                    "amount_minor": row.amount_minor,
                    "balance_minor": row.balance_minor,
                }
                for row in data.rows
            ],
        }
    )


@api_member
@require_http_methods(["GET"])
def payments(request: HttpRequest) -> HttpResponse:
    limit = min(max(int(request.GET.get("limit", "20") or 20), 1), 100)
    data = build_statement(request.community, request.membership, None)
    rows = list(reversed(data.rows[-limit:]))
    return JsonResponse(
        {
            "payments": [
                {
                    "date": row.date.isoformat(),
                    "account_label": row.account_label,
                    "description": row.description,
                    "kind": row.kind,
                    "amount_minor": row.amount_minor,
                    "balance_minor": row.balance_minor,
                }
                for row in rows
            ],
            "balance_minor": data.closing_minor,
        }
    )


@api_member
@require_http_methods(["POST"])
def record_payment(request: HttpRequest) -> HttpResponse:
    payload = _body(request)
    community = request.community
    payer = request.membership
    if payer.status != "active":
        return JsonResponse({"error": "This membership is not active."}, status=403)

    receiver_number = str(payload.get("to") or "").strip()
    description = str(payload.get("description") or "").strip()
    value_date_text = str(payload.get("value_date") or "").strip()
    amount_text = str(payload.get("amount") or "").strip()
    idempotency_key = str(payload.get("idempotency_key") or "").strip() or uuid.uuid4().hex

    if not receiver_number:
        return JsonResponse({"error": "Choose a payee."}, status=400)
    try:
        amount = Money.parse(amount_text, scale=community["decimal_scale"])
    except (ValidationError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    if amount.minor <= 0:
        return JsonResponse({"error": "The amount must be greater than zero."}, status=400)

    receiver = query_one(
        """
        SELECT ms.id, ms.account_id, ms.member_number
          FROM membership ms
         WHERE ms.community_id = %s AND ms.member_number = %s
           AND ms.status = 'active'
        """,
        [community["id"], receiver_number],
    )
    if receiver is None:
        return JsonResponse({"error": "No active member has that trading number."}, status=404)
    if str(receiver["id"]) == str(payer.id):
        return JsonResponse({"error": "You cannot pay yourself."}, status=400)

    try:
        value_date = date.fromisoformat(value_date_text) if value_date_text else date.today()
    except ValueError:
        return JsonResponse({"error": "The date is not valid."}, status=400)

    fee = compute_transaction_fee(
        amount,
        kind=community["transaction_fee_kind"],
        rate_bps=community["transaction_fee_rate_bps"],
        payer_share_bps=community["transaction_fee_payer_share_bps"],
        receiver_share_bps=community["transaction_fee_receiver_share_bps"],
    )
    try:
        with ledger_repo() as repo:
            administration = repo.administration_account(str(community["id"]))
            lines = [
                PaymentLine(
                    account_id=str(payer.account),
                    amount=-(amount + fee.payer),
                ),
                PaymentLine(
                    account_id=str(receiver["account_id"]),
                    amount=amount - fee.receiver,
                ),
            ]
            if fee.is_charged:
                lines.append(
                    PaymentLine(
                        account_id=str(administration.id),
                        amount=fee.total,
                    )
                )
            payment = repo.post_payment(
                community_id=str(community["id"]),
                value_date=value_date,
                lines=tuple(lines),
                description=description or "Payment",
                idempotency_key=idempotency_key,
                created_by=str(request.user),
                source="pwa",
            )
    except DuplicatePaymentError:
        return JsonResponse({"duplicate": True, "ok": True})
    except (LedgerError, ValidationError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    return JsonResponse(
        {
            "ok": True,
            "payment": {
                "id": str(payment.id),
                "value_date": value_date.isoformat(),
                "to": receiver_number,
                "amount_minor": amount.minor,
                "fee_minor": fee.total.minor,
                "description": description or "Payment",
            },
        },
        status=201,
    )


@api_member
@require_http_methods(["GET"])
def lookup_member(request: HttpRequest, member_number: str) -> HttpResponse:
    """Member Lookup: trading number, balance and turnover, nothing else."""
    row = query_one(
        """
        SELECT ms.member_number,
               COALESCE(ab.balance_minor, 0)::bigint AS balance_minor,
               COALESCE(ab.turnover_minor, 0)::bigint AS turnover_minor
          FROM membership ms
          LEFT JOIN account_balance ab ON ab.membership_id = ms.id
         WHERE ms.community_id = %s AND ms.member_number = %s
        """,
        [request.community["id"], member_number],
    )
    if row is None:
        return JsonResponse({"error": "No member has that trading number."}, status=404)
    return JsonResponse(
        {
            "member_number": row["member_number"],
            "balance_minor": row["balance_minor"],
            "turnover_minor": row["turnover_minor"],
            "unit_name": request.community["unit_name"],
        }
    )


@api_member
@require_http_methods(["GET"])
def categories(request: HttpRequest) -> HttpResponse:
    rows = ListingCategory.objects.filter(
        community=request.community["id"]
    ).order_by("sort_order", "name")
    return JsonResponse(
        {
            "categories": [
                {"id": str(row.id), "name": row.name, "slug": row.slug}
                for row in rows
            ]
        }
    )


def _listing_payload(row) -> dict:
    return {
        "id": str(row["id"]),
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "published_on": row["published_on"].isoformat() if row["published_on"] else None,
        "expires_on": row["expires_on"].isoformat() if row["expires_on"] else None,
        "status": row["status"],
        "category": row["category"],
        "author_number": row["member_number"],
        "author_name": row["author_name"],
        "mine": bool(row["mine"]),
    }


@api_member
@require_http_methods(["GET"])
def listings(request: HttpRequest) -> HttpResponse:
    kind = request.GET.get("kind", "").strip()
    category = request.GET.get("category", "").strip()
    mine = request.GET.get("mine") == "1"
    rows = query_all(
        """
        SELECT l.id, l.kind, l.title, l.body, l.published_on, l.expires_on,
               l.status,
               COALESCE(c.name, '') AS category,
               m.member_number,
               TRIM(COALESCE(m.first_name || ' ' || m.last_name, '')) AS author_name,
               (l.author_id = %s) AS mine
          FROM listing l
          JOIN member m ON m.id = l.author_id
          LEFT JOIN listing_category c ON c.id = l.category_id
         WHERE l.community_id = %s
           AND (%s OR (l.status = 'active'
                AND (l.expires_on IS NULL OR l.expires_on >= CURRENT_DATE)))
           AND (%s = '' OR l.kind = %s)
           AND (%s = '' OR l.category_id::text = %s)
         ORDER BY l.published_on DESC, l.created_at DESC
         LIMIT 200
        """,
        [
            request.membership.member_id,
            request.community["id"],
            mine,
            kind,
            kind,
            category,
            category,
        ],
    )
    return JsonResponse({"listings": [_listing_payload(row) for row in rows]})


def _clean_listing(payload: dict, community_id) -> tuple[dict | None, str | None]:
    kind = str(payload.get("kind") or "").strip()
    title = str(payload.get("title") or "").strip()
    body = str(payload.get("body") or "").strip()
    if kind not in {"offer", "request"}:
        return None, "Choose offer or request."
    if not title:
        return None, "Give the listing a title."
    category_id = str(payload.get("category_id") or "").strip() or None
    if category_id and not ListingCategory.objects.filter(
        id=category_id, community=community_id
    ).exists():
        return None, "That category does not exist."
    expires_on = str(payload.get("expires_on") or "").strip() or None
    if expires_on:
        try:
            expires_on = date.fromisoformat(expires_on)
        except ValueError:
            return None, "The expiry date is not valid."
    return {
        "kind": kind,
        "title": title,
        "body": body,
        "category_id": category_id,
        "expires_on": expires_on,
    }, None


@api_member
@require_http_methods(["POST"])
def create_listing(request: HttpRequest) -> HttpResponse:
    payload = _body(request)
    cleaned, error = _clean_listing(payload, request.community["id"])
    if error:
        return JsonResponse({"error": error}, status=400)
    key = str(payload.get("idempotency_key") or "").strip()
    if key:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO idempotency_record (key, community_id, endpoint, request_hash)
                VALUES (%s, %s, 'pwa.listing.create', %s)
                ON CONFLICT (community_id, key) DO NOTHING
                RETURNING key
                """,
                [key, request.community["id"], cleaned["title"]],
            )
            if cursor.fetchone() is None:
                return JsonResponse({"duplicate": True, "ok": True})
    listing = Listing.objects.create(
        community=request.community["id"],
        author_id=request.membership.member_id,
        kind=cleaned["kind"],
        title=cleaned["title"],
        body=cleaned["body"],
        category_id=cleaned["category_id"],
        published_on=date.today(),
        expires_on=cleaned["expires_on"],
        status="active",
    )
    return JsonResponse({"ok": True, "id": str(listing.id)}, status=201)


@api_member
@require_http_methods(["PATCH", "DELETE"])
def listing_detail(request: HttpRequest, listing_id) -> HttpResponse:
    listing = get_object_or_404(
        Listing,
        id=listing_id,
        community=request.community["id"],
        author_id=request.membership.member_id,
    )
    if request.method == "DELETE":
        listing.status = "archived"
        listing.save(update_fields=["status", "updated_at"])
        return JsonResponse({"ok": True})
    if listing.status != "active":
        return JsonResponse({"error": "Only an active listing can be edited."}, status=400)
    cleaned, error = _clean_listing(_body(request), request.community["id"])
    if error:
        return JsonResponse({"error": error}, status=400)
    for field, value in cleaned.items():
        setattr(listing, field, value)
    listing.save()
    return JsonResponse({"ok": True, "id": str(listing.id)})


@api_member
@require_http_methods(["GET"])
def announcements(request: HttpRequest) -> HttpResponse:
    rows = query_all(
        """
        SELECT a.id, a.title, a.body, a.published_on,
               TRIM(COALESCE(m.first_name || ' ' || m.last_name, '')) AS author
          FROM announcement a
          LEFT JOIN member m ON m.id = a.author_id
         WHERE a.community_id = %s
         ORDER BY a.published_on DESC, a.created_at DESC
        """,
        [request.community["id"]],
    )
    return JsonResponse(
        {
            "announcements": [
                {
                    "id": str(row["id"]),
                    "title": row["title"],
                    "body": row["body"],
                    "published_on": row["published_on"].isoformat()
                    if row["published_on"]
                    else None,
                    "author": row["author"],
                }
                for row in rows
            ]
        }
    )


@api_member
@require_http_methods(["GET"])
def qr(request: HttpRequest) -> HttpResponse:
    import segno

    url = request.build_absolute_uri(
        f"/c/{request.community['slug']}/pay?to={request.membership.member_number}"
    )
    svg = segno.make(url, error="m").svg_inline(scale=6, border=2, dark="#1c1f24", light="#ffffff")
    return JsonResponse(
        {
            "url": url,
            "member_number": request.membership.member_number,
            "svg": svg,
        }
    )
