"""Writing to the project's audit log from the web layer.

The ledger repository writes its own audit events for payments. This module is
for the administrative actions that do not go through the repository:
membership status changes, charge-policy edits and the like.

Keeping one writer means the shape of an event is the same wherever it is
recorded, so a reader does not have to know which path created it.
"""

from __future__ import annotations

import json
from typing import Any

from django.db import connection


def record_event(
    *,
    community_id: Any,
    actor: Any,
    action: str,
    object_type: str,
    object_id: Any,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    """Append one event to ``audit_event``.

    ``actor`` is the person who did it, not the subject: a recorder acting for
    a member is the actor, and the member is part of the object. Dates, UUIDs
    and other non-JSON values are rendered as strings.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO audit_event
                (community_id, actor, action, object_type, object_id, before, after)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
            """,
            [
                community_id,
                str(actor) if actor is not None else None,
                action,
                object_type,
                str(object_id) if object_id is not None else None,
                json.dumps(before, default=str) if before is not None else None,
                json.dumps(after, default=str) if after is not None else None,
            ],
        )
