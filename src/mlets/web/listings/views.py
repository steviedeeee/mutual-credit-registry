"""The bulletin board: offers and requests."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render

from mlets.web.core.community import current_community
from mlets.web.core.db import query_all, query_one
from mlets.web.core.navigation import community_redirect
from mlets.web.core.permissions import acting_member_id

from .models import Listing


@login_required
def listing_list(request: HttpRequest) -> HttpResponse:
    """The board: offers in one column, requests in the other.

    Only active, unexpired listings are shown. The expiry date is enforced on
    read as well as by the daily ``expire_listings`` command, so a listing
    cannot outlive its date just because the command has not run.
    """
    community = current_community()
    kind = request.GET.get("kind", "").strip()
    category = request.GET.get("category", "").strip()

    rows = query_all(
        """
        SELECT l.id, l.kind, l.title, l.body, l.published_on, l.expires_on,
               m.member_number, m.first_name, m.last_name,
               COALESCE(c.name, '') AS category
          FROM listing l
          JOIN member m ON m.id = l.author_id
          LEFT JOIN listing_category c ON c.id = l.category_id
         WHERE l.community_id = %s
           AND l.status = 'active'
           AND (l.expires_on IS NULL OR l.expires_on >= CURRENT_DATE)
           AND (%s = '' OR l.kind = %s)
           AND (%s = '' OR l.category_id::text = %s)
         ORDER BY l.published_on DESC
        """,
        [community["id"], kind, kind, category, category],
    )

    offers = [r for r in rows if r["kind"] == "offer"]
    requests = [r for r in rows if r["kind"] == "request"]

    return render(
        request,
        "listings/listing_list.html",
        {
            "offers": offers,
            "requests": requests,
            "categories": _categories(community["id"]),
            "kind": kind,
            "category": category,
        },
    )


@login_required
def listing_new(request: HttpRequest) -> HttpResponse:
    """Post an offer or a request.

    The form carries an idempotency key. A double-click or a retry with the same
    key posts the listing once; the key is claimed in ``idempotency_record``.
    """
    community = current_community()
    idempotency_key = uuid.uuid4().hex

    if request.method == "POST":
        idempotency_key = request.POST.get("idempotency_key", "").strip()
        if acting_member_id(request.user) is None:
            # A listing is attributed to a member. A login without a member
            # record (an administrator, say) has nobody to attribute it to,
            # and the column is NOT NULL, so refuse rather than fail.
            messages.error(
                request,
                "Your login is not linked to a member record, so you cannot post a listing.",
            )
        else:
            cleaned, error = _clean_listing(request, community["id"])
            if error is not None:
                messages.error(request, error)
            elif not idempotency_key:
                messages.error(request, "The form has expired. Please try again.")
            else:
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO idempotency_record
                            (key, community_id, endpoint, request_hash)
                        VALUES (%s, %s, 'listing.create', %s)
                        ON CONFLICT (community_id, key) DO NOTHING
                        RETURNING key
                        """,
                        [
                            idempotency_key,
                            community["id"],
                            hashlib.sha256(
                                f"{cleaned['kind']}|{cleaned['title']}|{cleaned['body']}".encode()
                            ).hexdigest(),
                        ],
                    )
                    claimed = cursor.fetchone() is not None
                    if claimed:
                        cursor.execute(
                            """
                            INSERT INTO listing (community_id, author_id, category_id,
                                                 kind, title, body, published_on,
                                                 expires_on, status)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active')
                            """,
                            [
                                community["id"],
                                acting_member_id(request.user),
                                cleaned["category"],
                                cleaned["kind"],
                                cleaned["title"],
                                cleaned["body"],
                                date.today(),
                                cleaned["expires_on"],
                            ],
                        )
                if claimed:
                    messages.success(request, "Your listing has been posted.")
                else:
                    messages.info(request, "That listing was already posted.")
                return community_redirect(request, "listing-list")

    return render(
        request,
        "listings/listing_new.html",
        {
            "categories": _categories(community["id"]),
            "selected_category": "",
            "today": date.today().isoformat(),
            "idempotency_key": idempotency_key,
        },
    )


@login_required
def listing_edit(request: HttpRequest, listing_id) -> HttpResponse:
    """Edit one of the member's own active listings."""
    community = current_community()
    if acting_member_id(request.user) is None:
        messages.error(
            request,
            "Your login is not linked to a member record, so you have no listings.",
        )
        return community_redirect(request, "listing-list")

    listing = get_object_or_404(
        Listing,
        id=listing_id,
        community=community["id"],
        author_id=acting_member_id(request.user),
    )
    if listing.status != "active":
        messages.error(request, "Only an active listing can be edited.")
        return community_redirect(request, "listing-mine")

    if request.method == "POST":
        cleaned, error = _clean_listing(request, community["id"])
        if error is not None:
            messages.error(request, error)
        else:
            listing.kind = cleaned["kind"]
            listing.title = cleaned["title"]
            listing.body = cleaned["body"]
            listing.category_id = cleaned["category"]
            listing.expires_on = cleaned["expires_on"]
            listing.save()
            messages.success(request, "Your listing has been updated.")
            return community_redirect(request, "listing-mine")

    return render(
        request,
        "listings/listing_new.html",
        {
            "listing": listing,
            "categories": _categories(community["id"]),
            "selected_category": str(listing.category_id or ""),
            "today": date.today().isoformat(),
        },
    )


@login_required
def listing_archive(request: HttpRequest, listing_id) -> HttpResponse:
    """Archive one of the member's own active listings."""
    if request.method != "POST":
        return community_redirect(request, "listing-mine")

    community = current_community()
    if acting_member_id(request.user) is None:
        messages.error(
            request,
            "Your login is not linked to a member record, so you have no listings.",
        )
        return community_redirect(request, "listing-list")

    listing = get_object_or_404(
        Listing,
        id=listing_id,
        community=community["id"],
        author_id=acting_member_id(request.user),
    )
    if listing.status != "active":
        messages.error(request, "Only an active listing can be archived.")
        return community_redirect(request, "listing-mine")

    listing.status = "archived"
    listing.save()
    messages.success(request, "Your listing has been archived.")
    return community_redirect(request, "listing-mine")


@login_required
def listing_mine(request: HttpRequest) -> HttpResponse:
    """Every listing the member has posted in this community."""
    community = current_community()
    if acting_member_id(request.user) is None:
        messages.error(
            request,
            "Your login is not linked to a member record, so you have no listings.",
        )
        return community_redirect(request, "listing-list")

    listings = Listing.objects.filter(
        community=community["id"],
        author_id=acting_member_id(request.user),
    ).order_by("-published_on")

    return render(request, "listings/listing_mine.html", {"listings": listings})


@login_required
def announcement_list(request: HttpRequest) -> HttpResponse:
    """Community announcements, newest first.

    There is no expiry, targeting or per-member read state: an announcement
    stays until the administration changes it. The newest is the current
    announcement; every earlier one remains below as history.
    """
    community = current_community()
    rows = query_all(
        """
        SELECT a.id, a.title, a.body, a.published_on,
               COALESCE(m.first_name || ' ' || m.last_name, '') AS author
          FROM announcement a
          LEFT JOIN member m ON m.id = a.author_id
         WHERE a.community_id = %s
         ORDER BY a.published_on DESC, a.created_at DESC
        """,
        [community["id"]],
    )
    return render(
        request,
        "listings/announcement_list.html",
        {
            "current": rows[0] if rows else None,
            "previous": rows[1:],
        },
    )


def _categories(community_id) -> list[dict]:
    return query_all(
        "SELECT id, name FROM listing_category WHERE community_id = %s "
        "ORDER BY sort_order",
        [community_id],
    )


def _clean_listing(request: HttpRequest, community_id) -> tuple[dict | None, str | None]:
    """Validate the common create/edit fields.

    Returns ``(cleaned, error)``. ``category`` is a ``uuid.UUID`` or None, so
    the caller can pass it straight to a uuid column.
    """
    kind = request.POST.get("kind", "offer")
    title = request.POST.get("title", "").strip()
    body = request.POST.get("body", "").strip()
    category_text = request.POST.get("category", "").strip()
    expires_text = request.POST.get("expires_on", "").strip()

    if not title:
        return None, "Give the listing a title."
    if kind not in {"offer", "request"}:
        return None, "Choose an offer or a request."

    category = None
    if category_text:
        try:
            category = uuid.UUID(category_text)
        except ValueError:
            return None, "That category is not valid."
        if not query_one(
            "SELECT 1 AS ok FROM listing_category "
            "WHERE id = %s AND community_id = %s",
            [category, community_id],
        ):
            return None, "That category does not belong to this community."

    expires_on = None
    if expires_text:
        try:
            expires_on = date.fromisoformat(expires_text)
        except ValueError:
            return None, "The expiry date is not valid."

    return (
        {
            "kind": kind,
            "title": title,
            "body": body,
            "category": category,
            "expires_on": expires_on,
        },
        None,
    )
