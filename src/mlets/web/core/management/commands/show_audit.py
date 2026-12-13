"""Read the audit log.

    python manage.py show_audit
    python manage.py show_audit --limit 100
    python manage.py show_audit --action payment.posted
    python manage.py show_audit --actor admin

The audit log is the append-only ``audit_event`` table. Every ledger change
and every consequential administrative act is there, with the actor and the
before/after values. This command is the operator's view; the Django admin's
own Log entries cover the remaining admin edits.
"""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand
from django.utils import timezone

from mlets.web.core.community import current_community
from mlets.web.core.db import query_all, query_one


class Command(BaseCommand):
    help = "Show recent audit events, newest first."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")
        parser.add_argument("--limit", type=int, default=30, help="How many events.")
        parser.add_argument("--action", default=None, help="Match the action, e.g. payment.")
        parser.add_argument("--actor", default=None, help="Match the actor.")
        parser.add_argument(
            "--all",
            action="store_true",
            help="Do not limit to the configured community.",
        )

    def handle(self, *args, **options) -> None:
        clauses: list[str] = []
        params: list[object] = []
        if not options["all"]:
            community = self._community(options["community"])
            if community is not None:
                clauses.append("community_id = %s")
                params.append(community["id"])
        if options["action"]:
            clauses.append("action ILIKE %s")
            params.append(f"%{options['action']}%")
        if options["actor"]:
            clauses.append("actor ILIKE %s")
            params.append(f"%{options['actor']}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(options["limit"]), 1000)))
        rows = query_all(
            f"""
            SELECT at, actor, action, object_type, object_id, before, after
              FROM audit_event
              {where}
             ORDER BY at DESC, id DESC
             LIMIT %s
            """,
            params,
        )

        if not rows:
            self.stdout.write("No audit events matched.")
            return

        for row in rows:
            at = timezone.localtime(row["at"]).strftime("%Y-%m-%d %H:%M")
            actor = row["actor"] or "—"
            detail = row["after"] or row["before"] or {}
            if isinstance(detail, str):
                try:
                    detail = json.loads(detail)
                except ValueError:
                    detail = {}
            summary = ", ".join(
                f"{key}={value}" for key, value in detail.items() if value is not None
            )
            if len(summary) > 120:
                summary = summary[:117] + "..."
            self.stdout.write(
                f"{at}  {actor:<16} {row['action']:<28} "
                f"{row['object_type']}:{row['object_id'] or '—'}  {summary}"
            )

    def _community(self, slug):
        if slug:
            return query_one(
                "SELECT id, slug, name FROM community WHERE slug = %s", [slug]
            )
        return current_community()
