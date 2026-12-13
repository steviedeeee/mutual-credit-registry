"""The member PWA shell, manifest and service worker."""

from __future__ import annotations

from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.csrf import ensure_csrf_cookie

from mlets.web.core.community import current_community

THEME_COLOUR = "#2f6f4e"
BACKGROUND_COLOUR = "#f4f6f5"


@login_required
@ensure_csrf_cookie
def app_shell(request: HttpRequest) -> HttpResponse:
    community = current_community()
    membership = getattr(request, "membership", None)
    if membership is None:
        return render(
            request,
            "pwa/no_member.html",
            {"community": community},
            status=403,
        )
    return render(
        request,
        "pwa/app.html",
        {
            "community": community,
            "membership": membership,
            "api_base": f"/api/c/{community['slug']}",
            "app_url": f"/c/{community['slug']}/app/",
            "manifest_url": f"/c/{community['slug']}/app/manifest.webmanifest",
            "sw_url": f"/c/{community['slug']}/app/sw.js",
            "theme_colour": THEME_COLOUR,
            "asset_version": settings.MLETS_ASSET_VERSION,
        },
    )


def manifest(request: HttpRequest) -> HttpResponse:
    community = current_community()
    if community is None:
        return JsonResponse({"error": "No community."}, status=404)
    payload = {
        "name": f"{community['name']} — Member",
        "short_name": community["name"][:12],
        "description": f"Member app for {community['name']}",
        "start_url": f"/c/{community['slug']}/app/",
        "scope": f"/c/{community['slug']}/app/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": BACKGROUND_COLOUR,
        "theme_color": THEME_COLOUR,
        "icons": [
            {
                "src": "/static/icons/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/icons/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/icons/icon-maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    response = JsonResponse(payload, content_type="application/manifest+json")
    response["Cache-Control"] = "no-cache"
    return response


def service_worker(request: HttpRequest) -> HttpResponse:
    community = current_community()
    if community is None:
        return HttpResponse("/* no community */", content_type="application/javascript")
    body = render_to_string(
        "pwa/sw.js",
        {
            "scope": f"/c/{community['slug']}/app/",
            "shell": f"/c/{community['slug']}/app/",
            "service_worker": f"/c/{community['slug']}/app/sw.js",
            "manifest": f"/c/{community['slug']}/app/manifest.webmanifest",
            "asset_version": settings.MLETS_ASSET_VERSION,
        },
    )
    response = HttpResponse(body, content_type="application/javascript")
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = f"/c/{community['slug']}/app/"
    return response


@login_required
def pay_redirect(request: HttpRequest) -> HttpResponse:
    """A QR scan lands here; open the payer's form with the payee filled in."""
    community = current_community()
    number = request.GET.get("to", "").strip()
    target = f"/c/{community['slug']}/app/#/pay"
    if number:
        target += f"?to={quote(number)}"
    return HttpResponse(
        "",
        status=302,
        headers={"Location": target},
    )
