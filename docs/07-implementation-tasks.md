# Implementation Tasks

Work that is ready to be built. The specification is settled; tasks 1–7 are
built and tasks 8–9 remain.

Decisions still outstanding are in
[`06-remaining-work.md`](06-remaining-work.md).

**National-currency accounting is not part of this program.** It is recorded
separately, so there is no national-side ledger task here. The internal
currency is pegged 1:1 to the national currency for pricing only.

**Status:** all nine tasks are built. The operator runbook is
[`09-operator-runbook.md`](09-operator-runbook.md).

---

## 1. Period statements and other documents as CSV and PDF

**Decided:** all financial documents are available in **both** formats.

| Document | PDF | CSV |
|---|---|---|
| Per-member period statement | yes | yes |
| Account certificate for a departing member | yes | yes |

The annual tax statement is not built yet; its format is recorded in
[`08-planned.md`](08-planned.md) for when it is needed.

### The Statement of Account layout

The administrator supplied an HTML example at
[`docs/design/statement-of-account-example.html`](design/statement-of-account-example.html).
The screen, PDF and CSV use the same rows:

- community header, contact details and the 30-day correction notice;
- account holder, trading number and statement period;
- columns `#`, `Date`, `Account # - Name`, `Description`, `Credit`, `Debit`,
  `Balance` — the example's `Levy` column is omitted;
- brought-forward and carried-forward balances;
- totals for the period and for the lifetime of the account;
- notes: unit name, town/region, fee rate, and links.

The email header in the example (`Subject`, `From`, `To`, `Date`, `Reply-To`)
belongs only to the emailed or PDF copy; the PWA screen omits it.

Three example fields are decided, and the example is from a different system
with different rules:

- **Credit/debit limits** — **omitted for v1.** They are not in this ledger, and
  adding them would also need an enforcement rule.
- **Sub-area** — **replaced by the member's town/region.**
- **Levy** — **omitted as a separate column.** The transaction fee is part of
  the payment and is reflected in the credit/debit. If the community later
  wants a visible fee line, the member's fee share must be stored on the
  payment.

The **30-day correction notice** is kept: "Please examine this statement at
once. If no error is reported within 30 days after receipt, the statement will
be considered correct." It is a policy statement on the statement of account,
not a term of the member agreement.

The agreement and side-letter remain PDF/Markdown; a CSV of a signed document
is not meaningful.

WeasyPrint is installed and the print-stylesheet pattern is already proven by
the agreement documents. The CSV is the same rows the PDF renders, so the two
cannot disagree.

**Built:** the Statement of Account is one builder rendered as a screen, CSV
and PDF, with the brought-forward and carried-forward balances, period and
lifetime totals, the unit/town/fee notes and the 30-day notice. The account
certificate is built in the same three formats.

**Decided:** an account certificate is included. **No signature block in v1**;
the printed community header and the date identify it.

---

## 2. Batch email

**Decided:**

- A **Close Period End** button in the back office applies the monthly flat
  fee (if set), then demurrage (if set), and closes the current period, as one
  step.
- Email goes over **SMTP**.
- Failed sends and bounces go to the **system email address**.
- **No duplicate-send record is needed**, because the list is only the account
  holders' own addresses.
- Everything goes out monthly. Tax statements, when built, go at the end of
  the calendar year.

**Built:** Close Period End applies the monthly flat fee first (if chosen),
then demurrage (if chosen), and closes the open period in one transaction,
refusing if the books do not net to zero. The policies are chosen in
Administration Settings.

**Built:** Close Period End sends each active member their Statement of
Account as a PDF over SMTP. `email_log` records sent, failed and bounced
messages. A failed send is reported to the system address; `check_bounces`
reads the system mailbox over IMAP and marks the matching log entry bounced.
The **Send statements** button and the `send_statements` command retry the
batch.

**Decided:** the system address is `MLETS_SYSTEM_EMAIL`, defaulting to
`DEFAULT_FROM_EMAIL`; the community contact address is used as Reply-To. The
monthly batch is the statement, plus the renewal notice in January. There is
no separate charge notice, because the statement shows the charges.

---

## 3. Calendar membership year

**Decided:** the membership year is the **calendar year**, expiring on
31 December. The joining fee is pro-rated, but that calculation is
national-currency work and happens outside this program.

**Implementation.**

- Add `membership.expires_on`, set to 31 December of the join year (or define
  the December edge case explicitly).
- At year end, mark expired memberships `expired`; do not block a member from
  trading merely because the national-currency fee is unpaid — the two are
  separate.
- The January monthly email carries the renewal notice.
- The program does not calculate or collect the fee.

**Built:** `membership.expires_on` is set by the database to 31 December of
the join year, or of the following year for a December join. Expiry is
**administrator-confirmed**: `expire_memberships` lists who would expire and
writes nothing until `--apply`.

**Decided:** a December join gets the following 31 December, so a member is
never given only a few days. Trading is not blocked automatically because the
national-currency fee is unpaid; the two are separate.

---

## 4. Backups at logout

**Decided:** a backup runs automatically **before the logout completes**, and
the result is recorded.

**Implementation.**

- On logout, run a database backup (for example `pg_dump` in custom format)
  and write a record: started, finished, path, size, status.
- The logout completes only after the backup succeeds.
- Keep the **last 30** logout backups; older ones are pruned.
- If a backup fails, the administrator may **override** and continue; the
  override is written to the audit log with the failure reason.
- Store the backups in a configured directory; a mounted volume or object
  storage can sit behind that path.

**Built:** the dump runs before the sign-out completes and is recorded in
`backup_log`; the last 30 successful dumps are kept. A failure stops the
sign-out until the administrator overrides it, and the override is audited.

**Decided:** v1 does not encrypt the files; the backup directory is the
security boundary. A scheduled restore drill is part of the runbook (task 9).

---

## 5. Rate limiting

**Decided:** five **failed** attempts per hour per IP, and ten failed attempts
per hour per username. Fixed one-hour window, database-backed, a generic 429,
and an admin unlock command.

> **Built.** Fixed clock-hour window; see the implementation notes below.

**Built:** a `login_attempt` table; failures are counted in the current clock
hour. A locked attempt returns 429 with the same message whether or not the
username exists, and is not recorded, so a lock cannot extend itself. A
successful sign-in resets that username's count for the rest of the hour.
`manage.py unlock_login --ip <addr>` or `--username <name>` clears a lock.

Behind Caddy the client address comes from `X-Forwarded-For`, but only when
`MLETS_TRUST_PROXY` is set, which docker-compose does. Otherwise a client could
forge its address.

---

## 6. Passkeys

**Decided:** passkeys are a v1 item.

- Members use a passkey as the primary factor, with an administrator-issued
  recovery path.
- Staff and the superuser use a passkey plus a password fallback.
- A person may register several passkeys.
- One relying-party ID for the installation; communities share the origin
  because they are path-based.
- The PWA authenticates with the Django session plus CSRF.

**Implementation.** WebAuthn registration and assertion; a credential table
(ID, public key, counter, transports, name, dates); challenges stored against
the user; verification of origin, RP ID, challenge and counter.
`django-allauth` or a focused WebAuthn package.

**Built:** registration and assertion use the `webauthn` package
(py_webauthn) and store credentials in `passkey_credential`. A person may
register several passkeys and remove them from Administration Settings. The
sign-in page offers a passkey first and keeps the password as a fallback.

**Decided:** recovery is an **administrator-issued one-time link**. The
administrator issues it from the login's admin page; the member sets a new
password, signs in, and registers a new passkey. The link is stored hashed,
expires after 24 hours and works once. Recovery codes are not built.

---

## 7. Single and multiple community modes

**Decided:** one codebase and one package support both. **Multi-community is in
V1**; single mode remains a setup option. The implementer chooses at setup:

- **Single** — one community, named by `MLETS_COMMUNITY_SLUG`; no switcher.
- **Multiple** — a community switcher after sign-in, and community registration
  for administrators.

The data model is already multi-community: `community_id` is on every table and
per-community zero-sum is enforced. The work is in the web layer.

**Implementation.**

- `MLETS_DEPLOYMENT_MODE=single|multi`, default `single`.
- A request-scoped community from the URL path: `/c/<slug>/` for pages and
  `/api/c/<slug>/` for the mobile app. Single mode redirects `/` to the one
  community; multi mode shows a chooser after sign-in.
- This applies to every request that reads or writes community data — a page
  load, a form post, an HTMX fragment, an API call, a PDF or CSV download.
  Static assets do not need a community.
- The server-side session may remember the last used community for convenience
  only. It is never the authority.
- The PWA is online-only; there is no offline outbox.
- **Per-community roles.** Add `role` to `membership` (member, recorder,
  accountant, trustee, administrator), defaulting to member. Every community
  has the full set, and several people can hold the same role. The effective
  role for a request is the membership role in the selected community; a
  superuser is global and can act in any community. A staff member who does not
  trade has a membership with `charges_apply = false`; the schema still gives
  them an account, which stays at zero. The global `User.role` is no longer
  authoritative.
- A community's administrator assigns roles within that community; the
  superuser can assign any role in any community.
- Each login is tied to **one membership** (community + role). A person with
  two memberships has two logins; switching community means signing out and in
  with the other. The superuser is global.
- Scope every detail lookup by `community_id` — member, payment, period,
  balance and reversal. This is needed in both modes: single mode is multi mode
  with one community and no switcher.
- A switcher showing the communities the user belongs to, or all of them for an
  administrator.
- A community registration screen for administrators; `create_community`
  remains for initial setup.
- The settings page edits the selected community.
- Tests for cross-community isolation.

**Built:** `MLETS_DEPLOYMENT_MODE=single|multi`; the community is selected by
`/c/<slug>/` (and `/api/c/<slug>/`); the middleware strips the prefix so one
flat URL configuration serves every community. In single mode `/` redirects to
the one community. In multi mode a bare path goes to the chooser. The switcher
lists the login's communities (all for a superuser), and the superuser can
register a community. The membership carries the role; the middleware resolves
it for every request; settings edits the selected community; lookups are
scoped by `community_id`; associations are tested for cross-community
isolation.

**Decisions taken while building:**

- **Row Level Security?** Not needed for a trusted single operator; add
  `SET LOCAL app.community_id` if communities are mutually untrusted.
- A login is linked to a membership (`core_user.membership_id`); the global
  `core_user.role` remains only as a fallback for a login not yet linked.
- Community registration is restricted to the **superuser**, who is global;
  an in-community administrator assigns roles within that community.

**Distribution.** One artifact. The installer or first-run setup asks which
mode. Two package names can be produced from the same code if that helps an
implementer, but there is no second codebase.

---

## 8. The member PWA

**Decided scope (v1):**

- sign in and out with a per-membership login;
- own balance and statement;
- record a payment as payer;
- browse, post, edit and archive listings;
- read announcements;
- edit own details;
- **Member Lookup** showing balance and turnover only, keyed by trading
  number;
- **Payee QR codes**, as an alternative to looking up the payee: each member
  can show a QR on screen (no print or card yet) encoding the community and
  their trading number. Scanning it opens the payment form with the payee
  prefilled; the payer enters the amount and description and confirms. The code
  carries no amount and no personal data; a code from another community is
  rejected. Manual lookup remains.

No acknowledgement step. No offline outbox: recording requires a connection.
No push notifications.

**Authentication.** The administrator creates the login for a membership and
issues a one-time invite; the member registers a passkey on first sign-in.
Members use a passkey as the primary factor; staff and the superuser have a
password fallback. A lost passkey is reset by the administrator. Sessions use
the Django session cookie plus CSRF, same-origin.

**API.** The PWA consumes the JSON API under `/api/c/<slug>/...`; the login's
community must match the path. New endpoints beyond the core API:
`GET /api/c/<slug>/members/<number>` returning balance and turnover only, and
`PATCH /api/c/<slug>/me` for the member's own details. There is no
acknowledge endpoint.

**UI.** Mobile-first, built from the Figma design. A manifest and service
worker make it installable; the worker caches the shell, not offline data.

**Privacy.** Member Lookup returns the trading number, balance and turnover,
and nothing else: no address, email or phone. Own-details editing covers the
member's own contact fields, not their trading number or status.

**Payee QR.** The code contains the community slug and the membership trading
number, encoded as a URL to the installation's public origin:
`/c/<slug>/pay?to=<number>`. The phone's camera opens it; the app shows the
payee and requires confirmation, so a QR cannot move money by itself. Generate
it server-side (for example with `segno`) for the screen; there is no print or
member card yet, and no external service. A code from a different community is
rejected.

**Built:** the member app is at `/c/<slug>/app/`, with a JSON API at
`/api/c/<slug>/`. It is a mobile-first single-page shell with a green palette,
using the Figma Community Exchange file as a guide rather than a pixel-exact
specification. It covers the overview, payment as payer, statement, marketplace
(list, post, edit, archive), announcements, own details, Member Lookup and the
payee QR. The manifest, icons and service worker make it installable; the
worker caches the shell, never account data. There is no offline outbox.
Sign-in is the Django session plus CSRF, with a safe `next` return to the app.
The QR opens `/c/<slug>/pay?to=<number>` and prefills the form, so money still
needs the payer's explicit confirmation.

**Before it:** the community resolver and per-community roles (task 7), rate
limiting (task 5), passkeys (task 6) and the JSON API — all now built.

**Tests:** sign-in and per-membership scoping, recording as payer, the
statement, listings, announcements, own details, the Member Lookup field
restriction, rate limiting, and the passkey flow.

---

## 9. The operator runbook

**Decided:** the administrator must be able to do all of this without a
developer, and records transactions as the System Administrator and Recorder.
Generally one person uses the system.

**Implementation.** Write and test a runbook covering:

- first setup: database, community, administrator login;
- add a member, open their account, reset a password;
- record a payment, record the payee's response, reverse a mistake;
- open a period, run the charges (dry run first), close it with the
  **Close Period End** button;
- take a backup and restore one;
- send the monthly email;
- what to do when the books do not balance or a period refuses to close;
- where the audit log is and how to read it.

**Built:** [`09-operator-runbook.md`](09-operator-runbook.md) covers first
setup, members and password recovery, payments and reversals, period end and
the Close Period End button, backups and a tested restore drill, monthly email
and bounces, the failure paths, and the audit log. Three small operator
commands were added so the runbook does not need a developer: `system_analysis`,
`show_audit` and `backup_database`.

The test is simple: follow it on a clean install, with no developer present.
The clean-install checklist is at the end of the runbook.
