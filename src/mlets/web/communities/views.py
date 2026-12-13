"""Period end views: the monthly run, the charges, and the period lifecycle.

Close Period End is the monthly run. It applies the community's monthly charge
policy, then closes the period, in one transaction: if either step fails, both
are undone and the period stays open. The charge preview shows who would be
charged before anything is posted.

Period pages are for staff only. They show every member's charge, which is a
position in someone else's account.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy

from mlets.domain.errors import LedgerError, ValidationError
from mlets.infra.charge_run import ChargeRunService
from mlets.web.core.community import clear_cache, current_community
from mlets.web.core.db import ledger_repo, query_all
from mlets.web.core.mail import send_period_statements
from mlets.web.core.navigation import community_redirect

from .forms import CommunitySettingsForm
from .models import ChargePolicy, Period

#: How a charge policy kind reads on the page.
CHARGE_KIND_LABELS = {
    "demurrage": "Demurrage (negative interest on positive balances)",
    "flat_per_period": "Flat charge per period",
}


def _staff_only(request: HttpRequest, message: str) -> bool:
    if request.user.can_run_period_end:
        return True
    messages.error(request, message)
    return False


def _scoped_period(period_id, community) -> Period:
    return get_object_or_404(Period, id=period_id, community=community["id"])


@login_required
def period_list(request: HttpRequest) -> HttpResponse:
    if not _staff_only(request, "Only staff may view period end."):
        return community_redirect(request, "home")
    community = current_community()
    rows = query_all(
        """
        SELECT p.id, p.label, p.opens_on, p.closes_on, p.status,
               p.closed_at, p.closed_by,
               (SELECT count(*) FROM charge_run cr WHERE cr.period_id = p.id)
                 AS charge_runs
          FROM period p
         WHERE p.community_id = %s
         ORDER BY p.opens_on DESC
        """,
        [community["id"]],
    )
    return render(
        request,
        "communities/period_list.html",
        {"rows": rows, "scale": community["decimal_scale"]},
    )


@login_required
def period_detail(request: HttpRequest, period_id) -> HttpResponse:
    """One period: its policies, its charge runs, and the action buttons."""
    if not _staff_only(request, "Only staff may view period end."):
        return community_redirect(request, "home")
    community = current_community()
    period = _scoped_period(period_id, community)

    policies = query_all(
        """
        SELECT id, name, kind, rate_bps, applies_to, rounding, is_active
          FROM charge_policy
         WHERE community_id = %s
         ORDER BY name
        """,
        [community["id"]],
    )
    runs = query_all(
        """
        SELECT cr.id, cr.status, cr.total_minor, cr.members_charged,
               cr.dust_numerator, cr.run_at, cp.name AS policy_name
          FROM charge_run cr
          JOIN charge_policy cp ON cp.id = cr.policy_id
         WHERE cr.period_id = %s AND cr.community_id = %s
         ORDER BY cr.run_at DESC
        """,
        [period.id, community["id"]],
    )
    for policy in policies:
        policy["kind_label"] = CHARGE_KIND_LABELS.get(policy["kind"], policy["kind"])

    email_logs = query_all(
        """
        SELECT id, to_address, subject, status, error, sent_at, created_at
          FROM email_log
         WHERE period_id = %s
         ORDER BY created_at DESC
         LIMIT 50
        """,
        [period.id],
    )

    monthly = next(
        (p for p in policies if str(p["id"]) == str(community["monthly_charge_policy_id"])),
        None,
    )
    monthly_flat = next(
        (p for p in policies if str(p["id"]) == str(community["monthly_flat_fee_policy_id"])),
        None,
    )
    return render(
        request,
        "communities/period_detail.html",
        {
            "period": period,
            "policies": policies,
            "runs": runs,
            "monthly_policy": monthly,
            "monthly_flat": monthly_flat,
            "email_logs": email_logs,
            "scale": community["decimal_scale"],
            "unit_name": community["unit_name"],
        },
    )


@login_required
def period_charge_preview(request: HttpRequest, period_id) -> HttpResponse:
    """HTMX fragment: what would be charged, if we ran it now."""
    if not _staff_only(request, "Only staff may view period end."):
        return render(request, "communities/_charge_preview.html", {"plan": None})
    community = current_community()
    period = _scoped_period(period_id, community)
    policy_id = request.GET.get("policy", "")
    if not policy_id:
        return render(request, "communities/_charge_preview.html", {"plan": None})

    try:
        with ledger_repo() as repo:
            result = ChargeRunService(repo).run_charges(
                community_id=str(community["id"]),
                period_id=str(period.id),
                policy_id=policy_id,
                dry_run=True,
            )
    except (LedgerError, ValidationError) as exc:
        return render(
            request,
            "communities/_charge_preview.html",
            {"plan": None, "error": str(exc)},
        )

    return render(
        request,
        "communities/_charge_preview.html",
        {
            "plan": result.plan,
            "policy_id": policy_id,
            "scale": community["decimal_scale"],
            "unit_name": community["unit_name"],
        },
    )


@login_required
def period_run_charges(request: HttpRequest, period_id) -> HttpResponse:
    """Apply one charge policy to the period, on its own."""
    if request.method != "POST":
        return community_redirect(request, "period-detail", period_id=period_id)
    if not _staff_only(request, "Only an accountant or administrator may run period end."):
        return community_redirect(request, "home")

    community = current_community()
    period = _scoped_period(period_id, community)
    policy = get_object_or_404(
        ChargePolicy, id=request.POST.get("policy", ""), community=community["id"]
    )
    flat_id = community["monthly_flat_fee_policy_id"]
    demurrage_id = community["monthly_charge_policy_id"]

    try:
        with ledger_repo() as repo:
            if (
                demurrage_id
                and str(policy.id) == str(demurrage_id)
                and flat_id
                and not _already_charged(repo, period.id, flat_id)
            ):
                raise ValidationError(
                    "Apply the monthly flat fee first. Demurrage is calculated on "
                    "the balance the flat fee leaves."
                )
            if (
                flat_id
                and str(policy.id) == str(flat_id)
                and demurrage_id
                and _already_charged(repo, period.id, demurrage_id)
            ):
                raise ValidationError(
                    "Demurrage has already been applied to this period, so the "
                    "flat fee can no longer come first."
                )
            result = ChargeRunService(repo).run_charges(
                community_id=str(community["id"]),
                period_id=str(period.id),
                policy_id=str(policy.id),
                created_by=str(request.user),
            )
        messages.success(
            request,
            f"Charged {result.members_charged} member(s), "
            f"total {result.total_minor / 100:,.2f}.",
        )
    except (LedgerError, ValidationError) as exc:
        messages.error(request, str(exc))
    return community_redirect(request, "period-detail", period_id=period_id)


def _already_charged(repo, period_id, policy_id) -> bool:
    return repo.conn.execute(
        "SELECT 1 FROM charge_run WHERE period_id = %s AND policy_id = %s "
        "AND status = 'applied'",
        (period_id, policy_id),
    ).fetchone() is not None


@login_required
def period_close(request: HttpRequest, period_id) -> HttpResponse:
    """Close Period End: the monthly run, then the close, in one transaction.

    The community's monthly charge policy is applied first, unless it has
    already been applied to this period. The period is then closed, which
    refuses if the books do not net to zero. If either step fails, both are
    rolled back and the period stays open.
    """
    if request.method != "POST":
        return community_redirect(request, "period-detail", period_id=period_id)
    if not _staff_only(request, "Only an accountant or administrator may close a period."):
        return community_redirect(request, "home")

    community = current_community()
    period = _scoped_period(period_id, community)
    if not period.is_open:
        messages.error(request, "This period is already closed.")
        return community_redirect(request, "period-detail", period_id=period_id)

    flat_id = community["monthly_flat_fee_policy_id"]
    demurrage_id = community["monthly_charge_policy_id"]
    if flat_id is None and demurrage_id is None:
        messages.error(
            request,
            "Choose the monthly charges in Administration Settings before closing "
            "a period.",
        )
        return community_redirect(request, "period-detail", period_id=period_id)

    try:
        with ledger_repo() as repo:
            service = ChargeRunService(repo)
            flat_done = _already_charged(repo, period.id, flat_id) if flat_id else True
            demurrage_done = (
                _already_charged(repo, period.id, demurrage_id) if demurrage_id else True
            )
            if flat_id and demurrage_id and demurrage_done and not flat_done:
                raise ValidationError(
                    "Demurrage for this period was applied before the flat fee. "
                    "The flat fee must come first, so this period cannot be "
                    "closed as it stands."
                )

            applied: list[str] = []
            if flat_id and not flat_done:
                service.run_charges(
                    community_id=str(community["id"]),
                    period_id=str(period.id),
                    policy_id=str(flat_id),
                    created_by=str(request.user),
                )
                applied.append("flat fee")
            if demurrage_id and not demurrage_done:
                service.run_charges(
                    community_id=str(community["id"]),
                    period_id=str(period.id),
                    policy_id=str(demurrage_id),
                    created_by=str(request.user),
                )
                applied.append("demurrage")

            service.close_period(
                community_id=str(community["id"]),
                period_id=str(period.id),
                closed_by=str(request.user),
            )
        if applied:
            messages.success(
                request,
                f"Applied the monthly {' and '.join(applied)} and closed the "
                "period. The system analysis reads zero.",
            )
        else:
            messages.success(
                request,
                "Period closed; the monthly charges had already been applied. "
                "The system analysis reads zero.",
            )
    except (LedgerError, ValidationError) as exc:
        messages.error(request, f"The period was not closed: {exc}")
        return community_redirect(request, "period-detail", period_id=period_id)

    if getattr(settings, "MLETS_SEND_STATEMENTS_ON_CLOSE", True):
        try:
            summary = send_period_statements(
                community, period, actor=str(request.user)
            )
            messages.info(
                request,
                f"Statements: {summary.sent} sent, {summary.failed} failed, "
                f"{summary.skipped} without an address.",
            )
        except Exception as exc:  # the period is already closed
            messages.warning(
                request,
                f"The period is closed, but the statement batch did not run: {exc}. "
                "Use Send statements to retry.",
            )
    return community_redirect(request, "period-detail", period_id=period_id)


@login_required
def period_send_statements(request: HttpRequest, period_id) -> HttpResponse:
    """Send the statement batch for a period, as a retry or a manual run."""
    if request.method != "POST":
        return community_redirect(request, "period-detail", period_id=period_id)
    if not _staff_only(request, "Only staff may send statements."):
        return community_redirect(request, "home")

    community = current_community()
    period = _scoped_period(period_id, community)
    try:
        summary = send_period_statements(community, period, actor=str(request.user))
        messages.success(
            request,
            f"Statements for {period.label}: {summary.sent} sent, "
            f"{summary.failed} failed, {summary.skipped} without an address.",
        )
    except Exception as exc:  # reported to the operator
        messages.error(request, f"The statement batch did not run: {exc}")
    return community_redirect(request, "period-detail", period_id=period_id)


@login_required
def period_open(request: HttpRequest) -> HttpResponse:
    """Open a new period."""
    if request.method != "POST":
        return community_redirect(request, "period-list")
    if not _staff_only(request, "Only an accountant or administrator may open a period."):
        return community_redirect(request, "home")

    community = current_community()
    label = request.POST.get("label", "").strip()
    opens_on = request.POST.get("opens_on", "").strip()
    closes_on = request.POST.get("closes_on", "").strip()

    try:
        with ledger_repo() as repo:
            ChargeRunService(repo).open_period(
                community_id=str(community["id"]),
                label=label,
                opens_on=date.fromisoformat(opens_on),
                closes_on=date.fromisoformat(closes_on),
                created_by=str(request.user),
            )
        messages.success(request, f"Period {label} is open.")
    except (LedgerError, ValidationError) as exc:
        messages.error(request, str(exc))
    return community_redirect(request, "period-list")


def _policy_choices(community_id, kind: str) -> list[tuple[str, str]]:
    rows = query_all(
        "SELECT id, name FROM charge_policy WHERE community_id = %s AND kind = %s "
        "AND is_active ORDER BY name",
        [community_id, kind],
    )
    return [(str(r["id"]), r["name"]) for r in rows]


@login_required
def community_settings(request: HttpRequest) -> HttpResponse:
    """The Administration Settings page.

    Holds the system's own name, address and contact details, the transaction-fee
    policy, and the monthly charge policy that Close Period End applies.
    """
    if not request.user.can_view_settings:
        messages.error(request, "Only an admin login may change the settings.")
        return community_redirect(request, "home")

    community = current_community()
    if community is None:
        messages.error(request, "No community is configured.")
        return community_redirect(request, "home")
    flat_policies = _policy_choices(community["id"], "flat_per_period")
    demurrage_policies = _policy_choices(community["id"], "demurrage")

    if request.method == "POST":
        form = CommunitySettingsForm(
            request.POST,
            flat_policies=flat_policies,
            demurrage_policies=demurrage_policies,
        )
        if form.is_valid():
            data = form.cleaned_data
            fee = form.fee_settings()
            with ledger_repo() as repo:
                repo.update_community_settings(
                    str(community["id"]),
                    name=data["name"],
                    unit_name=data["unit_name"],
                    contact_name=data["contact_name"] or None,
                    contact_email=data["contact_email"] or None,
                    contact_phone=data["contact_phone"] or None,
                    address_line1=data["address_line1"] or None,
                    address_line2=data["address_line2"] or None,
                    town=data["town"] or None,
                    postcode=data["postcode"] or None,
                    region=data["region"] or None,
                    monthly_charge_policy_id=data["monthly_charge_policy"] or None,
                    monthly_flat_fee_policy_id=(
                        data["monthly_flat_fee_policy"] or None
                    ),
                    **fee,
                )
            clear_cache()
            messages.success(request, "Administration settings saved.")
            return community_redirect(request, "community-settings")
    else:
        form = CommunitySettingsForm(
            flat_policies=flat_policies,
            demurrage_policies=demurrage_policies,
            initial={
                "name": community["name"],
                "unit_name": community["unit_name"],
                "contact_name": community["contact_name"] or "",
                "contact_email": community["contact_email"] or "",
                "contact_phone": community["contact_phone"] or "",
                "address_line1": community["address_line1"] or "",
                "address_line2": community["address_line2"] or "",
                "town": community["town"] or "",
                "postcode": community["postcode"] or "",
                "region": community["region"] or "",
                "monthly_flat_fee_policy": str(
                    community["monthly_flat_fee_policy_id"] or ""
                ),
                "monthly_charge_policy": str(community["monthly_charge_policy_id"] or ""),
                "transaction_fee_kind": community["transaction_fee_kind"],
                "transaction_fee_rate": (
                    Decimal(community["transaction_fee_rate_bps"]) / 100
                ),
                "payer_share": community["transaction_fee_payer_share_bps"] // 100,
                "receiver_share": (
                    community["transaction_fee_receiver_share_bps"] // 100
                ),
            },
        )

    return render(
        request,
        "communities/settings.html",
        {"form": form, "community": community},
    )


class PasswordChangeView(auth_views.PasswordChangeView):
    """Change the signed-in user's password, from Administration Settings."""

    template_name = "communities/password_change.html"
    success_url = reverse_lazy("community-settings")

    def form_valid(self, form):
        messages.success(self.request, "Your password has been changed.")
        return super().form_valid(form)


# ---------------------------------------------------------------------
# Community selection and registration
# ---------------------------------------------------------------------


@login_required
def community_chooser(request: HttpRequest) -> HttpResponse:
    """The communities this login may enter.

    A person with two memberships has two logins; each lands in its own
    community. A superuser is global and sees every community.
    """
    if request.user.is_superuser:
        communities = query_all(
            "SELECT id, slug, name, unit_name, status FROM community ORDER BY name"
        )
    else:
        communities = query_all(
            """
            SELECT c.id, c.slug, c.name, c.unit_name, c.status
              FROM community c
              JOIN membership ms ON ms.community_id = c.id
             WHERE ms.id = %s OR (%s::uuid IS NOT NULL AND ms.member_id = %s::uuid)
             ORDER BY c.name
            """,
            [
                request.user.membership,
                request.user.member,
                request.user.member,
            ],
        )
    return render(
        request,
        "communities/chooser.html",
        {
            "communities": communities,
            "can_create": request.user.is_superuser,
        },
    )


@login_required
def community_create(request: HttpRequest) -> HttpResponse:
    """Register a community. Only the global superuser may do this."""
    if not request.user.is_superuser:
        messages.error(request, "Only the superuser may register a community.")
        return redirect("community-chooser")

    if request.method == "POST":
        slug = request.POST.get("slug", "").strip().lower()
        name = request.POST.get("name", "").strip()
        unit_name = request.POST.get("unit_name", "").strip()
        import re

        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            messages.error(
                request,
                "The slug must be lower-case letters, digits and single hyphens.",
            )
        elif not name or not unit_name:
            messages.error(request, "Give the community a name and a currency unit.")
        else:
            try:
                with ledger_repo() as repo:
                    repo.create_community(
                        slug=slug, name=name, unit_name=unit_name
                    )
                clear_cache()
                messages.success(request, f"Community {name} is ready.")
                return redirect(f"/c/{slug}/")
            except Exception as exc:
                messages.error(request, f"The community was not created: {exc}")
    return render(request, "communities/community_new.html")
