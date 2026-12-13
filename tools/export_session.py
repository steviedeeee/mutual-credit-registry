#!/usr/bin/env python3
"""Export an OpenCode session as a Markdown transcript.

Fetch the messages first — the endpoint paginates at 200 and the limit
cannot be raised:

    opencode api get "/api/session/<id>/message?limit=200" > page1.json

then page with the cursor until `cursor.next` is empty, and combine the
`data` arrays into one JSON file. Then:

    python tools/export_session.py messages.json -o transcript.md

What goes in:
  * user messages, in full, with any attachments
  * assistant text, in full
  * tool calls, with their inputs, in collapsed blocks

What stays out (pass --include-reasoning to include it):
  * the assistant's internal reasoning
  * tool *output*, which is mostly command echoes and would triple the size
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

FENCE_LANGUAGES = {
    "shell": "bash",
    "write": "markdown",
    "edit": "diff",
    "read": "text",
}


def stamp(ms: int | None) -> str:
    """Local time — the clock the session actually happened on."""
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S")


def day(ms: int | None) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%d %B %Y")


def assistant_text(content: list[dict]) -> str:
    return "\n".join(p.get("text", "") for p in content if p.get("type") == "text").strip()


def tool_input(part: dict) -> str:
    state = part.get("state") or {}
    raw = state.get("input") or {}
    name = part.get("name", "tool")
    if name == "shell":
        return f"```bash\n{raw.get('command', '')}\n```"
    if name == "write":
        return f"```markdown\n{raw.get('content', '')}\n```"
    if name == "edit":
        return f"```diff\n{raw.get('diff', '')}\n```"
    if name == "read":
        return f"```text\n{raw.get('filePath', '')}\n```"
    return f"```json\n{json.dumps(raw, indent=2)}\n```"


def render(messages: list[dict], *, include_reasoning: bool) -> str:
    out: list[str] = []
    current_day = None

    for msg in messages:
        kind = msg.get("type")
        created = (msg.get("time") or {}).get("created")

        if kind == "location-switched":
            new = (msg.get("location") or {}).get("directory", "?")
            old = (msg.get("previous") or {}).get("location", {}).get("directory", "?")
            out.append(
                f"\n> **The working directory moved**\n"
                f">\n"
                f"> from `{old}`\n"
                f">\n"
                f"> to `{new}`\n"
            )
            continue

        if kind not in {"user", "assistant"}:
            continue

        content = msg.get("content") or []
        if kind == "user":
            body = (msg.get("text") or "").strip()
            attachments = (msg.get("metadata") or {}).get("attachments") or []
            tools: list[dict] = []
            reasoning: list[dict] = []
        else:
            body = assistant_text(content)
            tools = [p for p in content if p.get("type") == "tool"]
            reasoning = [p for p in content if p.get("type") == "reasoning"]
            attachments = []

        if not body and not tools and not attachments and not (include_reasoning and reasoning):
            continue

        this_day = day(created)
        if this_day and this_day != current_day:
            current_day = this_day
            out.append(f"\n---\n\n**{this_day}**\n")

        role = "User" if kind == "user" else "Assistant"
        out.append(f"\n### {role} · {stamp(created)}\n")

        if body:
            out.append(body)

        for attachment in attachments:
            path = attachment.get("path", "")
            # The user's own text often already names the attachment.
            if path and path in body:
                continue
            out.append(
                f"\n*Attached: `{path}` ({attachment.get('mime', 'file')})*\n"
            )

        if include_reasoning and reasoning:
            out.append("\n<details><summary>Reasoning</summary>\n")
            for part in reasoning:
                out.append(part.get("text", ""))
            out.append("\n</details>\n")

        for tool in tools:
            state = tool.get("state") or {}
            status = state.get("status", "?")
            out.append(
                f"\n<details><summary>Tool: <code>{tool.get('name', '?')}</code> "
                f"({status})</summary>\n"
            )
            out.append(tool_input(tool))
            out.append("\n</details>\n")

    return "\n".join(out).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("messages", help="The messages JSON from the API")
    parser.add_argument("-o", "--output", default="-", help="Write to a file")
    parser.add_argument(
        "--include-reasoning",
        action="store_true",
        help="Include the assistant's internal reasoning",
    )
    args = parser.parse_args()

    payload = json.loads(Path(args.messages).read_text())
    messages = payload["data"] if isinstance(payload, dict) else payload
    messages.sort(key=lambda m: (m.get("time") or {}).get("created") or 0)

    created = [(m.get("time") or {}).get("created") for m in messages if m.get("time")]
    header = [
        "# Session transcript",
        "",
        f"- Messages: {len(messages)}",
        f"- From: {day(min(created) if created else None)}",
        f"- To: {day(max(created) if created else None)}",
        "",
        "Exported with `tools/export_session.py`.",
    ]
    body = (
        "\n".join(header)
        + "\n"
        + render(messages, include_reasoning=args.include_reasoning)
    )

    if args.output == "-":
        sys.stdout.write(body)
    else:
        Path(args.output).write_text(body)
        print(f"Wrote {args.output} ({len(body):,} characters)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
