"""WebAuthn passkey registration, authentication and recovery.

The private key stays in the authenticator; the server stores the public key
and a signature counter. Registration and assertion both verify the challenge,
the origin and the relying-party ID, so a response replayed to another site or
another installation is refused.

Challenges live in the session, tied to the signed-in registration or the
login attempt. Recovery is an administrator-issued one-time link: the holder
sets a password, signs in with it, and registers a new passkey.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    options_to_json,
    parse_authentication_credential_json,
    parse_registration_credential_json,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .models import PasskeyCredential, RecoveryToken

CHALLENGE_KEY = "mlets_passkey_challenge"
USER_KEY = "mlets_passkey_user"


class PasskeyError(Exception):
    """A passkey operation could not be completed."""


def relying_party_id(request) -> str:
    configured = getattr(settings, "MLETS_RP_ID", "")
    if configured:
        return configured
    host = request.get_host()
    return host.split(":")[0]


def expected_origin(request) -> str:
    """The origin the browser was on. Communities share it; they are paths."""
    return f"{request.scheme}://{request.get_host()}"


def origin_is_https(request) -> bool:
    return urlparse(expected_origin(request)).scheme == "https"


def begin_registration(request, user) -> str:
    existing = [
        PublicKeyCredentialDescriptor(id=bytes(credential.credential_id))
        for credential in PasskeyCredential.objects.filter(user=user)
    ]
    options = generate_registration_options(
        rp_id=relying_party_id(request),
        rp_name=getattr(settings, "MLETS_RP_NAME", "mlets"),
        user_id=str(user.pk).encode(),
        user_name=user.get_username(),
        user_display_name=user.get_full_name() or user.get_username(),
        exclude_credentials=existing,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    request.session[CHALLENGE_KEY] = bytes_to_base64url(options.challenge)
    request.session[USER_KEY] = str(user.pk)
    return options_to_json(options)


def finish_registration(request, user, credential: dict, name: str = "") -> PasskeyCredential:
    challenge = _pop_challenge(request)
    parsed = parse_registration_credential_json(credential)
    try:
        verified = verify_registration_response(
            credential=parsed,
            expected_challenge=challenge,
            expected_rp_id=relying_party_id(request),
            expected_origin=expected_origin(request),
            require_user_verification=True,
        )
    except Exception as exc:
        raise PasskeyError(str(exc)) from exc

    if PasskeyCredential.objects.filter(
        credential_id=bytes(verified.credential_id)
    ).exists():
        raise PasskeyError("That passkey is already registered.")

    transports = credential.get("response", {}).get("transports") or []
    return PasskeyCredential.objects.create(
        user=user,
        credential_id=bytes(verified.credential_id),
        public_key=bytes(verified.credential_public_key),
        sign_count=verified.sign_count,
        transports=",".join(str(item) for item in transports)[:255],
        name=(name.strip() or "Passkey")[:100],
        backed_up=bool(verified.credential_backed_up),
    )


def begin_authentication(request, username: str = "") -> str:
    allow_credentials = None
    user_id = ""
    username = (username or "").strip()
    if username:
        user = get_user_model().objects.filter(username=username).first()
        if user is not None:
            credentials = list(PasskeyCredential.objects.filter(user=user))
            if credentials:
                allow_credentials = [
                    PublicKeyCredentialDescriptor(id=bytes(item.credential_id))
                    for item in credentials
                ]
                user_id = str(user.pk)

    options = generate_authentication_options(
        rp_id=relying_party_id(request),
        allow_credentials=allow_credentials,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    request.session[CHALLENGE_KEY] = bytes_to_base64url(options.challenge)
    request.session[USER_KEY] = user_id
    return options_to_json(options)


def finish_authentication(request, credential: dict):
    challenge = _pop_challenge(request)
    parsed = parse_authentication_credential_json(credential)
    record = (
        PasskeyCredential.objects.select_related("user")
        .filter(credential_id=bytes(parsed.raw_id))
        .first()
    )
    if record is None:
        raise PasskeyError("This passkey is not registered here.")

    expected_user = request.session.pop(USER_KEY, "")
    if expected_user and expected_user != str(record.user_id):
        raise PasskeyError("This passkey belongs to another account.")

    try:
        verified = verify_authentication_response(
            credential=parsed,
            expected_challenge=challenge,
            expected_rp_id=relying_party_id(request),
            expected_origin=expected_origin(request),
            credential_public_key=bytes(record.public_key),
            credential_current_sign_count=record.sign_count,
            require_user_verification=True,
        )
    except Exception as exc:
        raise PasskeyError(str(exc)) from exc

    record.sign_count = verified.new_sign_count
    record.last_used_at = timezone.now()
    record.backed_up = bool(verified.credential_backed_up)
    record.save(update_fields=["sign_count", "last_used_at", "backed_up"])
    return record.user


def _pop_challenge(request) -> bytes:
    stored = request.session.pop(CHALLENGE_KEY, None)
    if not stored:
        raise PasskeyError("The passkey challenge has expired. Please start again.")
    try:
        return base64url_to_bytes(stored)
    except Exception as exc:
        raise PasskeyError("The passkey challenge was not valid.") from exc


# ---------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------


def issue_recovery_link(user, actor="") -> str:
    """Issue a one-time token. The caller builds the URL and shows it once."""
    token = secrets.token_urlsafe(32)
    RecoveryToken.objects.create(
        user=user,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=timezone.now() + timedelta(
            hours=getattr(settings, "MLETS_RECOVERY_HOURS", 24)
        ),
        created_by=str(actor),
    )
    return token


def resolve_recovery(token: str) -> RecoveryToken | None:
    digest = hashlib.sha256(token.encode()).hexdigest()
    return (
        RecoveryToken.objects.select_related("user")
        .filter(
            token_hash=digest,
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .first()
    )


def consume_recovery(token: RecoveryToken) -> None:
    token.used_at = timezone.now()
    token.save(update_fields=["used_at"])
