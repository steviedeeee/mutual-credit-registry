Built using OpenCode and DeepSeek V4.1 Flash 1017

# Mutual Credit Registry — Multiple Mutual Credit Systems For One Area

Welcome to the Mutual Credit Registry, a modern rebuild of the original 1993-2004 MultiLETS Manager v1.3 as a modern, correctness-first web application.

This system allows any geographical area from neighbourhood to regional area to manage any number of Local or Community Currencies, Time Banks or any closed trading network where members trade with an internal currency backed by nothing but each other's credit through a single installation. Administration of any or all systems can be managed by one individual or group of individuals, and any system in the network can have its own administration. Transactions are recorded by the Payer scanning the Payee's QR code and submitting the transaction through a progressive web app.

This repository rebuilds the domain on a real double-entry ledger that the
database itself guarantees is balanced, and puts a small web application on top.

## Documents

| File | Contents |
|---|---|
| [`docs/01-legacy-analysis.md`](docs/01-legacy-analysis.md) | Recovered legacy schema, the reverse-engineered `.DAT` binary format, and the design problems to fix |
| [`docs/02-architecture-and-stack.md`](docs/02-architecture-and-stack.md) | Domain model, ledger rules, architecture, tech-stack decision, roles, legal flags |
| [`docs/03-roadmap-and-migration.md`](docs/03-roadmap-and-migration.md) | Phased build plan, legacy data migration, testing strategy |
| [`docs/04-git-github-setup.md`](docs/04-git-github-setup.md) | Setting up Git and GitHub for this project |
| [`docs/05-member-agreement.md`](docs/05-member-agreement.md) | The Account Holder's Agreement, the amended clause 6, the side-letter, and a check of every clause against the software |
| [`docs/06-remaining-work.md`](docs/06-remaining-work.md) | **No open decisions** — all settled; the implementation list is in `07` |
| [`docs/07-implementation-tasks.md`](docs/07-implementation-tasks.md) | **Implementation tasks** — all nine tasks built (statements, email, membership year, backups, rate limiting, passkeys, multi-community, member PWA, runbook) |
| [`docs/08-planned.md`](docs/08-planned.md) | **Planned / not built** — designs described in the documents that are not part of the running system |
| [`docs/09-operator-runbook.md`](docs/09-operator-runbook.md) | **Operator runbook** — first setup, members, payments, period end, backups and restore, email, failure paths and the audit log |
| [`docs/design/`](docs/design/) | Administrator-supplied design references, including the Statement of Account example |
| [`docs/source/`](docs/source/) | The original 2002 manual — the domain specification this rebuild is based on |
| [`adapters/README.md`](adapters/README.md) | Where the web stack plugs into the framework-free domain |

## Current status

| Layer | Status |
|---|---|
| Domain rules (money, ledger, charges, period end) | ✅ complete, pure Python, no framework imports |
| Database schema + constraints | ✅ complete, plain Postgres DDL |
| Persistence (ledger reads/writes) | ✅ complete, plain `psycopg` SQL |
| Web application | ✅ Django 5.2 LTS + HTMX: dashboard, roster, payments, statements, period end, bulletin board, admin |
| Auth and roles | ✅ per-community member, recorder, accountant, trustee, administrator; one login per membership |
| Period-end charge run | ✅ open / preview / charge / close, with the rounding remainder reported |
| Clauses 9 and 13 | ✅ board disclaimer; trustee repayment flag on a payment |
| Close Period End | ✅ applies the monthly flat fee, then demurrage, then closes, as one step |
| Transaction fees | ✅ percentage, at transaction time, split and capped; flat fees are monthly |
| Administration settings | ✅ system details and the transaction-fee policy |
| Community modes | ✅ single and multiple, from `MLETS_DEPLOYMENT_MODE`; `/c/<slug>/` paths and a chooser |
| Bulletin board | ✅ browse/post, expiry, edit/archive, My listings; ⬜ email digest |
| Announcements | ✅ community-wide page with history; ⬜ email digest |
| Statements | ✅ screen, CSV and PDF, with the 30-day notice; account certificate in all three |
| Monthly email | ✅ statement PDFs over SMTP, failure reporting, IMAP bounce polling, January renewal notice |
| Membership year | ✅ calendar year with `expires_on`; administrator-confirmed `expire_memberships` |
| Backups | ✅ before sign-out, last 30 kept, audited override; restore drill still in the runbook |
| Passkeys | ✅ WebAuthn registration and sign-in, several per person, one-time administrator recovery link |
| Tests | ✅ 122 domain + 240 web = 362, all passing against real Postgres |
| Legacy `.DAT` extractor | ✅ complete, validated against the 1994 sample install |
| Legacy data importer | ➖ not needed — no legacy data is being imported |
| National-currency accounting | ➖ outside this program — recorded separately |
| Offline desktop package | ⬜ later milestone — see [`docs/08`](docs/08-planned.md) |
| Member PWA | ✅ installable mobile app at `/c/<slug>/app/`, green brand, Figma-guided; JSON API, manifest, service worker |
| Login throttling | ✅ 5 failed/hour/IP and 10 failed/hour/username; `unlock_login` command |
| Member privacy | ✅ balance and turnover for all members; statements for staff and the member only |
| Schema upgrades | ✅ versioned: `db/schema.sql` plus numbered `db/migrations/` |
| Annual tax statement | ⬜ planned — format recorded in [`docs/08`](docs/08-planned.md) |
| Remaining decisions | ✅ none — all settled |
| Operator runbook | ✅ setup, period end, backup/restore, email, failure paths and audit log; clean-install checklist |
| Implementation tasks | ✅ 1–9 built; the operator runbook is [`docs/09`](docs/09-operator-runbook.md) |

## The one rule that matters

Every payment is a double-entry posting whose lines must sum to zero, enforced
by a deferred constraint trigger in Postgres:

```sql
CREATE CONSTRAINT TRIGGER payment_must_balance
    AFTER INSERT OR UPDATE OR DELETE ON payment_line
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION assert_payment_balanced();
```

Because every payment balances, the sum of all member balances is automatically
zero — the legacy system's manual "System Analysis" becomes a guarantee instead
of an audit.

Three more decisions worth knowing:

- **Balances are derived, never stored.** `account_balance` is a `VIEW` over
  `payment_line`. There is no counter to drift out of step with the journal,
  and no lost-update race to get wrong.
- **Money is integer minor units.** No floats, no `DECIMAL`. The legacy
  system's `CHARGEFRACT` column — a per-member leftover fraction — has become a
  proper *rounding-dust accumulator* on the community, reported but not posted.
- **Nothing is deleted.** Corrections are reversing payments that reference the
  original. The legacy system had no audit trail at all.

## The one legal point, settled

Clause 6 of the member agreement pegs one unit of internal currency to one
unit of national currency. The peg is **retained**: the currency is not
convertible and not redeemable, so it is a unit of account within an
association rather than a payment instrument. The software matches that: there
is no exchange rate anywhere in the system and no way to redeem a balance.

**Clause 6 has been amended** so that the currency is stated to be not
convertible, not redeemable, and to carry no obligation to exchange at any
rate. The defence rests on the difference between notional parity and
redeemability, and clause 6 on its own left that ambiguous. Members also sign
a short side-letter stating the same position in plain language.

Both documents are generated from templates and printed as PDFs — see
[`docs/05-member-agreement.md`](docs/05-member-agreement.md), which also
checks all thirteen clauses against what the software actually enforces.

## Licence

The project's code and documentation are licensed under
[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International
(CC BY-NC-SA 4.0)](LICENSE).

The vendored `htmx` library keeps its own Zero-Clause BSD licence; see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

CC BY-NC-SA 4.0 is a content licence, not an OSI-approved software licence.
Commercial use requires the copyright holder's permission. Dependencies
installed from `pyproject.toml` keep their own licences.

## Getting started

### The quick way: Docker for Postgres, Django on the host

```bash
export PATH="$HOME/.local/bin:$PATH"
uv sync --all-groups

cp .env.example .env          # set POSTGRES_PASSWORD and the rest
docker compose up -d db       # Postgres on 127.0.0.1:5432

# Run the application from the host against that database.
export DJANGO_DEBUG=1         # local development; no secret key needed
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5432
export POSTGRES_DB=mlets POSTGRES_USER=mlets POSTGRES_PASSWORD=change-me
export MLETS_COMMUNITY_SLUG=your-town
export MLETS_DEPLOYMENT_MODE=single   # or multi, for a chooser and several communities

uv run python manage.py migrate                 # Django's tables
uv run python manage.py apply_domain_schema     # the ledger, at its current version
uv run python manage.py create_community \
    --slug your-town --name "Your Town Mutual Credit" --unit "Credits"
uv run python manage.py create_member \
    --community your-town --number A1 --first Alice --last Anders \
    --username alice --password a-long-password
uv run python manage.py createsuperuser
uv run python manage.py runserver 8000
```

Open <http://localhost:8000/>. It redirects to `/c/your-town/`. Sign in as the
superuser to see the back office, or as a member to see the roster, their own
statement and the board. In `multi` mode the sign-in page leads to a community
chooser.

Passkeys need a secure context: `http://localhost` is accepted by browsers,
but a plain-HTTP address on a network is not. Set `MLETS_RP_ID` to the domain
in production. A sign-out takes a `pg_dump`; the Docker image includes the
PostgreSQL client tools, and a host run needs them installed too.

### The member app

Members sign in at **`/c/<slug>/app/`**. It is a mobile-first, installable PWA
with its own manifest, green icons and service worker. It covers the overview,
recording a payment as the payer, the statement, the marketplace, announcements,
own details, Member Lookup and the payee QR. It is online-only: there is no
offline outbox, and the service worker caches the shell rather than account
data. The JSON API is under **`/api/c/<slug>/`**.

The layout follows the administrator's Figma Community Exchange design as a
guide; the colours follow the existing green brand.

The password in `POSTGRES_PASSWORD` must match the one in `.env`, because the
compose database uses it.

**Without Docker**, install PostgreSQL and point the same variables at it:

```bash
sudo apt install postgresql
sudo systemctl start postgresql
sudo -u postgres createuser --pwprompt mlets
sudo -u postgres createdb -O mlets mlets
```

### Adding members

`create_member` creates the member, their membership and their ledger account
together, and optionally a login for the member app. The Django admin can edit
a member afterwards, but it does not create the ledger account, so use the
command for onboarding.

### Running the tests

```bash
export TEST_DATABASE_URL="postgres://mlets:change-me@127.0.0.1:5432/mlets"
uv run pytest                                    # domain: unit, property, integration
DJANGO_DEBUG=1 uv run python manage.py test mlets.web
```

The integration tests create their own schema in that database, and the web
tests create a test database. No second Postgres service is needed. If Postgres
is unreachable, the integration tests skip, so `pytest` still works on a laptop.

The web tests need `DJANGO_SECRET_KEY` set, or `DJANGO_DEBUG=1`. With debug off
the application refuses to start without a real key.

## The period end, from the command line

The period-end cycle does not need a browser, which is what makes it
schedulable:

```bash
python manage.py open_period  --label "2026 Q2" --opens 2026-04-01 --closes 2026-06-30
python manage.py run_charges  --current-period --policy "Demurrage 1%" [--dry-run]
python manage.py close_period --current-period
```

Inside Docker, the same commands run through the entrypoint's `manage` branch:

```bash
docker compose run --rm web manage run_charges --current-period --policy "Demurrage 1%"
```

## Deployment

`docker compose up --build` brings up Postgres, the web app and Caddy (which
obtains and renews TLS certificates itself). Copy `.env.example` to `.env`
first and fill it in. The web image includes `pg_dump` for the sign-out
backup, and the `backups` volume holds the dumps. SMTP, the system email
address, the IMAP bounce mailbox, the deployment mode and the WebAuthn
relying-party ID are all settings in `.env.example`.

A standalone offline `.deb` is a **later milestone**, not the current
deployment. The preferred route is to package the existing Django + PostgreSQL
app as a local service; see [`docs/08-planned.md`](docs/08-planned.md).

## Repository layout

```
db/schema.sql              the single source of truth for structure + constraints
src/mlets/domain/          pure business rules: money, ledger, charges, period end
src/mlets/infra/           psycopg-based persistence
src/mlets/web/             the Django application
templates/                 server-rendered templates
static/                    plain CSS and vendored htmx — no build step
tests/                     domain tests (unit, property, integration)
docker/                    Dockerfile, entrypoint, Caddyfile
tools/legacy_dat_extractor.py   reads the 1994 Clarion .DAT files directly
tools/legacy_schema/       recovered schema + sample extraction output
docs/                      design documents
docs/source/               the original 2002 manual, kept as read-only reference
docs/agreements/           the agreement and side-letter: templates, PDFs, Markdown
```

## Legacy tooling

No legacy data is being imported. The extractor is kept because it is the
documented record of how the 1994 Clarion/TopSpeed format was understood, and
because it is the reference for `docs/01-legacy-analysis.md`.

```bash
# Read the 1994 Clarion .DAT files and emit CSV
python tools/legacy_dat_extractor.py "/path/to/Mlets V1R3" ./out
```
