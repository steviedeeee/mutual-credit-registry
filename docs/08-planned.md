# Planned / not built

This is the labelled home for designs that appear in the documents but are
**not part of the running system**. Keeping them here, separate from the
description of what exists, means a reader can tell the two apart.

The task lists are elsewhere:

- [`06-remaining-work.md`](06-remaining-work.md) — decisions still outstanding.
- [`07-implementation-tasks.md`](07-implementation-tasks.md) — work whose
  specification is settled.

---

## Architecture

### A materialized balance table and a reconciliation job

**Not built, and not part of the design.** Balances are a view
(`account_balance`) over `payment_line`, so there is no counter to drift. A
materialized table was considered for read speed and rejected: at this scale
the view is fast enough, and a cache would reintroduce the class of bug the
rebuild exists to remove. If a later deployment needs one, it starts here.

### A background worker

**Not built, and not needed for v1.** The period end is triggered by the
**Close Period End** button in the back office; the statement batch is sent
immediately after the charges commit. The annual tax statement, when built, and
the expiry check are management commands on cron or systemd timers. A worker
earns its place only if email volume or PDF generation becomes slow enough to
block a request.

### Notifications on a payment

**Not built.** A post-commit notification to the receiver, and an activity
feed, were in the original sketch. They arrive with the member app and email.

---

## Documents

### The annual tax statement

**Not built; the format is recorded for when it is needed.**

A PDF and CSV, issued at the end of the calendar year.

```
Local Currency System Name:
Account Holder Name:
```

| Date | Transaction ID | Counterparty | Description | LC Earned (+) | LC Spent (-) | FMV in CAD | GST/HST (5% sample) | Tax Classification |
|---|---|---|---|---|---|---|---|---|
| 2026-02-10 | #LC-1042 | Green Valley Bakery | Graphic design for menu | 300.00 | — | $300.00 | $15.00 collected | Taxable business revenue |
| 2026-04-18 | #LC-1189 | Apex Office Supply | Printer toner & paper | — | 120.00 | $120.00 | $6.00 ITC | Deductible office expense |
| 2026-08-03 | #LC-1405 | Neighbour K. Lee | Babysitting (personal favour) | 60.00 | — | $60.00 | $0.00 | Non-business / personal exchange* |
| 2026-11-12 | #LC-1620 | Cedar Woodworks | Custom shelving for studio | — | 240.00 | $240.00 | $12.00 ITC | Capital asset / depreciable property |
| **Totals** | | | **Net Balance: 0.00 LC** | **360.00** | **360.00** | — | **Net GST: −$3.00** | **Business Revenue: $300.00** |

The data model it will need: a human-readable transaction reference, a tax
classification per payment, a GST/HST treatment and amount, a community
GST/HST rate, and the fair market value. The transaction reference should be a
stored per-community sequence; the tax classifications are `business_revenue`,
`deductible_expense`, `capital_asset`, `personal` and `other`.

The open questions are recorded here rather than in the implementation list,
because none of them need answering until the statement is built.

---

## Deployment

### A standalone offline .deb

**Later milestone.** The app currently deploys as a Docker Compose stack. A
desktop package is planned but deliberately deferred.

The preferred route is to keep the existing Django + PostgreSQL application and
package it as a local service:

- a private PostgreSQL cluster under the user's data directory, on a Unix
  socket, so there is no port conflict and no root service;
- a launcher that starts Gunicorn on `127.0.0.1` and opens the browser;
- a first-run setup for the community and the administrator;
- a versioned schema or migration path for upgrades;
- local backups and a restore command;
- no Caddy, Docker or internet.

The alternative — SQLite — would remove the separate database service, but it
requires re-establishing the deferred balance guarantee (SQLite cannot defer a
constraint trigger) and porting the Postgres-specific schema and queries. That
is a data-layer rewrite, not a packaging change, and is not planned.

Offline also means SMTP email cannot send. The monthly email must be disabled
or queued when there is no connection; statements and PDFs continue to work.

A 2–3 day packaging spike on a clean Zorin/Ubuntu machine with networking off
is the first step when this milestone is taken up.

---

## Accounts and charging

### Balance Account #2 and Membership Fund #3

**Deferred.** Only Administration Account #1 is in use.

### The yearly renewal cycle

**Not built.** The manual describes a yearly cycle distinct from the period
end. The recommendation is a calendar membership year with a pro-rated joining
fee, but the decision is still open in
[`06`](06-remaining-work.md).

---

## Bulletin board

### The email digest

**Not built.** A monthly digest of new offers and requests is not built; the
monthly email task covers the statement batch.

---

## Not part of this program

### National-currency accounting

**Outside the program.** National-currency accounting — bank accounts, joining
and annual fees, receipts, payments and the community's tax position — is
recorded separately. No national-currency balance is held in this ledger. The
internal currency is pegged 1:1 to the national currency for pricing only.

### Legacy data import

**Not used.** No legacy data is imported; the new system starts from an empty
ledger. The extractor and the migration notes are kept as a record of what was
recovered, not as a migration path.
