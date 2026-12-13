# Example output

These PDFs were rendered from a **test community** with invented members, so
that the output can be seen without running anything.

| File | What it shows |
|---|---|
| `account-holders-agreement.pdf` | The Account Holder's Agreement as amended, with clause 6 shaded |
| `side-letter-A1.pdf` | A side-letter for member A1 |
| `side-letter-B1.pdf` | A side-letter for member B1 |
| `side-letter-C1.pdf` | A side-letter for member C1 |

The community is **Testville Mutual Credit**, unit **Testville Credits**. The
members — Alice Anders (A1), Bob Brown (B1) and Carol Chen (C1) — are
invented placeholders created to exercise the printing path. They are not real
people.

## These are not the real documents

For your own community, regenerate them:

```bash
export MLETS_COMMUNITY_SLUG=your-town
python manage.py render_agreements --output docs/agreements
```

The generated PDFs land in `docs/agreements/` and are **not committed** — they
are regenerated whenever a member changes, so they would only add churn to the
history. This `example/` folder is the one that stays.
