"""Views for passkeys and administrator recovery."""

from __future__ import annotations

import json

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from . import throttle
from .audit import record_event
from .community import community_id
from .models import PasskeyCredential
from .navigation import landing_url
from .passkeys import (
    PasskeyError,
    begin_authentication,
    begin_registration,
    consume_recovery,
    finish_authentication,
    finish_registration,
    resolve_recovery,
)

BACKEND = "django.contrib.auth.backends.ModelBackend"


@login_required
def passkey_list(request: HttpRequest) -> HttpResponse:
    credentials = PasskeyCredential.objects.filter(user=request.user)
    return render(
        request,
        "core/passkeys.html",
        {"credentials": credentials},
    )


@login_required
def passkey_options(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return JsonResponse({"error": "Use POST."}, status=405)
    return HttpResponse(
        begin_registration(request, request.user),
        content_type="application/json",
    )


@login_required
def passkey_register(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return JsonResponse({"error": "Use POST."}, status=405)
    try:
        payload = json.loads(request.body or b"{}")
        credential = payload.get("credential") or {}
        name = str(payload.get("name") or "")
        passkey = finish_registration(request, request.user, credential, name)
    except (PasskeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    record_event(
        community_id=community_id(),
        actor=request.user,
        action="passkey.registered",
        object_type="passkey",
        object_id=passkey.id,
        after={"name": passkey.name},
    )
    return JsonResponse({"ok": True})


@login_required
def passkey_delete(request: HttpRequest, credential_id) -> HttpResponse:
    if request.method != "POST":
        return redirect("passkey-list")
    passkey = get_object_or_404(
        PasskeyCredential, id=credential_id, user=request.user
    )
    record_event(
        community_id=community_id(),
        actor=request.user,
        action="passkey.deleted",
        object_type="passkey",
        object_id=passkey.id,
        before={"name": passkey.name},
    )
    passkey.delete()
    messages.success(request, "The passkey has been removed.")
    return redirect("passkey-list")


def passkey_login_options(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return JsonResponse({"error": "Use POST."}, status=405)
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        payload = {}
    username = str(payload.get("username") or "").strip()
    ip = throttle.client_ip(request)
    if username and throttle.is_locked(ip, username):
        return JsonResponse(
            {"error": "Too many sign-in attempts. Please wait and try again later."},
            status=429,
        )
    return HttpResponse(
        begin_authentication(request, username),
        content_type="application/json",
    )


def passkey_login_verify(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return JsonResponse({"error": "Use POST."}, status=405)
    ip = throttle.client_ip(request)
    try:
        payload = json.loads(request.body or b"{}")
        credential = payload.get("credential") or {}
        user = finish_authentication(request, credential)
    except (PasskeyError, ValueError):
        throttle.record(ip, "passkey", succeeded=False)
        return JsonResponse(
            {"error": "That passkey could not be verified."}, status=400
        )

    throttle.record(ip, user.get_username(), succeeded=True)
    login(request, user, backend=BACKEND)
    return JsonResponse({"redirect": landing_url(request, user)})


def recovery(request: HttpRequest, token: str) -> HttpResponse:
    recovery_token = resolve_recovery(token)
    if recovery_token is None:
        return render(
            request, "core/recovery_invalid.html", status=400
        )

    user = recovery_token.user
    if request.method == "POST":
        form = SetPasswordForm(user, request.POST)
        if form.is_valid():
            form.save()
            consume_recovery(recovery_token)
            record_event(
                community_id=None,
                actor=user,
                action="passkey.recovery_used",
                object_type="user",
                object_id=user.pk,
                after={"method": "one-time link"},
            )
            messages.success(
                request, "Your password has been set. You can sign in now."
            )
            return redirect("login")
    else:
        form = SetPasswordForm(user)
    return render(
        request,
        "core/recovery.html",
        {"form": form, "user": user},
    )
