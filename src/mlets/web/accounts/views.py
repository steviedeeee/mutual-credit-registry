"""Member views: the roster and a member's ledger."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from mlets.web.communities.models import Period
from mlets.web.core.audit import record_event
from mlets.web.core.community import current_community
from mlets.web.core.db import query_all, query_one
from mlets.web.core.navigation import community_redirect
from mlets.web.core.pdf import csv_response, render_pdf
from mlets.web.core.permissions import can_view_statement
from mlets.web.core.roles import ROLES
from mlets.web.ledger.statements import (
    build_statement,
    certificate_csv,
    certificate_data,
    statement_csv,
)

from .models import Membership


@login_required
def member_list(request: HttpRequest) -> HttpResponse:
    """The roster, with each member's balance.

    Legacy clause 7 of the member agreement says any member may know the
    trading number, balance and turnover of another member, so balances are
    shown openly by default.
    """
    community = current_community()
    search = request.GET.get("q", "").strip()

    rows = query_all(
        """
        SELECT m.member_number, m.first_name, m.last_name,
               ms.status, ms.charges_apply, ms.id AS membership_id,
               COALESCE(ab.balance_minor, 0)   AS balance_minor,
               COALESCE(ab.turnover_minor, 0)  AS turnover_minor
          FROM membership ms
          JOIN member m ON m.id = ms.member_id
          LEFT JOIN account_balance ab ON ab.membership_id = ms.id
         WHERE ms.community_id = %s
           AND (%s = '' OR m.member_number ILIKE %s
                OR m.first_name ILIKE %s OR m.last_name ILIKE %s)
         ORDER BY m.last_name, m.first_name
        """,
        [community["id"], search, f"%{search}%", f"%{search}%", f"%{search}%"],
    )

    return render(
        request,
        "accounts/member_list.html",
        {"rows": rows, "q": search, "scale": community["decimal_scale"]},
    )


@login_required
def member_detail(request: HttpRequest, membership_id) -> HttpResponse:
    """One member. Everyone sees balance and turnover; only staff and the member
    themself see the statement."""
    community = current_community()
    membership = get_object_or_404(
        Membership, id=membership_id, community=community["id"]
    )
    summary = query_one(
        "SELECT COALESCE(balance_minor, 0) AS balance_minor, "
        "COALESCE(turnover_minor, 0) AS turnover_minor "
        "FROM account_balance WHERE membership_id = %s",
        [membership.id],
    ) or {"balance_minor": 0, "turnover_minor": 0}

    show_statement = can_view_statement(request.user, membership)
    rows = _balance_rows(str(membership.account)) if show_statement else []

    return render(
        request,
        "accounts/member_detail.html",
        {
            "membership": membership,
            "member": membership.member,
            "show_statement": show_statement,
            "rows": rows,
            "balance_minor": summary["balance_minor"],
            "turnover_minor": summary["turnover_minor"],
            "roles": Membership.ROLES,
            "scale": community["decimal_scale"],
            "unit_name": community["unit_name"],
        },
    )


@login_required
def member_statement(request: HttpRequest, membership_id) -> HttpResponse:
    """The Statement of Account, as a screen, a CSV or a PDF."""
    community = current_community()
    membership = get_object_or_404(
        Membership, id=membership_id, community=community["id"]
    )
    if not can_view_statement(request.user, membership):
        raise PermissionDenied

    periods = list(
        Period.objects.filter(community=community["id"]).order_by("-opens_on")
    )
    period = _selected_period(request, periods)
    statement = build_statement(community, membership, period)
    fmt = request.GET.get("format", "")

    if fmt == "csv":
        return csv_response(
            statement_csv(statement),
            f"statement-{membership.member_number}.csv",
        )
    if fmt == "pdf":
        return render_pdf(
            request,
            "ledger/statement_print.html",
            {"statement": statement, "scale": community["decimal_scale"]},
            f"statement-{membership.member_number}.pdf",
            inline=False,
        )
    return render(
        request,
        "ledger/statement.html",
        {
            "statement": statement,
            "periods": periods,
            "selected_period": period,
            "membership": membership,
            "scale": community["decimal_scale"],
        },
    )


def _selected_period(request: HttpRequest, periods: list) -> Period | None:
    """The period the statement covers: an explicit one, or the latest."""
    raw = request.GET.get("period", "")
    if raw == "all":
        return None
    if raw:
        return next((period for period in periods if str(period.id) == raw), None)
    return periods[0] if periods else None


@login_required
def member_certificate(request: HttpRequest, membership_id) -> HttpResponse:
    """An account certificate: the position at a point in time.

    It is the document for a departing member. There is no signature block in
    v1; the printed community header and the date are the identification.
    """
    community = current_community()
    membership = get_object_or_404(
        Membership, id=membership_id, community=community["id"]
    )
    if not can_view_statement(request.user, membership):
        raise PermissionDenied

    data = certificate_data(community, membership)
    fmt = request.GET.get("format", "")
    if fmt == "csv":
        return csv_response(
            certificate_csv(
                community,
                membership,
                data["balance_minor"],
                data["turnover_minor"],
                data["transaction_count"],
                data["as_of"],
            ),
            f"certificate-{membership.member_number}.csv",
        )
    if fmt == "pdf":
        return render_pdf(
            request,
            "ledger/certificate_print.html",
            {**data, "scale": community["decimal_scale"]},
            f"certificate-{membership.member_number}.pdf",
            inline=False,
        )
    return render(
        request,
        "ledger/certificate.html",
        {**data, "scale": community["decimal_scale"]},
    )


@login_required
def member_balance(request: HttpRequest, membership_id) -> HttpResponse:
    """A small HTMX fragment: just the balance, refreshed on demand."""
    community = current_community()
    membership = get_object_or_404(
        Membership, id=membership_id, community=community["id"]
    )
    row = query_one(
        "SELECT COALESCE(balance_minor, 0) AS balance_minor "
        "FROM account_balance WHERE membership_id = %s",
        [membership.id],
    )
    return render(
        request,
        "accounts/_balance.html",
        {
            "balance_minor": row["balance_minor"] if row else 0,
            "scale": community["decimal_scale"],
            "unit_name": community["unit_name"],
        },
    )


def _balance_rows(account: str) -> list[dict]:
    """A member's statement: every posting touching their account, with the
    running balance after each one.

    The other party to each payment is the other line's account. A payment has
    two or three lines, so the counterparty is the first line on another account
    that is not the member's own and is not the community's Administration
    Account.
    """
    rows = query_all(
        """
        SELECT p.id AS payment_id, p.value_date, p.description, p.kind,
               p.status, p.trustee_requested, pl.amount_minor
          FROM payment_line pl
          JOIN payment p ON p.id = pl.payment_id
         WHERE pl.account_id = %s
         ORDER BY p.value_date, p.created_at, p.id
        """,
        [account],
    )
    running = 0
    for row in rows:
        running += row["amount_minor"]
        row["balance_after_minor"] = running
        row["counterparty"] = _counterparty(row["payment_id"], account)
    return rows


def _counterparty(payment_id, own_account: str) -> str:
    row = query_one(
        """
        SELECT a.name
          FROM payment_line pl
          JOIN ledger_account a ON a.id = pl.account_id
          JOIN community c ON c.id = a.community_id
         WHERE pl.payment_id = %s
           AND pl.account_id <> %s
           AND a.id <> c.administration_account_id
         ORDER BY pl.amount_minor DESC
         LIMIT 1
        """,
        [payment_id, own_account],
    )
    return row["name"] if row else "Administration"


@login_required
@require_POST
def member_role(request: HttpRequest, membership_id) -> HttpResponse:
    """Assign a membership role within this community.

    The community's administrator may do this; the superuser may assign any
    role in any community. The global role on the login is not authoritative.
    """
    if not request.user.can_manage_settings:
        raise PermissionDenied
    community = current_community()
    membership = get_object_or_404(
        Membership, id=membership_id, community=community["id"]
    )
    role = request.POST.get("role", "")
    if role not in ROLES:
        messages.error(request, "That is not a role this community uses.")
    else:
        before = membership.role
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE membership SET role = %s, updated_at = now() WHERE id = %s",
                [role, membership.id],
            )
        record_event(
            community_id=community["id"],
            actor=request.user,
            action="membership.role_changed",
            object_type="membership",
            object_id=membership.id,
            before={"role": before},
            after={"role": role},
        )
        messages.success(request, f"{membership.member.full_name} is now a {role}.")
    return community_redirect(request, "member-detail", membership_id=membership.id)
