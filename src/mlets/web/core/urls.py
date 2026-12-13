from __future__ import annotations

from django.urls import path

from . import agreements

urlpatterns = [
    path(
        "account-holders-agreement/",
        agreements.agreement,
        name="account-holders-agreement",
    ),
    path(
        "side-letter/<uuid:membership_id>/",
        agreements.side_letter,
        name="currency-side-letter",
    ),
]
