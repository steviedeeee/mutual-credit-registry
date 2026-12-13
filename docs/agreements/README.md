# Printable agreements

The PDFs in this directory are **generated, not committed**. They are
regenerated whenever a member changes, so committing them would add churn to
the history — and in a live deployment they would carry member names.

A worked example, rendered from a test community, is in
[`example/`](example/).

## Generating them

```bash
export MLETS_COMMUNITY_SLUG=your-town
python manage.py render_agreements --output docs/agreements
```

That writes:

- `account-holders-agreement.pdf` — the Account Holder's Agreement, as amended
- `side-letter-<member number>.pdf` — one side-letter per member, ready to
  print for signature

Use `--members-only` to skip the agreement itself, and `--output <dir>` to
write elsewhere.

## The wording

The **templates are authoritative**:

- `templates/agreements/account_holders_agreement.html` — the thirteen
  clauses, with clause 6 as amended
- `templates/agreements/currency_side_letter.html` — the side-letter members
  sign alongside it

The web views serve the same templates, so a document printed from here and
one printed from the browser cannot drift apart:

- `/agreements/account-holders-agreement/`
- `/agreements/side-letter/<membership id>/`

Add `?format=pdf` to either for the PDF directly.

### Markdown versions

- [`account-holders-agreement.md`](account-holders-agreement.md)
- [`currency-side-letter.md`](currency-side-letter.md)

The same wording as plain Markdown, for reading in the repository, diffing, or
pasting into an email or a wiki.

Because the wording therefore lives in two places, `tests/unit/test_agreement_docs.py`
checks the two against each other: every numbered clause in the Markdown must
appear in the template, the two must have the same number of clauses, and the
unamended clause 6 must not reappear in either. Run it with:

```bash
uv run pytest tests/unit/test_agreement_docs.py
```

The reasoning behind the amendment is in
[`../05-member-agreement.md`](../05-member-agreement.md).
