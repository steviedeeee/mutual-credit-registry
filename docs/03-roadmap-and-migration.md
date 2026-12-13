# Build Roadmap & Migration Plan

---

## 1. Phased roadmap

Roughly 12–16 weeks for one competent developer. Phases 1 and 3 are the
load-bearing ones; do not let them be rushed.

> **Status.** This is the original roadmap, kept as the plan it was. Phases 0–5
> are substantially built, but some details changed during the build. The
> authoritative description of what exists is
> [`02-architecture-and-stack.md`](02-architecture-and-stack.md); work that is
> **not** built is in [`08-planned.md`](08-planned.md).
>
> - **Phase 0** — the Django 5.2 LTS project, Docker Compose, CI, auth and the
>   five roles from the 2002 manual are in place.
> - **Phase 1** — the ledger core is done: `db/schema.sql` with the deferred
>   balance constraint, the domain rules, the psycopg persistence layer, and
>   122 domain tests including Hypothesis property tests.
> - **Phase 2** — communities, members and memberships, with admin screens.
> - **Phase 3** — payments, statements, acknowledgement, dispute and reversal,
>   with idempotency keys. 240 web tests.
> - **Phase 4** — period end: open, dry-run preview, charge run, close, with
>   the dust report on the charge run.
>
> Statement CSV/PDF, the monthly email, the calendar membership year,
> sign-out backups, passkeys, multi-community paths and roles, the member PWA,
> and the operator runbook are now built (tasks 1–9 in
> [`07`](07-implementation-tasks.md)).
>
> Still to do: the background worker and the remaining hardening (Phase 7).
>
> **Phase 6 is not needed.** No legacy data is being imported — the new system
> starts from an empty ledger. The legacy schema and the extractor are kept as
> documentation of what was recovered, not as a migration path.

### Phase 0 — Foundations *(1 week)*
- Repo, `pyproject.toml` (uv), Docker Compose (`web`, `db`, `dbtest`, `caddy`; no worker or Redis)
- Django project skeleton, settings split by env, `manage.py` conventions
- Postgres 18 in compose, migrations wired, CI on GitHub Actions (lint, test)
- Django auth + the five roles; session handling
- A `Community` model, resolved per deployment by `MLETS_COMMUNITY_SLUG`
- **Exit criteria:** every ledger action lands in the audit log, as do membership status changes, period open/close and charge-policy changes.

### Phase 1 — The ledger core *(2–3 weeks)* — *do this first*
- `Account`, `Payment`, `PaymentLine` models
- The deferred constraint trigger that makes unbalanced payments un-committable
- `post_payment()` service: validation, lines, audit
- `account_balance` **view** — no balance cache, and no reconciliation job
- Integer minor units, fixed at 2 decimals, dust reported on the charge run
- **Tests:** unit tests for posting; **property-based (Hypothesis) tests** asserting that
  random posting sequences always yield zero-sum balances; a test that an unbalanced payment raises
- **Exit criteria:** the property suite is green on a fuzzed posting dataset.

### Phase 2 — Communities, members, memberships *(1–2 weeks)*
- `Community` (incl. `unit_name`, `decimal_scale` fixed at 2, balance-visibility policy)
- `Member`, `Membership`, per-community trading numbers, status transitions
  (active → dormant → expired → closed), `charges_apply` flag
- Admin CRUD
- **Planned:** CSV import/export of members
- National-currency fees and opening balances are outside this program
- **Exit criteria:** admin can onboard a community and 100 members, and every member
  has a ledger account with a zero opening balance.

### Phase 3 — Payments *(2 weeks)*
- Payment entry form (giver, receiver, amount, date, description), staff-entered
- Payment history per member and per community, with running balance
- Statement generation (screen, CSV and PDF) — **built**; tax statement format in [`08`](08-planned.md)
- Acknowledgement flow: the recorder records the payee's confirmation or dispute
- Reversal workflow (trustee/admin only), with the original linked
- Idempotency keys + `UNIQUE` constraint; duplicate-submit protection
- Member PWA (**built**): mobile-first, installable, online-only; balance and statement,
  record a payment as payer, listings, announcements, own details, Member
  Lookup. See [`07`](07-implementation-tasks.md).
- **Exit criteria:** a member can sign in, see their balance and statement,
  record a payment, and use the board from a phone.

### Phase 4 — Period end *(1–2 weeks)*
- `Period` model, open/close lifecycle, `close_status` semantics from the legacy `SET` table
- `ChargePolicy`: a monthly flat fee (applied first), demurrage on the balance
  it leaves, or both; there is no charge on a debt
- Transaction fee on member-to-member payments: a percentage, split between
  payer and receiver, capped, and applied at transaction time; a flat fee is
  monthly, never per transaction
- `ChargeRun`: batch application as generated payments; the fractional remainder
  is reported as dust, not posted
- `PeriodBalance` snapshots (opening/closing balance, turnover, transaction count,
  balance-to-turnover ratio — the legacy `ORATIO`/`CRATIO`)
- Period close-off, refused if the books do not net to zero
- Statement batch generation by email is built; **planned:** re-open with an audited reversal
- **"System Analysis" report** — the legacy manual's zero-sum audit, now a one-click
  guarantee check with a member-facing transparency view
- **Exit criteria:** a full period end runs in under a minute for 1,000 members and
  the system still balances to exactly zero.

### Phase 5 — Bulletin board *(1 week)*
- `Listing` (offer / request), `ListingCategory`; member browse and post
- Expiry is enforced on read and by the daily `expire_listings` command
- Members can edit and archive their own listings, with a My listings view
- Admin moderation is built through Django admin
- Announcements are built as a community-wide page, with no expiry, targeting
  or per-member read state
- **Planned:** an e-mail digest and community-facing category management
- **Exit criteria:** a member can post an offer, it appears on the board, an
  expired listing no longer does, the member can edit or archive it, and the
  administration can post announcements.

### Phase 6 — Legacy migration — **not needed**
No legacy data is being imported. The new system starts from an empty ledger.
Section 2 below is kept as a record of how the legacy data was understood, and
of the importer that was designed but not built.

### Phase 7 — Hardening & launch *(1 week)*
- Backups at logout (**built**) and a **restore drill** (built in the runbook)
- Rate limiting and passkeys (**built**); session expiry and security headers remain
- Error tracking (Sentry), structured logging, health/readiness endpoints
- Operator runbook (**built**, [`09`](09-operator-runbook.md)): setup, period end, failed charge runs, restore drill, email and audit log
- Member agreement + privacy policy templates; final legal review (see the peg question)
- **Exit criteria:** a new community can be set up by following the runbook alone.

### Later, if the project grows
- Multi-party settlement / netting between communities
- Cooperative treasury features (the manual's "membership fund", grants, loans)
- Lending circles / microcredit on top of the ledger
- Public API + federation between communities

---

## 2. Legacy data migration — not required

> **Not needed.** No legacy data is being imported. This section records the
> legacy formats and the importer design, in case a future community does
> need to bring an old installation across.

### 2.1 Choose your source — use the official export

The legacy `MLXCHG.EXE` module has an **"Unload Database"** function that writes
comma-delimited `.EXP` files, fully documented in `README.XCH`. This is the
app's own supported export path and is by far the safest source.

**Preferred route:**
```
MLXCHG.EXE → Unload Database → *.EXP
        → manage.py import_legacy --dir ./legacy_exp --dry-run
        → manage.py import_legacy --dir ./legacy_exp --commit
```

### 2.2 Fallback: read the binaries directly

If the DOS program cannot be run (it is a 1994 16-bit executable), use
`tools/legacy_dat_extractor.py`, which reverse-engineers the Clarion/TopSpeed
`.DAT` format. It is validated against the sample install — it correctly recovers
the two members, the network, the two ledger rows and the setup record, with
correct date decoding (1800-01-01 epoch) and scaled-decimal decoding.

```
python tools/legacy_dat_extractor.py <dir-with-.DAT-files> ./out
```

**Caveat:** it decodes the *sample* install correctly, but it has only been
validated against a nearly empty dataset. Before trusting it with real
volunteer data, **validate it against a `.EXP` export of the same installation**
and diff the two. Any discrepancy means the binary path is not yet safe.

### 2.3 Mapping and rules

| Source | Target | Rule |
|---|---|---|
| `NETWORKS.EXP` | `Community` | `NETWORKID` → `slug`; `UNITNAME` → `unit_name`; `decimal_scale` fixed at 2 |
| `ORIGINS.EXP` | `Member` | `ORIGINID` → `member_number`; `STATUS` `A`/`D`/`E` → active/dormant/expired; `CHARGE` `Y`/`N` → `charges_apply`; `JOINDATE` `DD/MM/YY` → date. `DISTRIB` is dropped: it was a bulk-mailing artefact, and labels are replaced by batch email |
| `LEDGERS.EXP` | `Membership` + `PeriodBalance` | `ORIGINID`+`NETWORKID` → membership; `OBALANCE`/`OTURNOVER` → opening balance/turnover for the current period; `CBALANCE`/`CTURNOVER` → closing; `CHARGEFRACT` → reported as dust on the charge run, not posted |
| `JOURNAL.EXP` | `Payment` (+ lines) | `POSTDATE` → `value_date`, `ACKDATE` → `posted_at`; `ORIGINID` → debit leg, `WITHID` → credit leg; `AMOUNT` → two legs of ±amount; `ACKTYPE` `NT`/`TA`/`TC` → kind `trade`/`adjustment`/`charge` |
| `JOUHIST.EXP` | `Payment` | same as above, already posted |
| `ACKSTACK.EXP` / `ACKHIST.EXP` | `Acknowledgement` | join to the matching `Payment` on (date, giver, receiver, amount, network); where no payment matches, create a `disputed` adjustment for trustee review rather than silently dropping it |
| `NOTICES.EXP` | `Listing` | `TYPE` → offer/request; `CREATEDATE`/`EXPIRYDATE` → dates; `CONTENTS` → body (split into title/body if possible) |
| `CATEGORY.EXP` | `ListingCategory` | |
| `SETUP.EXP` | `Community` settings + `Period` | `CLOSE_DATE` → last closed period; `CLOSE_STATUS` → period status; `REG_NAME` → the administrator membership; `HOME_NAME` → the default community |
| `ACCOUNTS.EXP` | *(skip)* | redundant with memberships |

### 2.4 Import procedure

1. **Back up the legacy directory first.** Copy the whole `Mlets V1R3` folder.
2. Run the importer in `--dry-run` mode. It reports, per table: rows read, rows
   accepted, rows rejected with reasons, and the resulting balance totals.
3. **Reconcile.** The importer must produce a per-membership balance table. Compare
   it against the legacy `LEDGERS.EXP` `CBALANCE` column. Target: **exact match to
   the cent for every membership.** Any difference is a bug, not a rounding issue.
4. Import in dependency order: `NETWORKS` → `ORIGINS` → `LEDGERS` → `JOURNAL`/`JOUHIST`
   → `ACK*` → `NOTICES` → `CATEGORY` → `SETUP`.
5. Compare the imported balances directly against the source. There is no
   separate reconcile command in the built system; `account_balance` is derived
   from the lines, so any difference is an import bug, not a cache drift.
6. Run a legacy-vs-modern balance report and archive it with the import log.

### 2.5 Do not migrate

- `SET:PRINT_PORT`, `SET:PAGE_LENGTH`, `SET:SETP_LENGTH`, `SET:CONDENSED_ON` —
  printer control codes from 1994. The modern app prints via the browser/PDF.
- The `.K01`/`.K02` B-tree index files — they are index structures, not data.
- `LEDGERS` balance columns as *live* balances. Import them as **opening
  balances of the migration period**, then let the ledger recompute from there.

---

## 3. Testing strategy

| Layer | Tool | What it proves |
|---|---|---|
| Unit | pytest | Posting logic, charge calculation, rounding policy |
| Property | Hypothesis | For any random sequence of postings and reversals: Σ balances == 0, and no negative-balance leakage across communities |
| Golden | pytest + fixture | A representative dataset produces the expected balances |
| Integration | pytest (domain) + Django test runner (web) | Period end end-to-end; the web flows |
| Reconciliation | custom report | The community nets to zero, and the system analysis reads zero |

The property-based suite is the highest-value testing investment in this project.
The ledger has exactly one invariant that must never break, and fuzzing is the
cheapest way to be confident it holds.

---

## 4. Immediate next steps

The legal question, the web stack and the ledger design are settled. What is
left is tracked in two places:

- [`06-remaining-work.md`](06-remaining-work.md) — decisions still outstanding.
- [`07-implementation-tasks.md`](07-implementation-tasks.md) — work whose
  specification is settled.

The planned architecture and features are in
[`08-planned.md`](08-planned.md). The legacy migration is not needed.
