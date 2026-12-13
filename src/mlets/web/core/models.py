"""Users and roles.

The roles come from the 2002 manual, which describes the positions a mutual
credit system actually needs:

    Administrator   organises and coordinates
    Accountant      keeps the books, runs period end and system analysis
    Transaction Recorder  records and verifies transactions
    Trustee         upholds the integrity of the system; may rescind a
                    transaction or disallow an inappropriate one
    Member          trades

The legacy program had a flat "UserID / Pass" with only an administrator
flag, which did not match how these systems are actually staffed.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models

from .roles import effective_role


class Role(models.TextChoices):
    MEMBER = "member", "Member"
    RECORDER = "recorder", "Transaction recorder"
    ACCOUNTANT = "accountant", "Accountant"
    TRUSTEE = "trustee", "Trustee"
    ADMINISTRATOR = "administrator", "Administrator"


class User(AbstractUser):
    """A login, optionally linked to a member record."""

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.MEMBER,
        help_text="What this person is allowed to do.",
    )
    # The member this login acts for, if any. Administrators and accountants
    # may have no member record.
    #
    # A plain UUID rather than a ForeignKey: `member` is a domain table that
    # Django does not manage, and a ForeignKey would make `migrate` depend on
    # the domain schema existing first. Keeping them independent means the two
    # setup steps can be run in either order.
    member = models.UUIDField(
        db_column="member_id",
        null=True,
        blank=True,
        verbose_name="member",
    )
    # The membership this login acts for. A login belongs to one community and
    # one role; a person with two memberships has two logins, and switching
    # means signing out and in. A superuser is global.
    membership = models.UUIDField(
        db_column="membership_id",
        null=True,
        blank=True,
        verbose_name="membership",
        help_text="The membership (community + role) this login acts for.",
    )

    class Meta:
        db_table = "core_user"

    def __str__(self) -> str:
        return self.get_full_name() or self.username

    @property
    def is_admin(self) -> bool:
        return self.is_superuser or effective_role(self) in {
            Role.ADMINISTRATOR,
            Role.ACCOUNTANT,
            Role.TRUSTEE,
        }

    @property
    def can_record_transactions(self) -> bool:
        """Who may enter or verify a payment in the back office.

        The original model has the administrator, or the transaction recorder
        acting for them, enter transactions on members' behalf. Member
        self-service belongs to the member app, which is a later layer.
        """
        return self.is_superuser or effective_role(self) in {
            Role.ADMINISTRATOR,
            Role.RECORDER,
        }

    @property
    def can_run_period_end(self) -> bool:
        return self.is_admin or effective_role(self) == Role.ACCOUNTANT

    @property
    def can_rescind(self) -> bool:
        """Only a trustee may rescind a recorded transaction."""
        return self.is_superuser or effective_role(self) == Role.TRUSTEE

    @property
    def can_request_repayment(self) -> bool:
        """Only a trustee may direct that repayment be sought (clause 13)."""
        return self.is_superuser or effective_role(self) == Role.TRUSTEE

    @property
    def can_manage_settings(self) -> bool:
        """Only an administrator may assign roles and administer the community."""
        return self.is_superuser or effective_role(self) == Role.ADMINISTRATOR

    @property
    def can_view_settings(self) -> bool:
        """Every admin login may open System Settings.

        That includes the community's administrator role and any Django staff
        login. Assigning roles remains the administrator's privilege.
        """
        return self.is_superuser or self.is_staff or effective_role(self) == Role.ADMINISTRATOR


class LoginAttempt(models.Model):
    """One failed or successful sign-in, kept for the login throttle.

    Failures are counted in a fixed one-hour window; see ``throttle.py``.
    """

    id = models.BigAutoField(primary_key=True)
    ip = models.CharField(max_length=64)
    username = models.CharField(max_length=150)
    succeeded = models.BooleanField(default=False)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "login_attempt"
        indexes = [
            models.Index(fields=["ip", "at"]),
            models.Index(fields=["username", "at"]),
        ]


class BackupLog(models.Model):
    """One database backup, written before a sign-out completes.

    The record is kept even when the backup fails: the failure reason is what
    the administrator sees on the override screen, and what the audit log
    refers to if they choose to continue without a backup.
    """

    STATUS = [
        ("running", "Running"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]

    id = models.BigAutoField(primary_key=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    path = models.CharField(max_length=512, blank=True)
    size_bytes = models.BigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="running")
    error = models.TextField(blank=True)
    actor = models.CharField(max_length=150, blank=True)
    override = models.BooleanField(default=False)

    class Meta:
        db_table = "backup_log"
        ordering = ["-started_at"]

    def __str__(self) -> str:
        return f"{self.started_at:%Y-%m-%d %H:%M:%S} {self.status}"



class EmailLog(models.Model):
    """One statement email, kept so a failure or bounce can be traced.

    The list is the account holders' own addresses, so a duplicate-send record
    is not needed for correctness; this log is for the operator. A failed send
    is also reported to the system address.
    """

    STATUS = [
        ("sent", "Sent"),
        ("failed", "Failed"),
        ("bounced", "Bounced"),
    ]
    KIND = [
        ("statement", "Statement of account"),
        ("renewal", "Renewal notice"),
        ("system", "System notice"),
    ]

    id = models.BigAutoField(primary_key=True)
    community_id = models.UUIDField(null=True, blank=True)
    period_id = models.UUIDField(null=True, blank=True)
    membership_id = models.UUIDField(null=True, blank=True)
    kind = models.CharField(max_length=16, choices=KIND, default="statement")
    to_address = models.EmailField()
    subject = models.CharField(max_length=255)
    message_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="sent")
    error = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "email_log"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["community_id", "period_id"]),
            models.Index(fields=["membership_id"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:
        return f"{self.to_address} {self.subject} ({self.status})"


class PasskeyCredential(models.Model):
    """A WebAuthn credential registered to a login.

    One person may register several: a phone, a laptop, a hardware key. The
    public key is stored; the private key never leaves the authenticator. The
    signature counter is advanced on each use so a cloned authenticator is
    detected.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="passkeys"
    )
    credential_id = models.BinaryField(unique=True)
    public_key = models.BinaryField()
    sign_count = models.BigIntegerField(default=0)
    transports = models.CharField(max_length=255, blank=True, default="")
    name = models.CharField(max_length=100, default="Passkey")
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    backed_up = models.BooleanField(default=False)

    class Meta:
        db_table = "passkey_credential"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} for {self.user}"


class RecoveryToken(models.Model):
    """A one-time administrator-issued link to recover a lost passkey.

    Only the hash is stored. The link lets the holder set a password, which
    they can use to sign in and register a new passkey; it expires and is
    usable once.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recovery_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_by = models.CharField(max_length=150, blank=True)

    class Meta:
        db_table = "recovery_token"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"recovery for {self.user}"
