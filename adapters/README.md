# The adapter seam

The web stack was chosen — **Django 5.2 LTS + HTMX** — and the adapter now lives
in `src/mlets/web/`. This document records the seam, because the domain layer
underneath it is still framework-free and still has to stay that way.

## What is already decided, and does not need re-deciding

| Layer | Where it lives | Depends on the web stack? |
|---|---|---|
| Domain rules (money, ledger, charges) | `src/mlets/domain/` | **No.** Pure Python, no I/O, no imports beyond the stdlib. |
| Database schema and constraints | `db/schema.sql` | **No.** Plain Postgres DDL. |
| Persistence (ledger reads/writes) | `src/mlets/infra/` | **No.** Plain `psycopg` SQL. |
| Tests for all of the above | `tests/` | **No.** |
| HTTP layer, templates, auth, admin | `src/mlets/web/` | **Yes.** Django 5.2 LTS. |

Roughly 70% of the work is framework-independent and stays that way. The Django
app is a thin translation layer over the domain rules, not a second
implementation of them.

## What an adapter must provide

The adapter is `src/mlets/web/`. The operations it must keep available are:

```
community      create / get / list
member         create / update / search
membership     create / activate / deactivate / list-for-community
account        get / balances / ledger-statement
payment        post / get / reverse / list-for-account / list-for-community
acknowledgement  acknowledge / dispute / list-unacknowledged
period         open / close / list
listing        create / list / expire
reporting      statement / reconciliation / export
```

## Two rules for the adapter

1. **Do not move business logic into the adapter.** Validation of amounts,
   balance rules, reversal semantics and charge arithmetic belong in
   `mlets.domain`. The adapter translates, it does not decide. If a rule needs
   to know "what a payment is", it goes in the domain package.

2. **The deferred balance constraint is not optional.** Whatever writes to
   `payment` and `payment_line` must do so inside a transaction that COMMITs,
   so Postgres's `payment_must_balance` trigger actually runs. If the framework
   wraps each request in a transaction, use that; if it does not, open one
   explicitly around the posting.

## The stack as built

- **Django 5.2 LTS + HTMX** — chosen because the administrative back-office is
  the centre of gravity. Auth, admin, migrations, CSV and print CSS come free,
  which is most of this product.
- **The Django models are `managed = False`.** Django never creates or alters
  the domain tables; `db/schema.sql` is the single definition of the data,
  shared with the framework-free domain tests. That means `migrate` and
  `apply_domain_schema` are independent and can run in either order.
- **Writes go through the domain layer**, never through the ORM, so the domain
  rules and the database's balance constraint both apply.

The PWA member app still needs only a small JSON API: balance, payment history,
record a payment, acknowledge a payment, listings. That is the next piece of
work, and it is deliberately narrow. It is listed in
[Planned / not built](../docs/08-planned.md).
