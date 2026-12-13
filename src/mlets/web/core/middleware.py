"""Resolve the community and the effective membership for a request.

The URL selects the community: ``/c/<slug>/...`` for pages and
``/api/c/<slug>/...`` for the mobile app. The middleware strips that prefix
before URL resolution, so the rest of the application keeps one flat URL
configuration and every community gets the same routes.

In single-community mode the one configured community is used for a path
without the prefix, and ``/`` redirects to its canonical ``/c/<slug>/``. In
multi-community mode a path without a community is sent to the chooser, apart
from the handful of global pages (sign-in, the chooser, the admin).

The session may remember the last community for convenience, but it is never
the authority: the path and the login's membership are.
"""

from __future__ import annotations

import re

from django.conf import settings
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect

from .community import community_by_slug, reset_current_community, set_current_community
from .roles import ROLE_ADMINISTRATOR, reset_effective, set_effective

_COMMUNITY_PATH = re.compile(r"^/(?:(api)/)?c/([^/]+)(/.*)?$")

#: Paths that do not belong to a community in multi-community mode.
_GLOBAL_PREFIXES = (
    "/login",
    "/logout",
    "/admin",
    "/communities",
    "/recovery",
    "/static",
    "/media",
    "/favicon.ico",
)


class CommunityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        match = _COMMUNITY_PATH.match(path)
        community = None
        in_path = False
        api = False

        if match:
            api, slug, rest = match.groups()
            community = community_by_slug(slug)
            if community is None:
                raise Http404("No such community.")
            in_path = True
            rest = rest or "/"
            # Resolve the flat URL configuration on path_info, but leave
            # request.path as the visitor's real address. login_required then
            # sends them back to /c/<slug>/... after signing in.
            request.path_info = f"/api{rest}" if api else rest
        elif settings.MLETS_DEPLOYMENT_MODE == "single":
            community = community_by_slug(settings.MLETS_COMMUNITY_SLUG)
        elif not path.startswith(_GLOBAL_PREFIXES):
            return redirect("community-chooser")

        request.community = community
        request.community_in_path = in_path
        request.is_api = bool(api)
        request.community_slug = community["slug"] if community else None
        request.community_prefix = f"/c/{community['slug']}" if community else ""

        if (
            settings.MLETS_DEPLOYMENT_MODE == "single"
            and community is not None
            and not in_path
            and path == "/"
        ):
            return redirect(f"{request.community_prefix}/")

        token = set_current_community(community)
        try:
            return self.get_response(request)
        finally:
            reset_current_community(token)


class MembershipMiddleware:
    """Set the effective membership and role for the selected community."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return self.get_response(request)

        membership = self._membership(request, user)
        if membership is not None and request.community is not None:
            same = str(membership.community) == str(request.community["id"])
            if not same and not user.is_superuser:
                return HttpResponseForbidden(
                    "This login belongs to a different community."
                )
            if not same:
                membership = None

        if user.is_superuser:
            role = ROLE_ADMINISTRATOR
        elif membership is not None:
            role = membership.role
        else:
            role = user.role

        request.membership = membership
        request.effective_role = role
        tokens = set_effective(membership, role)
        try:
            return self.get_response(request)
        finally:
            reset_effective(tokens)

    def _membership(self, request, user):
        from mlets.web.accounts.models import Membership

        if user.membership:
            return Membership.objects.filter(id=user.membership).select_related("member").first()
        if request.community is not None and user.member:
            return (
                Membership.objects.filter(
                    community=request.community["id"], member=user.member
                )
                .select_related("member")
                .first()
            )
        return None
