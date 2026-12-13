"""Mark statement emails that have bounced.

    python manage.py check_bounces

SMTP itself reports only a hand-off; a bounce comes back later as a message to
the system address. With IMAP configured, this command reads that mailbox,
matches each bounce to the statement it refers to by Message-ID (or, as a
fallback, by the recipient address in the bounce body), and marks the log
entry bounced.

It is safe to run repeatedly: a bounce is matched once and the message is left
in the mailbox.
"""

from __future__ import annotations

import email
import imaplib
import re
from contextlib import suppress

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from mlets.web.core.models import EmailLog

_MESSAGE_ID = re.compile(r"<([^<>]+)>")


class Command(BaseCommand):
    help = "Read the system mailbox and mark bounced statement emails."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--limit", type=int, default=200)

    def handle(self, *args, **options) -> None:
        host = getattr(settings, "MLETS_IMAP_HOST", "")
        if not host:
            raise CommandError(
                "MLETS_IMAP_HOST is not set. Configure IMAP to poll for bounces."
            )

        client = self._connect(host)
        matched = 0
        try:
            client.select(getattr(settings, "MLETS_IMAP_MAILBOX", "INBOX"))
            status, data = client.search(None, "ALL")
            if status != "OK" or not data or not data[0]:
                self.stdout.write("No messages in the system mailbox.")
                return
            numbers = data[0].split()[-options["limit"]:]
            for number in numbers:
                message = self._fetch(client, number)
                if message is None:
                    continue
                log = self._match(message)
                if log is None or log.status == "bounced":
                    continue
                log.status = "bounced"
                log.error = (
                    f"bounce from {message.get('From', 'unknown')}: "
                    f"{message.get('Subject', '')}"
                )
                log.save(update_fields=["status", "error"])
                matched += 1
        finally:
            with suppress(Exception):
                client.logout()

        self.stdout.write(
            self.style.SUCCESS(f"{matched} statement email(s) marked bounced.")
        )

    def _connect(self, host: str):
        port = int(getattr(settings, "MLETS_IMAP_PORT", 993) or 993)
        client = (
            imaplib.IMAP4_SSL(host, port) if port == 993 else imaplib.IMAP4(host, port)
        )
        client.login(
            getattr(settings, "MLETS_IMAP_USER", ""),
            getattr(settings, "MLETS_IMAP_PASSWORD", ""),
        )
        return client

    def _fetch(self, client, number: bytes):
        status, data = client.fetch(number, "(RFC822)")
        if status != "OK" or not data or not isinstance(data[0], tuple):
            return None
        return email.message_from_bytes(data[0][1])

    def _match(self, message) -> EmailLog | None:
        references = " ".join(
            part
            for part in (message.get("In-Reply-To"), message.get("References"))
            if part
        )
        ids = [value.strip() for value in _MESSAGE_ID.findall(references)]
        if ids:
            log = EmailLog.objects.filter(message_id__in=ids).order_by("-created_at").first()
            if log is not None:
                return log

        body = self._body_text(message)
        for candidate in EmailLog.objects.filter(status="sent").order_by("-created_at")[:200]:
            if candidate.to_address and candidate.to_address in body:
                return candidate
        return None

    def _body_text(self, message) -> str:
        chunks: list[str] = []
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() in {"text/plain", "text/html"}:
                    payload = part.get_payload(decode=True) or b""
                    chunks.append(payload.decode(part.get_content_charset() or "utf-8", "replace"))
        else:
            payload = message.get_payload(decode=True) or b""
            chunks.append(payload.decode(message.get_content_charset() or "utf-8", "replace"))
        return "\n".join(chunks)
