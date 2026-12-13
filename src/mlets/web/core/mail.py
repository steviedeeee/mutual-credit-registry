"""The monthly statement batch.

Statements go by SMTP to each account holder's own address, with the PDF
attached. A failed send is recorded against the membership and reported to the
system address, so a silent failure cannot leave a member without a statement.

The batch is triggered by Close Period End; the same function serves the
"Send statements" button and the ``send_statements`` command, so a retry after
a mailbox problem is the same code path.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import strip_tags

from mlets.web.accounts.models import Membership
from mlets.web.core.models import EmailLog
from mlets.web.core.pdf import render_pdf_bytes
from mlets.web.ledger.statements import build_statement

RENEWAL_NOTICE = (
    "Your membership year ends on 31 December. Please renew with the "
    "administrator. The national-currency joining fee is handled outside this "
    "program and is not part of this statement."
)


@dataclass(frozen=True)
class EmailSummary:
    sent: int = 0
    failed: int = 0
    skipped: int = 0

    @property
    def total(self) -> int:
        return self.sent + self.failed + self.skipped


def system_address() -> str:
    return getattr(settings, "MLETS_SYSTEM_EMAIL", None) or settings.DEFAULT_FROM_EMAIL


def statement_subject(community: dict, period) -> str:
    label = period.label if period is not None else "to date"
    return f"{community['name']} statement — {label}"


def send_period_statements(
    community: dict,
    period,
    *,
    actor: str = "",
    memberships=None,
) -> EmailSummary:
    """Send one statement per active membership with an email address."""
    queryset = Membership.objects.filter(
        community=community["id"], status="active"
    ).select_related("member")
    if memberships is not None:
        queryset = memberships

    sent = failed = skipped = 0
    for membership in queryset:
        member = membership.member
        address = (member.email or "").strip()
        if not address:
            skipped += 1
            continue
        try:
            _send_one(community, period, membership, address, actor=actor)
            sent += 1
        except Exception as exc:  # recorded against the member
            failed += 1
            _record(
                community,
                period,
                membership,
                address,
                statement_subject(community, period),
                status="failed",
                error=str(exc),
            )
            _notify_failure(community, membership, address, exc)
    return EmailSummary(sent=sent, failed=failed, skipped=skipped)


def _send_one(community, period, membership, address, *, actor: str) -> None:
    statement = build_statement(community, membership, period)
    context = {
        "community": community,
        "statement": statement,
        "scale": community["decimal_scale"],
        "subject": statement_subject(community, period),
        "renewal_notice": RENEWAL_NOTICE if _is_january(period) else "",
    }
    subject = context["subject"]
    html = render_to_string("ledger/statement_email.html", context)
    text = strip_tags(html)
    pdf = render_pdf_bytes(
        None,
        "ledger/statement_print.html",
        {"statement": statement, "scale": community["decimal_scale"]},
    )

    message = EmailMultiAlternatives(
        subject=subject,
        body=text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[address],
        reply_to=[community["contact_email"]] if community.get("contact_email") else None,
    )
    message.attach_alternative(html, "text/html")
    message.attach(
        f"statement-{membership.member_number}.pdf", pdf, "application/pdf"
    )
    _deliver(message)

    _record(
        community,
        period,
        membership,
        address,
        subject,
        status="sent",
        message_id=getattr(message, "message_id", "") or "",
    )


def _deliver(message) -> None:
    """Send one message. Kept separate so a test can make a send fail."""
    message.send(fail_silently=False)


def _record(community, period, membership, address, subject, *, status, error="", message_id=""):
    EmailLog.objects.create(
        community_id=community["id"],
        period_id=period.id if period is not None else None,
        membership_id=membership.id,
        kind="statement",
        to_address=address,
        subject=subject,
        message_id=message_id,
        status=status,
        error=error,
        sent_at=timezone.now() if status == "sent" else None,
    )


def _notify_failure(community, membership, address, exc) -> None:
    """Tell the system address that a member's statement did not go out."""
    subject = f"Statement not sent: {membership.member_number}"
    body = (
        f"The statement for {membership.member.full_name} "
        f"({membership.member_number}) could not be sent to {address}.\n\n"
        f"Reason: {exc}\n\n"
        "The failure is recorded in the email log. Correct the address or the "
        "mail settings and use Send statements to retry."
    )
    with suppress(Exception):
        send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [system_address()],
            fail_silently=True,
        )


def _is_january(period) -> bool:
    return period is not None and period.closes_on.month == 1


def current_month_period(periods) -> object | None:
    """The latest period, useful for the command's default."""
    for period in periods:
        if period.status == "closed":
            return period
    return periods[0] if periods else None


def period_as_of(period) -> date:
    return period.closes_on if period is not None else date.today()
