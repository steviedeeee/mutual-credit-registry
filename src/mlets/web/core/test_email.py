"""The monthly statement batch, its failures and its bounces."""

from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import override_settings

from mlets.domain.models import ChargeKind
from mlets.web.core.community import clear_cache, current_community
from mlets.web.core.db import ledger_repo
from mlets.web.core.mail import send_period_statements
from mlets.web.core.models import EmailLog
from mlets.web.core.testing import CommunityConfiguredTestCase

MAIL_SETTINGS = {
    "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend",
    "MLETS_SYSTEM_EMAIL": "system@example.org",
}


@override_settings(**MAIL_SETTINGS, MLETS_SEND_STATEMENTS_ON_CLOSE=False)
class StatementEmailBase(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        mail.outbox.clear()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO period (community_id, label, opens_on, closes_on)
                VALUES (%s, 'March 2026', '2026-03-01', '2026-03-31')
                RETURNING id
                """,
                [self.community_id()],
            )
            self.period_id = cursor.fetchone()[0]
        from mlets.web.communities.models import Period

        self.period = Period.objects.get(id=self.period_id)

class StatementEmailTests(StatementEmailBase):
    def test_a_statement_goes_to_each_active_member(self):
        summary = send_period_statements(current_community(), self.period)

        self.assertEqual(summary.sent, 2)
        self.assertEqual(summary.failed, 0)
        recipients = {message.to[0] for message in mail.outbox}
        self.assertEqual(recipients, {"alice@example.org", "bob@example.org"})
        self.assertIn("March 2026", mail.outbox[0].subject)
        self.assertEqual(EmailLog.objects.filter(status="sent").count(), 2)

    def test_the_statement_email_carries_a_pdf(self):
        send_period_statements(current_community(), self.period)

        attachments = mail.outbox[0].attachments
        self.assertTrue(attachments)
        filename, content, mimetype = attachments[0]
        self.assertTrue(filename.endswith(".pdf"))
        self.assertEqual(mimetype, "application/pdf")
        self.assertTrue(content.startswith(b"%PDF"))

    def test_a_member_without_an_email_is_skipped(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE member SET email = NULL WHERE id = %s",
                [self.alice_member.id],
            )

        summary = send_period_statements(current_community(), self.period)

        self.assertEqual(summary.sent, 1)
        self.assertEqual(summary.skipped, 1)

    def test_a_failed_send_is_recorded_and_reported(self):
        with patch("mlets.web.core.mail._deliver", side_effect=RuntimeError("smtp down")):
            summary = send_period_statements(current_community(), self.period)

        self.assertEqual(summary.failed, 2)
        self.assertEqual(EmailLog.objects.filter(status="failed").count(), 2)
        system_mail = [message for message in mail.outbox if message.to == ["system@example.org"]]
        self.assertEqual(len(system_mail), 2)
        self.assertIn("smtp down", system_mail[0].body)

    def test_the_january_email_carries_the_renewal_notice(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE period SET label = 'January 2026', "
                "opens_on = '2026-01-01', closes_on = '2026-01-31' WHERE id = %s",
                [self.period_id],
            )
        self.period.refresh_from_db()

        send_period_statements(current_community(), self.period)

        to_alice = next(message for message in mail.outbox if message.to == ["alice@example.org"])
        self.assertIn("membership year ends", to_alice.body)

    def test_the_send_button_retries_the_batch(self):
        admin = get_user_model().objects.create_superuser(
            "mail-admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(admin)

        response = self.client.post(f"/periods/{self.period_id}/send-statements/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 2)


@override_settings(
    **MAIL_SETTINGS,
    MLETS_SEND_STATEMENTS_ON_CLOSE=True,
)
class CloseSendsStatementsTests(StatementEmailBase):
    def test_closing_the_period_sends_the_batch(self):
        with ledger_repo() as repo:
            policy = repo.create_charge_policy(
                community_id=str(self.community_id()),
                name="Monthly fee",
                kind=ChargeKind.FLAT_PER_PERIOD,
                flat_amount_minor=100,
            )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE community SET monthly_flat_fee_policy_id = %s WHERE id = %s",
                [policy.id, self.community_id()],
            )
        clear_cache()
        admin = get_user_model().objects.create_superuser(
            "close-admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(admin)

        response = self.client.post(f"/periods/{self.period_id}/close/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 2)
        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM period WHERE id = %s", [self.period_id])
            self.assertEqual(cursor.fetchone()[0], "closed")


class FakeIMAP:
    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.raw = (
            b"From: mailer-daemon@example.org\r\n"
            b"To: system@example.org\r\n"
            b"Subject: Undelivered Mail Returned to Sender\r\n"
            b"In-Reply-To: <statement-one@example.org>\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n"
            b"\r\n"
            b"Your message to alice@example.org could not be delivered.\r\n"
        )

    def login(self, user, password):
        return "OK", []

    def select(self, mailbox):
        return "OK", [b"1"]

    def search(self, charset, term):
        return "OK", [b"1"]

    def fetch(self, number, parts):
        return "OK", [(b"1 (RFC822 {1}", self.raw)]

    def logout(self):
        return "BYE", []


@override_settings(
    MLETS_IMAP_HOST="imap.example.org",
    MLETS_IMAP_PORT=993,
    MLETS_IMAP_USER="system@example.org",
    MLETS_IMAP_PASSWORD="secret",
)
class BounceTests(CommunityConfiguredTestCase):
    def test_a_bounce_is_matched_by_message_id(self):
        log = EmailLog.objects.create(
            community_id=self.community_id(),
            to_address="alice@example.org",
            subject="March statement",
            message_id="statement-one@example.org",
            status="sent",
        )

        with patch(
            "mlets.web.core.management.commands.check_bounces.imaplib.IMAP4_SSL",
            FakeIMAP,
        ):
            call_command("check_bounces")

        log.refresh_from_db()
        self.assertEqual(log.status, "bounced")
        self.assertIn("Undelivered", log.error)
