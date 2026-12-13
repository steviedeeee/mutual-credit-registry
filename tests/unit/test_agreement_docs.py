"""The Markdown agreements must say what the templates say.

The templates are authoritative — the printable PDFs are generated from them.
The Markdown files under ``docs/agreements/`` are the same wording in a form
that is readable, diffable and easy to copy elsewhere.

That makes the wording live in two places, so this module guards against the
two drifting apart. It needs no database.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs" / "agreements"
TEMPLATES = REPO / "templates" / "agreements"


def normalise(text: str) -> str:
    """Strip markup and collapse whitespace so the two can be compared.

    Tags become spaces, so an inline ``<strong>`` would otherwise leave a
    space before the punctuation that follows it ("pricing only ." rather
    than "pricing only."). Those are tidied up afterwards.
    """
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text.strip()


def read_template(name: str) -> str:
    return normalise((TEMPLATES / name).read_text())


def read_markdown(name: str) -> str:
    return normalise((DOCS / name).read_text())


def numbered_clauses(name: str) -> list[str]:
    """The body of each numbered clause in a Markdown file, normalised.

    Read from the raw file: normalising the whole document first would
    collapse it onto one line and lose the list structure.
    """
    raw = (DOCS / name).read_text()
    clauses = []
    for line in raw.splitlines():
        match = re.match(r"^\s*(\d+)\.\s+(.*)$", line)
        if match:
            clauses.append(normalise(match.group(2)))
    return clauses


def draft_clauses() -> list[str]:
    """The clauses of the draft in §5 of docs/05-member-agreement.md."""
    raw = (DOCS.parent / "05-member-agreement.md").read_text()
    start = raw.index("## 5. The new set of clauses")
    end = raw.index("### 5.1 Where this draft lives")
    section = raw[start:end]

    clauses = []
    for line in section.splitlines():
        match = re.match(r"^>\s*(\d+)\.\s+(.*)$", line)
        if match:
            clauses.append(normalise(match.group(2)))
    return clauses


AGREEMENT_PAIRS = [
    ("account_holders_agreement.html", "account-holders-agreement.md"),
    ("currency_side_letter.html", "currency-side-letter.md"),
]


@pytest.mark.parametrize(("template", "markdown"), AGREEMENT_PAIRS)
def test_every_clause_appears_in_both_the_template_and_the_markdown(template, markdown):
    template_text = read_template(template)
    clauses = numbered_clauses(markdown)

    assert clauses, f"{markdown} has no numbered clauses"

    for number, clause in enumerate(clauses, start=1):
        assert clause in template_text, (
            f"clause {number} of {markdown} is not in {template}.\n"
            f"  markdown: {clause!r}"
        )


@pytest.mark.parametrize(("template", "markdown"), AGREEMENT_PAIRS)
def test_the_template_and_the_markdown_have_the_same_number_of_clauses(template, markdown):
    template_clauses = len(re.findall(r"<li\b", (TEMPLATES / template).read_text()))
    markdown_clauses = len(numbered_clauses(markdown))

    assert template_clauses == markdown_clauses


def test_clause_six_is_the_amended_one_in_both():
    amended = (
        "for the convenience of pricing only. The internal currency is not "
        "convertible into national currency and is not redeemable."
    )
    template, markdown = AGREEMENT_PAIRS[0]
    assert amended in read_template(template)
    assert amended in read_markdown(markdown)


def test_the_side_letter_carries_the_same_currency_position():
    position = "not convertible into national currency and is not redeemable"
    template, markdown = AGREEMENT_PAIRS[1]
    assert position in read_template(template)
    assert position in read_markdown(markdown)


def test_neither_document_contains_the_unamended_clause_six():
    """The original wording must survive only as the opening words."""
    unamended = (
        "One Unit of internal currency is considered to represent the nearest "
        "equivalent of one National Unit of currency."
    )
    template, markdown = AGREEMENT_PAIRS[0]
    # The clause as it stood before the amendment must be gone entirely...
    assert unamended not in read_template(template)
    assert unamended not in read_markdown(markdown)
    # ...but its opening words must remain.
    assert "One Unit of internal currency is considered" in read_template(template)
    assert "One Unit of internal currency is considered" in read_markdown(markdown)


def test_the_draft_in_the_member_agreement_document_matches_the_template():
    """§5 of docs/05-member-agreement.md is a third copy of the wording."""
    template_text = read_template("account_holders_agreement.html")
    clauses = draft_clauses()

    assert len(clauses) == 13, f"expected 13 clauses in the draft, found {len(clauses)}"

    for number, clause in enumerate(clauses, start=1):
        assert clause in template_text, (
            f"clause {number} of the draft is not in the template.\n"
            f"  draft: {clause!r}"
        )


def test_the_draft_says_the_same_as_the_plain_text_agreement():
    draft = draft_clauses()
    markdown = numbered_clauses("account-holders-agreement.md")

    assert draft == markdown
