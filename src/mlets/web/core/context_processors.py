"""Template context processors."""

from __future__ import annotations

from django.conf import settings

from .community import current_community


def community_context(request):
    """Expose the selected community, its URL prefix and the switcher list."""
    community = current_community()
    available = []
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        available = _available_communities(user, request)
    return {
        "community": community,
        "community_prefix": getattr(request, "community_prefix", ""),
        "available_communities": available,
        "deployment_mode": settings.MLETS_DEPLOYMENT_MODE,
        "membership": getattr(request, "membership", None),
    }


def _available_communities(user, request) -> list[dict]:
    from mlets.web.accounts.models import Membership
    from mlets.web.communities.models import Community

    if user.is_superuser:
        return list(Community.objects.order_by("name").values("id", "slug", "name"))

    if user.membership:
        memberships = Membership.objects.filter(id=user.membership)
    elif user.member:
        memberships = Membership.objects.filter(member=user.member)
    else:
        return []
    ids = list(memberships.values_list("community", flat=True))
    if not ids:
        return []
    rows = Community.objects.filter(id__in=ids).order_by("name").values("id", "slug", "name")
    return list(rows)
