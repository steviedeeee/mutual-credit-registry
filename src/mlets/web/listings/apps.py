"""The mlets listings app: The bulletin board."""

from __future__ import annotations

from django.apps import AppConfig


class ListingsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mlets.web.listings"
    label = "listings"
    verbose_name = "Listings"
