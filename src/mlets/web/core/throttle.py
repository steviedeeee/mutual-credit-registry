"""Login throttling.

Decided in docs/06: five failed sign-ins per hour from one IP address, and ten
failed sign-ins per hour for one username. The window is a fixed clock hour, so
it resets at the top of each hour. A successful sign-in resets that username's
count for the rest of the window.

A locked attempt is not recorded, so a locked account cannot extend its own
lock. The response is the same whether or not the username exists.
"""

from __future__ import annotations

from datetime import datetime

from django.conf import settings
from django.utils import timezone

from .models import LoginAttempt

IP_LIMIT = 5
USERNAME_LIMIT = 10


def window_start(now: datetime | None = None) -> datetime:
    """The start of the current fixed one-hour window."""
    now = now or timezone.now()
    return now.replace(minute=0, second=0, microsecond=0)


def client_ip(request) -> str:
    """The address the attempt came from.

    Behind the reverse proxy (Caddy, in docker-compose) every request arrives
    from the proxy, so the forwarded address is used, but only when the
    deployment says it sits behind a proxy. Otherwise a client could forge it.
    """
    if getattr(settings, "MLETS_TRUST_PROXY", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return request.META.get("REMOTE_ADDR", "unknown")[:64]


def is_locked(ip: str, username: str, now: datetime | None = None) -> bool:
    since = window_start(now)
    ip_failures = LoginAttempt.objects.filter(ip=ip, succeeded=False, at__gte=since).count()
    if ip_failures >= IP_LIMIT:
        return True

    last_success = (
        LoginAttempt.objects.filter(username=username, succeeded=True, at__gte=since)
        .order_by("-at")
        .values_list("at", flat=True)
        .first()
    )
    failures = LoginAttempt.objects.filter(
        username=username, succeeded=False, at__gte=since
    )
    if last_success is not None:
        failures = failures.filter(at__gt=last_success)
    return failures.count() >= USERNAME_LIMIT


def record(ip: str, username: str, succeeded: bool) -> None:
    LoginAttempt.objects.create(ip=ip, username=username, succeeded=succeeded)


def unlock(ip: str | None = None, username: str | None = None) -> int:
    """Forget failed attempts for an address or a username. Returns the count."""
    failures = LoginAttempt.objects.filter(succeeded=False)
    if ip is not None:
        failures = failures.filter(ip=ip)
    if username is not None:
        failures = failures.filter(username=username)
    count, _ = failures.delete()
    return count
