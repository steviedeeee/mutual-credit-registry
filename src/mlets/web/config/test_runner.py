"""Test runner that applies the domain schema to the test database.

Django's migrations create Django's own tables (auth, admin, sessions). The
domain tables come from ``db/schema.sql`` plus ``db/migrations/``, so there is
exactly one definition of the data, shared with the framework-free domain tests.
"""

from __future__ import annotations

from django.test.runner import DiscoverRunner


class MletsTestRunner(DiscoverRunner):
    """A DiscoverRunner that applies the domain schema after creating the database."""

    def setup_databases(self, **kwargs):
        result = super().setup_databases(**kwargs)
        self.apply_domain_schema()
        return result

    def apply_domain_schema(self) -> None:
        from django.db import connection

        from mlets.infra.schema import apply_schema

        with connection.cursor() as cursor:
            apply_schema(cursor)
