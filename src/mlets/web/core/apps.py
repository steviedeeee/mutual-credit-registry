"""The mlets core app: users, roles and community resolution."""

from __future__ import annotations

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mlets.web.core"
    label = "core"
    verbose_name = "Core"
