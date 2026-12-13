"""Community-aware links and redirects.

The URL configuration is flat; the community lives in a prefix that the
middleware strips before resolution. These helpers put the prefix back on an
outbound link, so a redirect from a view stays inside the selected community.
"""

from __future__ import annotations

from django.shortcuts import redirect
from django.urls import reverse


def community_url(request, name: str, **kwargs) -> str:
    prefix = getattr(request, "community_prefix", "")
    return f"{prefix}{reverse(name, kwargs=kwargs)}"


def community_redirect(request, name: str, **kwargs):
    return redirect(community_url(request, name, **kwargs))


def landing_url(request, user) -> str:
    """The overview to show after signing in.

    A login belongs to one membership, so that membership's community is the
    natural landing place. A superuser with no membership lands on the first
    community's overview rather than the chooser, so signing in always shows an
    overview when one exists. The chooser is used only when there is no
    community at all.
    """
    from django.conf import settings

    from mlets.web.communities.models import Community
    from mlets.web.core.db import query_one

    if user.membership:
        row = query_one(
            "SELECT c.slug FROM membership ms JOIN community c ON c.id = ms.community_id "
            "WHERE ms.id = %s",
            [user.membership],
        )
        if row:
            return f"/c/{row['slug']}/"

    community = getattr(request, "community", None)
    slug = community["slug"] if community else settings.MLETS_COMMUNITY_SLUG
    if not slug:
        row = Community.objects.order_by("name").values("slug").first()
        slug = row["slug"] if row else None
    if slug:
        return f"/c/{slug}/"
    return "/communities/"
