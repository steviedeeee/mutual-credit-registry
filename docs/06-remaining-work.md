# Remaining work — updated 8 December 2026

No decisions remain outstanding. The PWA scope, authentication, offline
behaviour, UI and login model are settled, and everything left is
implementation.

Work that is ready to build is in
[`07-implementation-tasks.md`](07-implementation-tasks.md). Designs that are
described but **not built** are in [`08-planned.md`](08-planned.md).

**National-currency accounting is not part of this program.** It is recorded
separately, so it is not a task here. The internal currency is pegged 1:1 to
the national currency for pricing only.

---

## 1. The task list

**No open decisions.** The PWA scope, authentication, offline behaviour, UI and
login model are settled. The remaining work is implementation: see
[`07-implementation-tasks.md`](07-implementation-tasks.md), especially task 8
for the member PWA and task 7 for the community/role model.

---

## 2. Settled since the list was first written

| Question | Decision |
|---|---|
| What does "may be made public" mean (clause 13)? | **A flag on the payment.** Repayment is sought at the Trustee's direction. It is not a separate request record and has no deadline. **Built.** |
| What is the annual tax statement? | **The format is recorded in [`08`](08-planned.md); implementation is deferred until it is needed.** |
| Where does the clause 9 disclaimer appear? | **On the bulletin board itself**, not before posting. **Built.** |
| Which documents are CSV and PDF? | **All financial documents** — the period statement, any account certificate, and the tax statement when built. The agreement and side-letter remain PDF/Markdown. |
| Are mailing labels needed? | **No.** Batch email replaces them. |
| How often does email go out? | **Monthly**, except tax statements, which go out at the end of the calendar year when they are built. |
| What triggers the monthly run? | **The Close Period End button in the back office.** It applies the monthly flat fee first (if set), then demurrage (if set), closes the period, and then sends the statements. The charges and the close are one transaction; the email is sent after it commits, and a send failure is reported without reopening the period. The CLI remains for recovery. **Built.** |
| How is email sent? | **SMTP.** The monthly batch is the statement PDF, plus the renewal notice in January. A failed send or bounce goes to `MLETS_SYSTEM_EMAIL` (default: `DEFAULT_FROM_EMAIL`). `check_bounces` polls the system mailbox over IMAP. **Built.** |
| Is duplicate-send prevention needed? | **No.** The list is only the account holders' own addresses. |
| What is the membership year? | **The calendar year, expiring 31 December.** A December join gets the following 31 December. Expiry is administrator-confirmed: `expire_memberships` lists candidates and writes nothing until `--apply`. The joining fee is pro-rated outside this program. **Built.** |
| When does a backup run? | **Automatically before a logout completes**, and the result is recorded. The last 30 successful dumps are kept. A failure stops the sign-out until the administrator overrides it; the override is audited. v1 does not encrypt the files. **Built.** |
| Rate limiting? | **Five failed attempts per hour per IP, and ten failed attempts per hour per username. Fixed clock-hour window, database-backed, generic 429, with an admin unlock command. Built.** |
| Passkeys? | **Members use a passkey as the primary factor**, with an administrator-issued one-time recovery link; **staff and the superuser use a passkey plus a password fallback**. Multiple passkeys per person; one relying-party ID for path-based communities. The `webauthn` package is used, credentials live in `passkey_credential`, and the sign-in page offers the passkey first. **Built.** |
| What must the administrator be able to do? | **Everything, without a developer** — open, run and close a period; back up and restore; add a member; reset a password; record transactions. The administrator is the System Administrator and Recorder, and generally one person uses the system. **Built:** [`09-operator-runbook.md`](09-operator-runbook.md), with `system_analysis`, `show_audit` and `backup_database` for the steps that need more than a screen. |
| The legacy distribution code? | **Dropped.** It was a bulk-mailing artefact, and labels are replaced by batch email. |
| Is there a national-currency component? | **No.** National-currency accounting is recorded separately. |
| What happens to a member's negative balance? | **Resolved by people, not by the system.** The member pays it off, or the trustee asks for it under clause 13. No automatic resolution path is wanted, and a debt may sit indefinitely. |
| What does the administration do with the internal funds? | **Spends them on things bought from members**, which keeps the currency circulating. |
| Which charges exist? | **A monthly flat fee (applied first), monthly demurrage, and a percentage transaction fee at the time of a member-to-member payment.** A flat fee is monthly, never a transaction fee. Demurrage is the negative interest on a positive balance, commonly 1% per month. **No charge on a debt.** |
| Which community accounts are in use? | **Administration Account #1 only**, for now. Account #2 and the Membership Fund #3 are deferred. |
| Who bears a transaction fee? | **The Trustee and Board decide** — one side or both. It is a **percentage** and applies only to transactions between members, never to administration transactions, and no members are exempt. A flat fee is a monthly charge instead. **Built:** the split is set in Administration Settings. |
| Who may close a membership with a debt outstanding? | **The administrator**, confirmed 27 November 2026. The software shows the balance and **warns**, but does not block; the debt stays on the account and resolving it is for the administration. |
| Who enters payments in the core? | **The administrator or the transaction recorder**, as in the original model. Members cannot record in the back office; member self-service is deferred to the member app. |
| Who records the payee's response? | **Optional.** The administrator or recorder can record an acknowledgement or dispute on the payee's behalf, but the member app does not require it. |
| Who records in the member app? | **The payer records the payment. The payee does not need to acknowledge receipt.** The back-office acknowledgement/dispute remains optional. |
| What is in the PWA? | **All of it:** own balance, own statement, record a payment as payer, browse/post/manage listings, read announcements, edit own details, and **Member Lookup showing balance and turnover only**. No acknowledgement. |
| Does the PWA work offline? | **No outbox.** It records only when online. The manifest, icons and service worker make it installable and cache the shell, never account data. **Built.** |
| How is the PWA designed? | **Mobile-first**, using the administrator's Figma Community Exchange file as a guide rather than a pixel-exact specification, and following the existing **green** brand rather than the Figma blue. **Built.** |
| How does a login relate to a community? | **One login per membership** (community + role). Switching communities means signing out and in with the other login. A person in two communities has two logins. The superuser is global. The login stores `membership_id`; the membership's role is authoritative and the global role is only a fallback. **Built.** |
| Can a member pay by scanning a QR code? | **Yes, as an option.** Each member can **show a QR on screen** (no print or card yet). It identifies their account — community slug and trading number — and opens the payment form with the payee prefilled. The payer enters the amount and description and confirms. The code carries no amount and no personal data. A code from another community is rejected. Manual Member Lookup remains. |
| What does the Statement of Account look like? | **The administrator's HTML example** at [`docs/design/statement-of-account-example.html`](design/statement-of-account-example.html). The screen, PDF and CSV use the same rows; the email header appears only on the emailed/PDF copy. The example is from another system: this ledger omits credit/debit limits and the separate levy, uses the member's town/region for the sub-area, and keeps the 30-day correction notice. An account certificate is included; v1 has no signature block. **Built.** |
| What decimal scale does the currency use? | **2, fixed.** The internal currency is pegged 1:1 to the national currency, which uses 2 decimals. The schema, the CLI and the display all assume it, and a different scale is refused. |
| How do the docs treat work that is not built? | **A clearly labelled “planned” section**, kept separate from what is built. |
| What happens if a period is closed when the books do not net to zero? | **It is refused before anything is written**, so the period stays open and repairable. The check lives in the service, so the web, the CLI and the admin cannot drift apart; the admin's period screen is read-only. |
| What is audited? | **Every ledger change**, plus membership status changes, period opening and closing, and charge-policy changes. Other administrative edits remain in Django's admin log. |
| How will the app be installed on an offline computer? | **A local `.deb` is the preferred route, deferred to a later milestone.** Keep the existing Django + PostgreSQL app and package it as a local service. SQLite would require re-establishing the balance guarantee, so it is a data-layer rewrite, not a packaging change. See [`08`](08-planned.md). |
| How are single and multiple communities delivered? | **One codebase and one package, with a setup mode.** **Multi-community is in V1.** `MLETS_DEPLOYMENT_MODE` chooses single or multi. Single mode uses a configured slug and redirects `/` to `/c/<slug>/`; multi mode adds a chooser, a switcher and superuser community registration. **Built.** |
| What roles does each community have? | **The full set** — member, recorder, accountant, trustee and administrator. The role is held on the membership, so each community can have several people in each role, and a person can hold different roles in different communities. The **superuser** is global and can perform any role in any community. |
| Who assigns roles? | **A community's administrator assigns roles within that community; the superuser can assign any role in any community.** |
| How does the app select a community? | **The community is in the URL path** — `/c/<slug>/` for pages, `/api/c/<slug>/` for the mobile app. The server-side session may remember the last used community for convenience only; it is never the authority. Single mode redirects `/` to the one community; multi mode shows the chooser. **Built.** |
| How does the PWA authenticate? | **The Django session plus CSRF**, because the PWA is served same-origin. No token is stored in IndexedDB. |
| Are roles global or per community? | **Per community**, decided 2 December 2026, so other people can assist. The role sits on the membership; a staff member has a membership in each community they assist, with `charges_apply = false` if they do not trade. Superusers remain global. **Built** with the multi-community task; the in-app member page lets an administrator assign a role. |
| How are announcements delivered? | **A community-wide page**, with no expiry, no targeting and no per-member read state. An announcement stays until it is changed. No popup or push; it is a page linked from the PWA menu. **Built** in the web app. |
| Is there a separate login for the trustee? | **Not required.** One administrator login can run the system. The trustee role exists and can be given its own login if the community wants an independent trustee. The administrator (superuser) can create announcements and, as superuser, rescind or request repayment. With per-community roles, other people can assist. |
| How are announcements kept? | **Newest at the top, previous announcements below.** Adding a new one does not remove or overwrite the old ones; the page shows the full history. |

### Already built and merged

- Statements of Account and account certificates as screen, CSV and PDF, from
  one builder; the 30-day notice and the supplied layout are in all three.
- The monthly statement batch over SMTP, with the PDF attached, a failure
  report to the system address, an email log, IMAP bounce polling, and the
  January renewal notice. Close Period End sends it after the charges commit.
- The calendar membership year: `expires_on`, the December rule, and the
  administrator-confirmed `expire_memberships` command.
- Backups before sign-out, the last 30 kept, and the audited override.
- Passkeys with py_webauthn, several credentials per person, the passkey-first
  sign-in page, and the administrator-issued one-time recovery link.
- Multi-community paths (`/c/<slug>/`), the chooser and switcher, superuser
  community registration, per-community roles on the membership, the
  login-to-membership link, and cross-community isolation tests.
- The operator runbook at [`09-operator-runbook.md`](09-operator-runbook.md):
  setup, members, payments, period end, backup/restore, email, failure paths
  and the audit log, with a clean-install checklist. The operator commands are
  `system_analysis`, `show_audit` and `backup_database`.
- The member PWA at `/c/<slug>/app/`: overview, payment as payer, statement,
  marketplace, announcements, own details, Member Lookup and payee QR, with a
  JSON API, manifest, icons and service worker. It is installable and online
  only, caches the shell rather than account data, and uses the Django session
  plus CSRF.
- The charge policy rework: `percent_of_negative_balance` removed, `demurrage`
  added, base is `max(balance, 0)`.
- Administration Account #1 as a proper reference from the `community` row, so
  the charge run cannot duplicate it or lose it to a rename.
- The rounding surplus reported rather than posted — there is one community
  account, so there is nowhere for it to go.
- The ledger's ability to carry a three-legged fee posting, verified end to end.
- The whole period end on the command line — `open_period`, `run_charges`,
  `close_period` — so it can be scheduled with cron.
- Clause 11: the admin shows a member's balance and **warns** when a
  membership is closed with a debt outstanding. It does not block, and the
  administrator may proceed. The debt remains on the account.
- The back office follows the original model: only an administrator or
  transaction recorder enters a payment. The payee's response is recorded on
  their behalf, and the acknowledgement stores the payee and the staff user
  who acted.
- `close_period` refuses a community that does not net to zero **before** it
  writes anything, so the period stays open and repairable. The admin's period
  screen is read-only.
- Membership status changes, period opening and closing, and charge-policy
  changes are written to `audit_event` with the actor.
- Clause 13: a trustee may set a **trustee-request flag** on a payment. It is
  shown on the payment and the member's statement, and setting or clearing it
  is audited.
- Clause 9: the bulletin board carries the quality disclaimer.
- **Close Period End** applies the monthly charge policy and closes the open
  period as one step. It refuses if no monthly charge is set, and if the books
  do not net to zero. Both steps are undone if either fails.
- Member privacy: every member sees balances and turnover; statements, payments
  between others, and side-letters are for staff and the member only.
- Every lookup of a community's records is limited to that community.
- Payment entry and listing posts carry an idempotency key, so a double
  submission records once.
- Schema changes are versioned migrations, applied by `apply_domain_schema`.
- The legacy distribution code is removed from the schema, the models and the
  repository.
- Transaction fees are built: a percentage, taken at the time of a
  member-to-member payment, split between payer and receiver, and capped at
  one minor unit below the payment so the receiver is never pushed into debt.
  The fee is a third leg to Administration Account #1.
- The monthly run applies a flat fee first, then demurrage on the balance it
  leaves. Both are chosen in Administration Settings.
- Administration Settings holds the system name, address, contact details and
  the transaction-fee policy. It is editable by the administrator.
- The bulletin board is complete for v1: browse and post, offers/requests and
  category filters, expiry enforced on read and by the daily
  `expire_listings` command, member edit/archive, and a My listings view.
- Announcements are a community-wide page, managed in Django admin, with no
  expiry, targeting or per-member read state. The newest is the current
  announcement; earlier ones remain below as history.

---

## 3. The notes behind the decisions

### 3.1 The demurrage

Demurrage is the negative interest charged on a **positive** balance. The
member pays; the community receives. It is commonly set at 1% per month, which
is 100 basis points.

**There is no charge on a debt.** A member in credit is charged; a member who
owes is charged nothing. The base is `max(balance, 0)`, so a member in debt is
simply not charged rather than being charged and then deselected.

When the exact charge is not a whole number of minor units, the policy's
rounding mode decides: `down` (the default) never charges a member more than
the exact percentage; `up` rounds up. Either way the difference is reported as
dust on the charge run, and nothing is posted for it — there is one community
account, so any over-collection simply stays in it.

### 3.2 Negative balances

Resolved by people. The member pays it off, or the trustee asks for it under
clause 13. Nothing in the system does it automatically, and a debt may sit on
an account indefinitely until somebody acts. The software's job is to make it
visible, not to resolve it.

The manual describes the community drawing on the administration's balance
account when a departing member will not settle up. That write-off is **not
wanted**, and Account #2 is deferred in any case.

### 3.3 The reserved accounts

The manual, §1:

> The first three accounts in the System should be reserved for use by the
> administration. These are the Administration Account #1, Balance Account #2,
> and Membership Fund #3.

**Only Administration Account #1 is in use for now.** Account #2 and the
Membership Fund #3 are deferred.

If Account #2 is ever brought in, the open questions are whether the
period-end charge splits between #1 and #2 and at what proportion — the manual
says #2 "receives a portion of this" — and what happens to its balance when
it is drawn on.

### 3.4 National currency is outside the program

The internal currency is pegged 1:1 to the national currency **for pricing
only**. The program records only internal-currency trades and charges.

National-currency accounting — bank accounts, joining and annual fees,
receipts, payments and the community's tax position — is recorded separately.
No national-currency balance is held in this ledger, and no posting here
creates one. The member agreement's clause 6 keeps the legal position: the
internal currency is not convertible and not redeemable.

---

## 4. The monthly run

**Decided: no worker.** The period end is already a management command and is
synchronous. The monthly run applies a flat fee first, then demurrage on the
balance it leaves. The monthly send is triggered by the **Close Period End** button
in the back office, which closes the period and sends the statements. The
period-detail action and the CLI remain for recovery. Backups run
synchronously at logout. Listing expiry, if added, is a daily command.

Email goes over SMTP. A failed send or bounce goes to the system email address.
No duplicate-send record is kept: the list is only the account holders' own
addresses.

A worker is reconsidered only if email volume or PDF generation becomes slow
enough to block a request.

---

## 5. The calendar year

**Decided: the membership year is the calendar year**, expiring 31 December.
The joining fee is pro-rated, but that calculation is national-currency work
and happens outside this program; the program only needs the expiry date.

The anniversary alternative was considered: it is fairer to someone joining in
November (a full fee buys a full year), but it spreads renewal administration
through the year and does not line up with the calendar-year tax statement.

**Built:** `membership.expires_on` is set to 31 December of the join year, or
of the following year when the member joins in December. Expiry is
**administrator-confirmed**: `expire_memberships` prints the candidates and
does nothing until `--apply`. A member is not blocked from trading merely
because the national-currency fee is unpaid; that fee is outside this program.
The January statement email carries the renewal notice.
