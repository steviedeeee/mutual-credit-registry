# Target Architecture & Tech Stack

The rebuild of MultiLETS as a modern mutual-credit platform.

---

## 0. Decisions taken so far

| Decision | Choice | Consequence |
|---|---|---|
| Operating model | **Single or multiple communities, self-hosted** | Single mode uses one configured community; multiple mode adds a switcher. `community_id` is on every table, so the mode is a filter, not a migration. |
| Web stack | **Django 5.2 LTS + HTMX** | Chosen and built. The domain layer, the schema and the domain tests remain framework-free. See [`adapters/README.md`](../adapters/README.md). |
| Ledger balances | **Derived, not stored** | `account_balance` is a view. No counter to drift, no lost-update race. |
| Money representation | **Integer minor units** | The legacy `CHARGEFRACT` hack becomes a dust accumulator, reported on the charge run. |
| Front-end build | **None** | Plain CSS and vendored htmx. No npm, no `node_modules`. Tailwind can be added later without changing markup. |
| National currency | **Outside the program** | National-currency accounting is recorded separately. The internal currency is pegged 1:1 for pricing only; the program holds only internal-currency balances. |

**Stack as built:** Python 3.13 · Django 5.2 LTS (supported to April 2028) ·
PostgreSQL 18 · HTMX 2 · Docker Compose · Caddy for TLS · uv for packaging.

The recommendation in §3 was followed. The reasons still hold if you revisit
the decision.

---

## 1. Architectural stance

**Build a modular monolith. Not microservices.**

Reasons specific to this domain:

- The workload is **~70% back-office**: member registration, transaction entry,
  period-end charge runs, statements, reports, batch email, CSV/PDF, printing.
  There is no high-throughput public API to justify service boundaries.
- The operator is typically **one volunteer administrator** of one community,
  or a small umbrella organisation running several, with intermittent time.
  Every extra moving part is maintenance debt they cannot carry.
- The correctness risk is **in the ledger, not in the traffic**. 50–500 members
  and 10k–1M lifetime transactions is a workload that fits on a €5/month VPS.
- Strong **transactional integrity** requirements (a posting must be atomic and
  provably balanced) argue for one database, one transaction boundary, one place
  to enforce a deferred constraint.

The architecture should be a single deployable unit, but *internally* split into
modules with explicit boundaries so that extracting a service later (if ever
needed) is a refactor rather than a rewrite.

```
┌───────────────────────────────────────────────────────────────┐
│  Web (Django + HTMX, server-rendered)      PWA member app    │
│  ┌──────────┬──────────┬──────────┬──────────┐               │
│  │ Member   │ Ledger   │ Payments │ Notices  │  Reporting    │
│  │ Communit.│ Accounts │ Payments │ Listings │  Import/Export│
│  └──────────┴──────────┴──────────┴──────────┘               │
│              Django ORM · PostgreSQL 18 · RLS                │
└───────────────────────────────────────────────────────────────┘
```

---

## 2. The domain model (target)

### 2.1 Core entities

| Model | Purpose | Key fields |
|---|---|---|
| `Community` | A currency system (was *System* / *Network*) | `name`, `unit_name`, `decimal_scale` (fixed at 2), `status`, `contact_*`, `address_*`, `transaction_fee_*`, `administration_account_id` |
| `Member` | A person, global across communities (was *Origin*) | `member_number`, `first_name`, `last_name`, `display_name`, `email`, `phone`, `address_*`, `photo`, `joined_on` |
| `Membership` | A Member × Community membership (was the *Ledger* join row) | `member`, `community`, `status` (active/dormant/expired/closed), `role` (member/recorder/accountant/trustee/administrator), `charges_apply`, `opened_on`, `closed_on`, `expires_on` (calendar year), `member_number` (per-community trading number) |
| `Account` | A ledger account (new, explicit) | `community`, `kind` (`member`/`system`), `membership` (nullable), `name`, `is_active` |
| `Payment` | A recorded trade (was a `JOURNAL` row) | `community`, `value_date`, `posted_at`, `description`, `status` (`recorded`/`acknowledged`/`disputed`/`reversed`/`void`), `kind` (`trade`/`charge`/`adjustment`/`opening`/`reversal`), `idempotency_key`, `reverses_id`, `source` |
| `PaymentLine` | One leg of a double-entry posting | `payment`, `account`, `amount_minor` (signed `BIGINT`), `memo` |
| `Acknowledgement` | Payee confirms receipt (was `ACKSTACK`/`ACKHIST`) | `payment`, `acknowledged_by`, `acknowledged_at`, `method`, `note`, `outcome` (`acknowledged`/`disputed`) |
| `Period` | A period-end cycle (was `SET:CLOSE_DATE`/`CLOSE_STATUS`) | `community`, `opens_on`, `closes_on`, `status` (`open`/`closing`/`closed`), `closed_at`, `closed_by` |
| `PeriodBalance` | Per-membership snapshot for a period | `membership`, `period`, `opening_balance_minor`, `opening_turnover_minor`, `closing_balance_minor`, `closing_turnover_minor`, `transaction_count` |
| `ChargePolicy` | The charge the community levies | `community`, `kind` (`demurrage`/`flat_per_period`), `rate_bps`, `flat_amount_minor`, `applies_to`, `rounding`, `active_from`, `active_to` |
| `ChargeRun` | One execution of a policy | `community`, `period`, `policy`, `run_at`, `total_minor`, `dust_numerator`, `status` |
| `Listing` | Bulletin-board offer/request (was `NOTICES`) | `community`, `author`, `kind` (`offer`/`request`), `category`, `title`, `body`, `published_on`, `expires_on`, `status` |
| `ListingCategory` | Was `CATEGORY` | `community`, `name`, `slug` |
| `Announcement` | A community-wide administration notice; no expiry, targeting or read state | `community`, `title`, `body`, `published_on`, `author` |
| `AuditEvent` | Append-only change log | `community`, `actor`, `action`, `object_type`, `object_id`, `before`, `after`, `at` |
| `Role` / permissions | The five roles the manual defines | a `role` on the membership: member, recorder, accountant, trustee, administrator. One person can hold different roles in different communities |

### 2.2 The ledger rules that make this trustworthy

These are the parts that must not be "we'll add it later".

**a) Double entry, enforced by the database.**
Every `Payment` has ≥ 2 `PaymentLine`s whose signed amounts sum to zero. Enforce
with a Postgres `CONSTRAINT TRIGGER … DEFERRABLE INITIALLY DEFERRED` on
`payment_line` that checks the parent payment balances at commit time. A payment
that does not balance **cannot be committed**, no matter what the application does.

```sql
-- sketch
CREATE FUNCTION assert_payment_balanced() RETURNS trigger AS $$
DECLARE t bigint;
BEGIN
  SELECT COALESCE(SUM(amount_minor),0) INTO t
    FROM payment_line WHERE payment_id = NEW.payment_id;
  IF t <> 0 THEN
    RAISE EXCEPTION 'payment % is unbalanced by % minor units', NEW.payment_id, t;
  END IF;
  RETURN NULL;
END $$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payment_must_balance
  AFTER INSERT OR UPDATE OR DELETE ON payment_line
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION assert_payment_balanced();
```

**b) Zero-sum, not just per-payment.** Because every payment balances to zero,
the sum of all balances in a community is automatically zero — the manual's
"System Analysis" becomes a *guarantee*, not an audit. Keep the report anyway;
it is a valuable integrity check and a member-facing transparency artifact.

**c) Money is integer minor units.** `amount_minor BIGINT`, fixed at 2 decimals
because the internal currency is pegged 1:1 to the national currency. Never
floats. Never `NUMERIC` in the hot path.

**d) Rounding is reported, not posted.** Demurrage on a positive balance of `B`
at `r` bps is `floor(B * r / 10000)`. The difference between the exact and the
floored amount is recorded as **dust on the charge run**. It is not posted:
there is one community account, and a fractional posting would have no
counterparty. The system's sum stays exactly zero, and "the administration
never creates currency" holds.

**e) Nothing is ever deleted.** Posted payments are immutable. Corrections are
*reversing payments* that reference the original. Membership closure is a status
change, not a delete. `AuditEvent` records who did what.

**f) Idempotency.** `UNIQUE (community, idempotency_key)`. A client generates a
UUID per payment attempt; a retried submit returns the existing payment instead
of creating a second one. The legacy system had no protection here at all.

**g) Balances are derived, never stored.** `PaymentLine` is the truth, and
`account_balance` is a **view** over it. There is no counter to drift and no
lost-update race to get wrong, so there is nothing to reconcile. A materialized
table was considered and rejected; see [Planned / not built](08-planned.md).

**h) Acknowledgement is a state, not a parallel ledger.** A payment moves
`recorded → acknowledged` (or `→ disputed`). The payee's confirmation is a row
on the payment, so it can never drift from it.

### 2.3 The charges

The community levies **demurrage** — the negative interest charged on a
member's *positive* balance. The member pays; the community receives. It is
commonly set at **1% per month** (100 basis points).

**There is no charge on a debt.** A member who is in credit is charged
demurrage; a member who owes is charged nothing. The charge kind
`percent_of_negative_balance` was removed for that reason.

The other kind is `flat_per_period`: a fixed amount once per period. A flat
fee is a **monthly** charge, not a transaction fee. If both a flat fee and
demurrage are set, the flat fee is applied first and demurrage is calculated on
the balance it leaves.

A **transaction fee** is separate from the monthly charges. It is a
**percentage** of a member-to-member payment, taken when the payment is
recorded, split between payer and receiver, and capped at one minor unit below
the payment so the receiver is never pushed into debt. It posts as a third leg
to Administration Account #1. The policy is set in Administration Settings.

Both monthly kinds are credited to **Administration Account #1**, the
community's own account, which is referenced from the `community` row so that
it cannot be duplicated or renamed out from under the charge run.

A negative balance is therefore resolved by people, not by the system. The
member pays it off, or the trustee asks for it under clause 13. **Nothing
brings a negative balance back to zero automatically, and that is deliberate:**
the community has decided that debts are the trustee's business, not the
software's. A debt can sit on an account indefinitely until somebody acts on
it, which is the intended behaviour.

### 2.4 Single and multiple communities

`Community` is the tenant, and `community_id` is on every table. The same
codebase supports two setup modes:

- **Single** — one community, named by `MLETS_COMMUNITY_SLUG`; no switcher.
- **Multiple** — a switcher after sign-in, with community registration for
  administrators.

Both modes use the same scoped queries. A single-community installation is
simply a multi-community one with one community and the switcher hidden, so an
installation can grow into multiple communities without a schema change.

The selected community is in the **URL path** — `/c/<slug>/` for pages,
`/api/c/<slug>/` for the mobile app. The session may remember the last choice
for convenience, but it is never the authority.

**Built:** `MLETS_DEPLOYMENT_MODE=single|multi` selects the mode. The
middleware strips `/c/<slug>/` before URL resolution, so every view and every
scoped query is shared. Single mode redirects `/` to the one community. Multi
mode sends a bare path to a chooser and lists the login's communities in the
switcher; a superuser sees all and can register a community. A login stores
its `membership_id`; the membership's role is authoritative, and the global
role is only a fallback for a login not yet linked.

The tenant key was there from the start for two reasons:

1. The legacy schema was always multi-system (the 2004 architecture doc has a
   "System Selection" dropdown and "New System Registration"), and the manual
   describes communities creating new communities. Adding the tenant key later
   to a ledger is a genuinely painful migration; adding it now is free.
2. The schema already enforces that a payment's lines belong to the payment's
   community, so per-community zero-sum holds by construction.

For a trusted single-operator installation, **do not build Row Level Security**.
It buys nothing when one person administers the system. If communities are
mutually untrusted, add it later: `SET LOCAL app.community_id = %s` per
transaction, and the schema is already shaped for it.

---

### 2.5 One currency in this ledger

The program records the **internal currency only**. It has no national-currency
accounts, no receivables in real money and no exchange rate.

National-currency accounting — the community's bank accounts, joining and
annual fees, receipts, payments and tax position — is a separate system. It is
not a second ledger inside this one, and it is not a future task here.

The 1:1 peg in clause 6 is a pricing and legal statement: one unit of internal
currency is *named* as one national unit, but the internal currency is not
convertible and not redeemable. No posting in this ledger creates a
national-currency balance.

## 3. Tech stack

### 3.1 Recommendation

**Django 5.2 LTS + PostgreSQL 18 + HTMX, deployed as a Docker Compose stack.**

| Layer | Choice | Version (as of 2026-11) | Why |
|---|---|---|---|
| Language | Python | 3.13+ (3.12 fine for 5.2 LTS) | Batteries included, lowest ceremony for a volunteer-maintained project |
| Web framework | **Django** | 5.2 LTS (5.2.19, supported to Apr 2028) | Best-in-class admin, ORM, auth, migrations, CSV. 6.2 LTS lands Apr 2027 — plan the upgrade |
| Database | **PostgreSQL** | 18.6 current (19 in RC) | Only mainstream DB with true serializable isolation, `DEFERRABLE` constraint triggers, `NUMERIC` exactness, RLS |
| Templates | Django templates | — | Server-rendered HTML, print CSS for free |
| Interactivity | **HTMX 2.x** | — | Partial updates without a SPA or bundler |
| Styling | **Plain CSS** | — | No build step; Tailwind was considered and not used |
| PDF | **WeasyPrint** | — | HTML/CSS → PDF for statements and agreements; one layout engine for screen and print |
| Passkeys | **py_webauthn** | 3.0.1 | WebAuthn registration and assertion; no external identity service |
| Background jobs | **None in v1** | — | Period end, email and reports run from cron/systemd; a worker only if needed |
| Packaging | **uv** | — | Fast, reproducible, simple lockfile |
| ASGI/WSGI | Gunicorn (uvicorn workers) | — | |
| Reverse proxy / TLS | **Caddy** | — | Automatic Let's Encrypt, one config file |
| Containerization | Docker Compose | — | `web`, `db`, `dbtest`, `caddy`; no worker or Redis |
| Background tasks / email | Django SMTP, IMAP bounce poll | — | Monthly statement PDFs; `check_bounces`; no worker |
| Error tracking | Not built | — | Planned |
| Testing | **pytest**, **Hypothesis**, Django test runner | — | Property tests for the ledger; Django's runner for the web |
| Docs | Markdown in `docs/` | — | No site build |
| CI | GitHub Actions | — | lint, typecheck, migrations check, tests |

### 3.2 Why not something else?

| Alternative | Verdict |
|---|---|
| **Next.js + TypeScript + Postgres + Drizzle** | Viable and good, but you must build the entire admin/reporting layer by hand (Django gives it to you), and SSR adds a second moving part. Pick this only if a slick member-facing mobile app is the *primary* deliverable and you accept writing an admin app. |
| **Rails / Laravel** | Entirely reasonable; no advantage over Django here, and the LETS-specific admin views are unbuilt either way. |
| **A general double-entry framework** (django-ledger, etc.) | **No.** These implement GAAP charts of accounts (assets/liabilities/income/expense). A mutual credit system needs a two-sided member↔member model with a zero-sum invariant. Writing ~300 lines of your own ledger model is smaller, clearer, and auditable. |
| **Microservices** | **No.** No traffic profile justifies it; it destroys transactional integrity across the posting path. |
| **MongoDB / SQLite** | **No.** The ledger needs ACID transactions, real constraints and joins. SQLite will not host a concurrent community system. |
| **Event sourcing / CQRS** | Overkill here. An append-only journal *is* effectively event sourced; you get that with an immutable `payment` table and no extra machinery. |
| **GraphQL** | **No.** Server-rendered admin + a small JSON API for the PWA is simpler and sufficient. |

### 3.3 Where a modern API layer earns its place

Expose a small JSON API **only** for the PWA member app: balance, statement,
payment history, record-a-payment as payer, listings, announcements, own
details, Member Lookup and the QR code. There is no acknowledge endpoint. The
admin UI stays server-rendered. **Built** with plain Django JSON views under
`/api/c/<slug>/`; the surface is deliberately small.

---

## 4. Application structure

```
mlets/
├── pyproject.toml            # uv-managed, Django 5.2 LTS
├── docker-compose.yml        # web, db, dbtest, caddy
├── manage.py
├── src/mlets/
│   ├── domain/               # pure rules: money, ledger, charges, periods
│   ├── infra/                # psycopg persistence and the charge-run service
│   └── web/                  # Django: config, core, accounts, ledger,
│                             # communities, listings
├── templates/                # server-rendered UI (HTMX islands)
├── static/                   # plain CSS and vendored htmx
├── tests/                    # unit, integration, property-based
├── db/schema.sql             # the single definition of the domain tables
├── tools/
│   └── legacy_dat_extractor.py   # reads the 1994 Clarion .DAT files directly
└── docs/                     # design, decisions and the planned section
```

### 4.1 The critical path — recording a payment

```
POST /payments
  1. authz: in the core back office, an administrator or transaction recorder
     may act for either member. Member self-service is planned for the app.
  2. validate: giver & receiver memberships active in this community;
     amount > 0; community + idempotency key unique
  3. transaction.atomic():
       a. INSERT payment (status='recorded')
       b. INSERT payment_line × 2  (debit giver, credit receiver)
       c. INSERT audit_event
  4. COMMIT  → deferred constraint trigger proves the payment balances
```

There is no `SELECT ... FOR UPDATE` and no balance row to update: the balance
is a view over the lines, so there is no shared counter for two payments to
lose. The deferred trigger is the correctness check, and it runs at COMMIT.
Notifications are planned; see [Planned / not built](08-planned.md).

---

## 5. Roles and permissions

Taken from the 2002 manual, not invented. A role is held on the **membership**,
not globally: the same person can be an administrator in one community and a
member in another. A staff member who does not trade still has a membership,
with `charges_apply = false`; their account opens and stays at zero.

The software supports five roles, but it does **not** require five logins. A
deployment can run with one administrator login; the trustee role is optional
and gets its own login only if the community wants an independent trustee. A
**superuser** is global and can perform any role in any community. A community's
administrator assigns roles within that community; only the superuser assigns
roles across communities.

A login is tied to **one membership** — one community and one role. A person
with memberships in two communities has two logins; switching community means
signing out and in with the other. The superuser is the exception.

**Built:** the role is on the membership and the middleware resolves it for
the selected community. The in-app member page lets an administrator assign a
role; the superuser can assign any role in any community. Passkeys are the
primary sign-in, with the password as a fallback and an administrator-issued
one-time recovery link.

| Role | May |
|---|---|
| **Member** | See own balance, ledger, statements and listings; manage own profile and listings. The member app is built: the payer records a payment, and the payee does not need to acknowledge. In the core, recording and acknowledging remain staff actions. |
| **Transaction Recorder** | Record/verify payments on behalf of members, and record the payee's response |
| **Accountant** | Run period end, apply charges, close periods (refused if the books do not balance) |
| **Trustee** | All of the accountant's work, plus **rescind** transactions, **disallow** inappropriate ones, and direct that repayment be sought under clause 13 |
| **Administrator** | Manage communities, members, memberships and charge policies; record and verify payments. Rescission remains the trustee's. |

Balance visibility is a **community policy**, defaulting to the transparency model
in clause 7 of the member agreement (any member may see any member's number,
balance and turnover), with a stricter opt-in for communities that want it.

---

## 6. Compliance and legal flags

### 6.1 The 1:1 parity — decided, and why it is safe

Clause 6 of the member agreement says *"One Unit of internal currency is
considered to represent the nearest equivalent of one National Unit of
currency."* Read alone, that sentence looks like a redemption promise, and a
redeemable 1:1 instrument is frequently classified as a stored-value
instrument / e-money / gift card — which would bring licensing, AML/KYC, reserve
safeguarding and audit obligations with it.

**Decision (Stephen, 2026-11-12): the peg is retained.** The community currency
is *not convertible* for national currency and there is no obligation to
exchange it at any rate. A currency that cannot be converted or redeemed for
national currency is not a payment instrument; it is a unit of account within
an association. The parity in clause 6 is a statement of *notional
convenience* — it tells members roughly what a unit is worth for pricing
purposes — not a promise of value.

This is a sound position, and it is the position the software already takes:
there is no exchange rate anywhere in the system, no redemption function, and
no way to convert a balance into national currency.

**One thing to do, so the paperwork and the software agree.** The defence rests
on the difference between *notional parity* and *redeemability*. Make that
explicit in the member agreement next to clause 6, in plain words:

> The internal currency is not convertible into national currency, is not
> redeemable, and the community has no obligation to exchange it at any rate.
> Clause 6 describes notional parity for the convenience of pricing only.

That one sentence removes the ambiguity that clause 6 on its own leaves, and it
costs nothing. Without it, a member, an auditor or a regulator could read
clause 6 the other way.

### 6.2 The rest of the flags

1. **Tax.** Members are responsible for their own tax, per clause 8.
   Non-convertibility does not create an exemption: income in a community
   currency is still income. The annual tax statement is planned; its format is
   recorded in [`08`](08-planned.md).
2. **Collective default.** Clause 12 makes defaults the collective debt of the
   membership. That is a legal arrangement of the community, not a software
   feature — the software should only *record* and *report* it.
3. **Personal data.** Addresses, phone numbers and photos are personal data.
   Build in access control, retention limits, member self-service export and
   deletion, and a breach process from day one.
4. **Records retention.** Community-currency ledgers are tax records for
   members. Never hard-delete; the append-only design already gives you this.
5. **National currency is outside the books.** Membership fees and any other
   national-currency charge are recorded in the community's separate
   accounting system, not in this ledger. No posting here creates a
   national-currency balance. The 1:1 peg is a pricing statement, not a
   conversion.

---

## 7. Non-functional targets

| Property | Target |
|---|---|
| Correctness | Ledger balances provably zero; `community_balance_check` reads zero; property-based tests over random posting sequences |
| Availability | Single VPS, 99% is fine. Post is the only critical write path. |
| Performance | 10k members / 1M payments: balance lookups < 50 ms from the derived view. Statement generation is built (screen, CSV and PDF). |
| Concurrency | A community of 500 may have 10 people paying at once during a market. There is no stored balance to lose; each posting is a set of lines, and the deferred trigger checks at commit. |
| Offline | **No outbox.** The PWA caches its shell so it opens offline, but account data is live and a payment needs a connection. There is no IndexedDB queue. |
| Backup | **Built:** a `pg_dump` custom-format dump before each sign-out; the last 30 are kept; a failure must be overridden and is audited. **Planned:** nightly copy off-site and a scheduled restore drill. |
| Auditability | Ledger changes and the consequential administrative acts — membership status, period open/close, charge policy — are attributable to an actor with timestamps. Other admin edits are in Django's log. |
| Accessibility | WCAG 2.1 AA; this is a public-good tool used by people of all ages and abilities |
| i18n | Start with English, but keep the string layer externalised from day one |
