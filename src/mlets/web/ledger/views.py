"""Payment views.

Posting a payment goes through the domain layer, never through the ORM, so
that the domain rules and the database's balance constraint both apply.
"""

from __future__ import annotations

import uuid
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render

from mlets.domain.errors import (
    DuplicatePaymentError,
    LedgerError,
    ValidationError,
)
from mlets.domain.fees import compute_transaction_fee
from mlets.domain.models import AcknowledgementOutcome, PaymentLine
from mlets.domain.money import Money
from mlets.web.accounts.models import Membership
from mlets.web.core.community import current_community
from mlets.web.core.db import ledger_repo, query_all, query_one
from mlets.web.core.navigation import community_redirect
from mlets.web.core.permissions import acting_member_id, can_view_payment, is_staff_user

from .models import Payment


@login_required
def payment_list(request: HttpRequest) -> HttpResponse:
    """Recent postings, with both parties.

    Staff see every posting in the community. A member sees only the postings
    they are a party to, which is the same rule as their statement.
    """
    community = current_community()
    status = request.GET.get("status", "")
    kind = request.GET.get("kind", "")
    staff = is_staff_user(request.user)
    member = acting_member_id(request.user)
    member_id = str(member) if member else None

    rows = query_all(
        """
        SELECT p.id, p.value_date, p.description, p.kind, p.status,
               p.created_by,
               -- A balanced payment sums to zero, so the amount moved is the
               -- sum of its positive legs, not the sum of all of them.
               COALESCE(SUM(pl.amount_minor) FILTER (WHERE pl.amount_minor > 0), 0)
                 AS total_minor
          FROM payment p
          LEFT JOIN payment_line pl ON pl.payment_id = p.id
         WHERE p.community_id = %s
           AND (%s = '' OR p.status = %s)
           AND (%s = '' OR p.kind = %s)
           AND (%s OR EXISTS (
                 SELECT 1
                   FROM payment_line mine
                   JOIN membership ms ON ms.account_id = mine.account_id
                  WHERE mine.payment_id = p.id
                    AND ms.member_id = %s::uuid
                    AND ms.community_id = %s))
         GROUP BY p.id
         ORDER BY p.value_date DESC, p.created_at DESC
         LIMIT 200
        """,
        [
            community["id"],
            status, status,
            kind, kind,
            staff, member_id, community["id"],
        ],
    )

    if rows:
        lines = query_all(
            """
            SELECT pl.payment_id, a.name, a.kind AS account_kind,
                   pl.amount_minor
              FROM payment_line pl
              JOIN ledger_account a ON a.id = pl.account_id
             WHERE pl.payment_id = ANY(%s)
            """,
            [[row["id"] for row in rows]],
        )
        by_payment: dict[object, list[dict]] = {}
        for line in lines:
            by_payment.setdefault(line["payment_id"], []).append(line)
        for row in rows:
            row["from_name"], row["to_name"] = _parties(by_payment.get(row["id"], []))

    return render(
        request,
        "ledger/payment_list.html",
        {
            "rows": rows,
            "status": status,
            "kind": kind,
            "scale": community["decimal_scale"],
        },
    )


def _parties(lines: list[dict]) -> tuple[str, str]:
    """The payer and the receiver of a posting.

    Prefer the member account on each side, so a transaction fee leg to the
    Administration Account does not become the receiver. A charge has no member
    receiver, so its "to" is the Administration Account.
    """

    def pick(candidates: list[dict]) -> str:
        members = [line for line in candidates if line["account_kind"] == "member"]
        pool = members or candidates
        if not pool:
            return "—"
        return max(pool, key=lambda line: abs(line["amount_minor"]))["name"]

    return (
        pick([line for line in lines if line["amount_minor"] < 0]),
        pick([line for line in lines if line["amount_minor"] > 0]),
    )


@login_required
def payment_new(request: HttpRequest) -> HttpResponse:
    """Record a payment.

    The back office follows the original model: the administrator, or the
    transaction recorder acting for them, enters a transaction on the members'
    behalf. Member self-service belongs to the member app, which is a later
    layer, so a member login is refused here.

    The receiver's balance is fetched over HTMX as the payer is chosen, so
    the recorder can see the position before committing.

    Each form carries an idempotency key, created when the form is shown. A
    double-click or a retry sends the same key, so the payment is recorded once.
    """
    if not request.user.can_record_transactions:
        messages.error(
            request,
            "Only an administrator or transaction recorder may record a payment.",
        )
        return community_redirect(request, "payment-list")

    community = current_community()
    scale = community["decimal_scale"]
    error = None
    idempotency_key = _new_key()

    if request.method == "POST":
        giver_id = request.POST.get("giver", "")
        receiver_id = request.POST.get("receiver", "")
        amount_text = request.POST.get("amount", "").strip()
        description = request.POST.get("description", "").strip()
        value_date_text = request.POST.get("value_date", "").strip()
        idempotency_key = request.POST.get("idempotency_key", "").strip() or _new_key()

        try:
            amount = Money.parse(amount_text, scale=scale)
            if amount.minor <= 0:
                raise ValidationError("The amount must be greater than zero.")
            value_date = (
                date.fromisoformat(value_date_text) if value_date_text else date.today()
            )
            if not giver_id or not receiver_id:
                raise ValidationError("Choose both a payer and a receiver.")
            if giver_id == receiver_id:
                raise ValidationError("A member cannot pay themselves.")

            giver = query_one(
                "SELECT account_id FROM membership WHERE id = %s AND community_id = %s",
                [giver_id, community["id"]],
            )
            receiver = query_one(
                "SELECT account_id FROM membership WHERE id = %s AND community_id = %s",
                [receiver_id, community["id"]],
            )
            if not giver or not receiver:
                raise ValidationError("That membership does not exist.")

            fee = compute_transaction_fee(
                amount,
                kind=community["transaction_fee_kind"],
                rate_bps=community["transaction_fee_rate_bps"],
                payer_share_bps=community["transaction_fee_payer_share_bps"],
                receiver_share_bps=community["transaction_fee_receiver_share_bps"],
            )

            with ledger_repo() as repo:
                administration = repo.administration_account(str(community["id"]))
                lines = [
                    PaymentLine(
                        account_id=str(giver["account_id"]),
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
                repo.post_payment(
                    community_id=str(community["id"]),
                    value_date=value_date,
                    lines=tuple(lines),
                    description=description or "Payment",
                    idempotency_key=idempotency_key,
                    created_by=str(request.user),
                )
            if fee.is_charged:
                messages.success(
                    request,
                    f"Payment recorded. Transaction fee {fee.total}.",
                )
            else:
                messages.success(request, "Payment recorded.")
            return community_redirect(request, "payment-list")

        except DuplicatePaymentError:
            # The same form was submitted twice. The first submission stands.
            messages.info(request, "That payment was already recorded.")
            return community_redirect(request, "payment-list")
        except (ValidationError, LedgerError) as exc:
            error = str(exc)

    return render(
        request,
        "ledger/payment_new.html",
        {
            "error": error,
            "idempotency_key": idempotency_key,
            "memberships": _membership_choices(str(community["id"])),
            "scale": scale,
            "unit_name": community["unit_name"],
            "today": date.today().isoformat(),
        },
    )


@login_required
def payment_detail(request: HttpRequest, payment_id) -> HttpResponse:
    """One posting: its legs and its acknowledgement."""
    community = current_community()
    payment = get_object_or_404(Payment, id=payment_id, community=community["id"])
    if not can_view_payment(request.user, payment.id, community["id"]):
        raise PermissionDenied
    lines = query_all(
        """
        SELECT a.name, a.kind, pl.amount_minor, pl.memo
          FROM payment_line pl
          JOIN ledger_account a ON a.id = pl.account_id
         WHERE pl.payment_id = %s
         ORDER BY pl.amount_minor
        """,
        [payment_id],
    )
    return render(
        request,
        "ledger/payment_detail.html",
        {"payment": payment, "lines": lines, "scale": community["decimal_scale"]},
    )


@login_required
def payment_reverse(request: HttpRequest, payment_id) -> HttpResponse:
    """Rescind a payment.

    Only a trustee may do this, mirroring clause 5 of the member agreement.
    Nothing is deleted: a reversing payment is posted and the original is
    marked reversed.
    """
    if request.method != "POST":
        return community_redirect(request, "payment-detail", payment_id=payment_id)
    if not request.user.can_rescind:
        messages.error(request, "Only a trustee may rescind a transaction.")
        return community_redirect(request, "payment-detail", payment_id=payment_id)

    community = current_community()
    payment = get_object_or_404(Payment, id=payment_id, community=community["id"])
    try:
        with ledger_repo() as repo:
            repo.reverse_payment(str(payment.id), created_by=str(request.user))
        messages.success(request, "The payment has been reversed.")
    except (LedgerError, ValidationError) as exc:
        messages.error(request, str(exc))
    return community_redirect(request, "payment-detail", payment_id=payment_id)


@login_required
def payment_trustee_request(request: HttpRequest, payment_id) -> HttpResponse:
    """Set or clear the clause 13 trustee request on a payment.

    The flag records that repayment is sought at the trustee's direction. Only
    a trustee may set it; the payment carries it, and the change is audited.
    """
    if request.method != "POST":
        return community_redirect(request, "payment-detail", payment_id=payment_id)
    if not request.user.can_request_repayment:
        messages.error(request, "Only a trustee may request repayment.")
        return community_redirect(request, "payment-detail", payment_id=payment_id)

    community = current_community()
    payment = get_object_or_404(Payment, id=payment_id, community=community["id"])
    requested = request.POST.get("requested", "true") != "false"
    note = request.POST.get("note", "").strip()

    try:
        with ledger_repo() as repo:
            repo.set_trustee_request(
                str(payment.id),
                requested=requested,
                actor=str(request.user),
                note=note,
            )
        messages.success(
            request,
            "The trustee request has been recorded."
            if requested
            else "The trustee request has been cleared.",
        )
    except (LedgerError, ValidationError) as exc:
        messages.error(request, str(exc))
    return community_redirect(request, "payment-detail", payment_id=payment_id)


@login_required
def payment_acknowledge(request: HttpRequest, payment_id) -> HttpResponse:
    """Record the payee's response to a payment.

    In the back office the administrator or recorder records the response on
    the payee's behalf, as the original model did. The payee is stored on the
    acknowledgement, and the acting staff user is written to the audit log.
    Member self-acknowledgement belongs to the member app, which is a later
    layer.
    """
    if request.method != "POST":
        return community_redirect(request, "payment-detail", payment_id=payment_id)
    if not request.user.can_record_transactions:
        messages.error(
            request,
            "Only an administrator or transaction recorder may record an acknowledgement.",
        )
        return community_redirect(request, "payment-detail", payment_id=payment_id)

    community = current_community()
    payment = get_object_or_404(Payment, id=payment_id, community=community["id"])
    if payment.status != "recorded":
        messages.error(
            request,
            "Only a recorded payment can be acknowledged.",
        )
        return community_redirect(request, "payment-detail", payment_id=payment_id)

    outcome = request.POST.get("outcome", "acknowledged")
    if outcome not in {"acknowledged", "disputed"}:
        outcome = "acknowledged"
    method = request.POST.get("method", "in_person")
    if method not in {"online", "in_person", "phone", "email", "other"}:
        method = "in_person"

    try:
        payee_id = _payee_member_id(str(payment.id))
        with ledger_repo() as repo:
            repo.acknowledge_payment(
                str(payment.id),
                acknowledged_by=payee_id,
                actor=str(request.user),
                outcome=AcknowledgementOutcome(outcome),
                method=method,
                note=request.POST.get("note", "").strip(),
            )
        messages.success(request, "The payee's response has been recorded.")
    except (LedgerError, ValidationError) as exc:
        messages.error(request, str(exc))
    return community_redirect(request, "payment-detail", payment_id=payment_id)


@login_required
def member_balance_lookup(request: HttpRequest) -> HttpResponse:
    """HTMX fragment: the receiver's current balance."""
    community = current_community()
    membership = get_object_or_404(
        Membership, id=request.GET.get("membership", ""), community=community["id"]
    )
    row = query_one(
        "SELECT COALESCE(balance_minor, 0) AS balance_minor "
        "FROM account_balance WHERE membership_id = %s",
        [membership.id],
    )
    return render(
        request,
        "ledger/_balance_lookup.html",
        {
            "balance_minor": row["balance_minor"] if row else 0,
            "scale": community["decimal_scale"],
            "unit_name": community["unit_name"],
        },
    )


def _new_key() -> str:
    return uuid.uuid4().hex


def _membership_choices(community_id: str) -> list[tuple]:
    rows = query_all(
        """
        SELECT ms.id, ms.member_number, m.first_name, m.last_name
          FROM membership ms
          JOIN member m ON m.id = ms.member_id
         WHERE ms.community_id = %s AND ms.status = 'active'
         ORDER BY ms.member_number
        """,
        [community_id],
    )
    return [
        (
            row["id"],
            f"{row['member_number']} — {row['first_name']} {row['last_name']}".strip(),
        )
        for row in rows
    ]


def _payee_member_id(payment_id: str) -> str:
    """The member who received the payment, for the acknowledgement record.

    The payee is the member whose account has the positive leg. A payment with
    no single member payee — a charge, for example — cannot be acknowledged.
    """
    payees = query_all(
        """
        SELECT m.id
          FROM payment_line pl
          JOIN ledger_account a ON a.id = pl.account_id
          JOIN membership ms ON ms.id = a.membership_id
          JOIN member m ON m.id = ms.member_id
         WHERE pl.payment_id = %s AND pl.amount_minor > 0
        """,
        [payment_id],
    )
    if len(payees) != 1:
        raise ValidationError(
            "This payment does not have a single receiving member, so there is "
            "no payee to acknowledge it."
        )
    return str(payees[0]["id"])
