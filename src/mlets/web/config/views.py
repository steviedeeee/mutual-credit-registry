"""Shared views: home page, login, logout."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from mlets.web.core import throttle
from mlets.web.core.audit import record_event
from mlets.web.core.backup import create_backup
from mlets.web.core.community import community_id, current_community
from mlets.web.core.db import query_one
from mlets.web.core.navigation import landing_url


@login_required
def home(request):
    """The administrator's dashboard."""
    community = current_community()
    context: dict[str, object] = {"community": community}

    if community is not None:
        row = query_one(
            """
            SELECT
              (SELECT count(*) FROM member
                WHERE id IN (SELECT member_id FROM membership
                              WHERE community_id = %s))        AS members,
              (SELECT count(*) FROM payment
                WHERE community_id = %s)                       AS payments,
              (SELECT COALESCE(SUM(pl.amount_minor) FILTER (WHERE pl.amount_minor > 0), 0)
                 FROM payment_line pl
                 JOIN payment p ON p.id = pl.payment_id
                WHERE p.community_id = %s)                     AS turnover,
              (SELECT net_minor FROM community_balance_check
                WHERE community_id = %s)                     AS net
            """,
            [community["id"]] * 4,
        )
        if row:
            context.update(
                member_count=row["members"],
                payment_count=row["payments"],
                turnover_minor=row["turnover"],
                net_minor=row["net"],
            )

        monthly = query_one(
            "SELECT name FROM charge_policy WHERE id = %s",
            [community["monthly_charge_policy_id"]],
        ) if community["monthly_charge_policy_id"] else None
        context["monthly_policy_name"] = monthly["name"] if monthly else None

        flat = query_one(
            "SELECT name FROM charge_policy WHERE id = %s",
            [community["monthly_flat_fee_policy_id"]],
        ) if community["monthly_flat_fee_policy_id"] else None
        context["monthly_flat_fee_name"] = flat["name"] if flat else None

        context["current_period"] = query_one(
            """
            SELECT id, label, opens_on, closes_on
              FROM period
             WHERE community_id = %s AND status = 'open'
             ORDER BY opens_on DESC
             LIMIT 1
            """,
            [community["id"]],
        )

    return render(request, "home.html", context)


THROTTLED_MESSAGE = "Too many sign-in attempts. Please wait and try again later."


def login_view(request):
    next_url = _safe_next(request, request.POST.get("next") or request.GET.get("next"))
    if request.user.is_authenticated and request.method == "GET":
        return redirect(next_url or landing_url(request, request.user))

    error = None
    status = 200
    if request.method == "POST":
        username = request.POST.get("username", "")
        password = request.POST.get("password", "")
        ip = throttle.client_ip(request)

        if throttle.is_locked(ip, username):
            error = THROTTLED_MESSAGE
            status = 429
        else:
            user = authenticate(request, username=username, password=password)
            throttle.record(ip, username, succeeded=user is not None)
            if user is not None:
                login(request, user)
                return redirect(next_url or landing_url(request, user))
            error = "That username and password did not match."
    return render(
        request,
        "login.html",
        {"error": error, "next": next_url},
        status=status,
    )


def _safe_next(request, value) -> str:
    """Only a same-origin path is accepted as a post-login destination."""
    value = (value or "").strip()
    if not value or not value.startswith("/"):
        return ""
    if url_has_allowed_host_and_scheme(
        value,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return value
    return ""


@login_required
@require_POST
def logout_view(request):
    """Sign out, taking a database backup first.

    If the backup fails the sign-out does not complete: the administrator is
    shown the reason and may override. The override is written to the audit
    log, so a sign-out without a backup is attributable.
    """
    if request.POST.get("override") == "yes":
        record_event(
            community_id=community_id(),
            actor=request.user,
            action="backup.override",
            object_type="logout",
            object_id=None,
            after={
                "reason": request.POST.get("reason", ""),
                "backup_path": request.POST.get("backup_path", ""),
            },
        )
        logout(request)
        return redirect("login")

    if settings.MLETS_BACKUP_ON_LOGOUT:
        outcome = create_backup(actor=str(request.user))
        if not outcome.ok:
            return render(
                request,
                "core/logout_backup_failed.html",
                {"error": outcome.error, "backup": outcome.log},
                status=503,
            )

    logout(request)
    return redirect("login")
