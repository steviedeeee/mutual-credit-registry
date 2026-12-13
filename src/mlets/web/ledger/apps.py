"""The mlets ledger app: Accounts, payments and acknowledgements."""

from __future__ import annotations

from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mlets.web.ledger"
    label = "ledger"
    verbose_name = "Ledger"
