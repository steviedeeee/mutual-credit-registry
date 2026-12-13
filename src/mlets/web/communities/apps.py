"""The mlets communities app: Currency systems, periods and charge policies."""

from __future__ import annotations

from django.apps import AppConfig


class CommunitiesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mlets.web.communities"
    label = "communities"
    verbose_name = "Communities"
