# Operator Runbook

This is the administrator's manual. It assumes one trusted operator runs the
system, and that the operator is not a developer. Every action below is either
a screen in the application or a single command to copy and paste.

The runbook covers:

1. First setup on a new server.
2. Adding a member, opening their account, and resetting a password.
3. Recording a payment, recording the payee's response, and reversing a
   mistake.
4. Opening a period, previewing the charges, and closing it with **Close
   Period End**.
5. Taking a backup and restoring it.
6. Sending the monthly statements.
7. What to do when the books do not balance or a period refuses to close.
8. Where the audit log is and how to read it.
9. A clean-install test checklist.

> **National-currency accounting is outside this program.** Joining fees,
   annual fees, bank accounts and tax are recorded separately. This runbook
   covers the internal-currency ledger only.

---

## 0. The five-minute version

| When | Do this |
|---|---|
| New installation | Follow section 1 once. |
| New member | `create_member` (section 2). |
| A trade happens | Payments → **Record a payment** (section 3). |
| Monthly/period end | Period End → preview → **Close Period End** (section 4). |
| Before any risky change | `backup_database` (section 5). |
| Statements did not go out | Period End → period → **Send statements** (section 6). |
| Something looks wrong | `system_analysis`, then section 7. |
| "Who did that?" | `show_audit` (section 8). |

All commands below use Docker Compose, which is the normal installation. If
the application runs directly on the host, replace
`docker compose run --rm web manage` with `python manage.py`.

---

## 1. First setup

### 1.1 What you need

- A server with Docker and Docker Compose.
- A domain name pointing at the server.
- A directory for the application and its backups.
- An SMTP mailbox for statements, if email is wanted. It can be the same
  mailbox used for bounces.

### 1.2 Create the environment file

```bash
cd /path/to/mlets
cp .env.example .env
```

Edit `.env`. The values that must be set:

| Setting | What to put |
|---|---|
| `POSTGRES_PASSWORD` | A long random password. |
| `DJANGO_SECRET_KEY` | A long random string. Generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`. |
| `DJANGO_ALLOWED_HOSTS` | The domain, e.g. `lets.example.org`. |
| `MLETS_DOMAIN` | The same domain. Caddy uses it for TLS. |
| `MLETS_COMMUNITY_SLUG` | The short name for the community, e.g. `your-town`. Lower-case letters, digits and hyphens. |
| `MLETS_DEPLOYMENT_MODE` | `single` for one community, `multi` for several. |
| `MLETS_SYSTEM_EMAIL` | Where failed statement sends and bounces are reported. |
| `DEFAULT_FROM_EMAIL` | The sender address on statements. |
| `EMAIL_*` | The SMTP server, user and password if statements are emailed. |

Leave `MLETS_BACKUP_ON_LOGOUT=1`. Keep `MLETS_RP_ID` empty unless passkeys are
used; then set it to the domain (for example `lets.example.org`).

### 1.3 Start the application

```bash
docker compose up -d --build
docker compose logs -f web
```

The web container applies the Django migrations and the ledger schema, collects
the static files, and then starts. Stop following the log with `Ctrl+C`; the
service keeps running.

Open `https://your-domain/`. It redirects to the sign-in page.

### 1.4 Create the community

```bash
docker compose run --rm web manage create_community \
  --slug your-town \
  --name "Your Town Mutual Credit" \
  --unit "Credits"
```

Use the same slug as `MLETS_COMMUNITY_SLUG`. The command creates the
community's **Administration Account #1**, where internal-currency charges are
credited.

### 1.5 Create the administrator login

```bash
docker compose run --rm web manage createsuperuser
```

This is the **superuser**: it is global, can enter Registry Settings, and can
act in every community. Sign in at `/login/`.

You may also create a community administrator who is a member and trades:

```bash
docker compose run --rm web manage create_member \
  --community your-town --number A1 \
  --first "Alex" --last "Admin" \
  --username alex --password "a-long-temporary-password" \
  --role administrator
```

The first login should change that password through the account menu.

### 1.6 Set the system details and charges

1. Open the account menu at the top right → **System Settings**.
2. Fill in the community name, unit, contact details and address. Save.
3. Set the **transaction fee** if the community charges one. It is a
   percentage of a member-to-member payment, split between payer and receiver.
4. For the monthly run, first create the charge policies in **Registry
   Settings → Charge policys → Add charge policy**:
   - **Demurrage** — name `Demurrage 1%`, kind `demurrage`, rate `100` basis
     points (1%), applies to all, rounding down, active.
   - **Monthly flat fee** (optional) — name `Monthly fee 1.00`, kind
     `flat_per_period`, flat amount `100` minor units (= 1.00).
5. Return to **System Settings** and choose the monthly flat fee and monthly
   demurrage. If both are set, the flat fee is applied first and demurrage is
   calculated on the balance it leaves.

The member app is at `https://your-domain/c/your-town/app/`. Members sign in
with their own login. It is installable from the browser's **Install** or
**Add to Home Screen** action.

---

## 2. Members

### 2.1 Add a member and open their account

```bash
docker compose run --rm web manage create_member \
  --community your-town \
  --number B12 \
  --first "Brenda" --last "Baker" \
  --email brenda@example.org \
  --phone "01234 567890" \
  --username brenda \
  --password "a-long-temporary-password"
```

- `--number` is the **trading number** in this community. It is unique.
- The command creates the member, the membership and the ledger account in one
  step. The account opens at zero.
- Omit `--username` and `--password` if the member should not sign in yet.
  A login can be added later in **Registry Settings → Users**; link it to the
  member and the membership.
- `--role` is one of `member`, `recorder`, `accountant`, `trustee`,
  `administrator`; the default is `member`.
- `--no-charges` gives a staff membership that does not pay the monthly
  charges. The account still exists and stays at zero unless used.

A person who belongs to two communities has **two logins**, one per
membership. Switching community means signing out and in with the other login.

### 2.2 Reset a password

```bash
docker compose run --rm web manage changepassword brenda
```

Type the new password twice. This changes the login's password, not the
member's trading number or ledger.

### 2.3 Recover a lost passkey

1. Open **Registry Settings → Users**.
2. Select the login.
3. Run the action **Issue a one-time recovery link**.
4. Copy the link from the confirmation message and give it to the member.

The member opens the link, sets a new password, signs in, and registers a new
passkey from **System Settings → Passkeys**. The link expires after 24 hours
and works once.

### 2.4 A member is locked out

After five failed attempts from one address, or ten for one username, sign-in
is paused for the rest of the clock hour. Clear it with:

```bash
docker compose run --rm web manage unlock_login --username brenda
# or
docker compose run --rm web manage unlock_login --ip 203.0.113.7
```

### 2.5 Membership year and expiry

The membership year ends on 31 December; a December join gets the following
31 December. At the start of January, list who would expire:

```bash
docker compose run --rm web manage expire_memberships
```

Nothing is written until you add `--apply`:

```bash
docker compose run --rm web manage expire_memberships --apply
```

A member is not blocked from trading merely because the national-currency fee
is unpaid; that fee is outside this program.

---

## 3. Payments

### 3.1 Record a payment in the back office

1. Open **Payments → Record a payment**.
2. Choose the payer and the receiver.
3. Enter the amount, a description, and the date of the trade.
4. Confirm.

The fee, if the community charges one, is taken at the same time and shown on
the payment. The receiver does **not** have to acknowledge the payment. A
member can also record a payment as payer in the member app.

### 3.2 Record the payee's response (optional)

1. Open the payment from **Payments**.
2. In **Record the payee's response**, choose how it was confirmed.
3. Press **Record acknowledgement** or **Record dispute**.

A dispute is for the trustee. The response is recorded on the payee's behalf,
as the original paper model did.

### 3.3 Reverse a mistake

Only a trustee (or the superuser) may reverse a payment.

1. Open the payment.
2. In **Rescind**, press **Reverse this payment**.

Nothing is deleted. The system posts a reversing payment and marks the
original as reversed, so both remain in the history. If the payment had a
transaction fee, the reversal refunds it.

### 3.4 Record against a member who owes money

A debt stays on the account until people resolve it. The system does not
write it off. A trustee may use **Clause 13 — request repayment** on a payment
to record that repayment is being sought.

---

## 4. Period end

The period is set by the administrator; it is not a fixed calendar cycle.
**Close Period End** is the monthly run.

### 4.1 Before closing

1. Check **System Settings** has the monthly flat fee and/or demurrage you
   intend to apply.
2. Open **Period End** and confirm the current period is open and its dates
   cover the trades.
3. If no period is open, use **Open a new period** on the Period End page, or:

```bash
docker compose run --rm web manage open_period \
  --label "January 2026" --opens 2026-01-01 --closes 2026-01-31
```

### 4.2 Preview the charges (dry run)

In **Period End → the period → Apply charges**, choose the policy. The preview
shows each member, their balance before, the charge and the rounding
remainder. It writes nothing.

From the command line:

```bash
docker compose run --rm web manage run_charges \
  --current-period --policy "Demurrage 1%" --dry-run
```

### 4.3 Close Period End

On the dashboard or **Period End → the period**, press **Close Period End**.
It applies the monthly flat fee first, then demurrage on the balance the flat
fee leaves, closes the period, writes the member snapshots, and sends the
statement email when email is configured. All the charge and close steps are
one transaction: if any step fails, nothing is kept and the period stays open.
It refuses if the books do not net to zero.

The command-line equivalent:

```bash
docker compose run --rm web manage close_period --current-period
```

The command line does **not** send statements. Use **Send statements** on the
period page, or:

```bash
docker compose run --rm web manage send_statements --latest
```

### 4.4 After closing

- The Period End page shows the charge runs, the totals, the rounding dust and
  the statement email log.
- A member's **Statement of Account** and **Account certificate** are on their
  member page, in screen, PDF and CSV form.
- To repeat after a closed period, open a new period with the next dates.

### 4.5 If the period refuses to close

Read the error on the page. Common causes and fixes:

| Message | What to do |
|---|---|
| "Choose the monthly charges in Administration Settings" | Set the flat fee and/or demurrage in **System Settings**. |
| "The books do not net to zero" | Do not close. Run `system_analysis` and follow section 7. |
| "Apply the monthly flat fee first" | Run the flat fee, then demurrage. |
| "Demurrage has already been applied to this period" | The flat fee can no longer come first. Do not close; reverse the demurrage postings or restore the last backup, then repeat in order. |
| "This period is already closed" | Open the next period. |
| "No open period covers today" | Open a period with dates covering today. |

---

## 5. Backups and restore

### 5.1 Automatic backup

A backup runs automatically **before a sign-out completes**. It is recorded in
the backup log, and the last 30 successful backups are kept. If the backup
fails, the sign-out stops and the page shows the reason. Fix the problem and
try again, or use **Continue signing out without a backup**; the override is
written to the audit log.

Backups are custom-format `pg_dump` files in the configured directory. In
Docker they are in the `backups` volume at `/app/backups`.

### 5.2 Take a backup manually

```bash
docker compose run --rm web manage backup_database --actor "Joan"
```

List them:

```bash
docker compose exec web ls -lh /app/backups
```

Copy one off the server (do this regularly; the volume is not a backup if the
server is lost):

```bash
docker compose cp web:/app/backups/mlets-20260131-120000.dump /secure/offsite/
```

The dumps contain personal data. Keep them on a restricted, encrypted disk or
an access-controlled object store.

### 5.3 Test a restore (do this at least monthly)

The safe drill restores into a **new** database while the live one is left
alone.

```bash
# 1. Choose the dump.
docker compose cp web:/app/backups/mlets-20260131-120000.dump ./restore.dump

# 2. Create a separate database.
docker compose exec -T db sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" createdb -U "$POSTGRES_USER" mlets_restored'

# 3. Put the dump inside the database container.
docker compose cp ./restore.dump db:/tmp/restore.dump

# 4. Restore into the separate database.
docker compose exec -T db sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" pg_restore -U "$POSTGRES_USER" \
   -d mlets_restored --no-owner --no-privileges /tmp/restore.dump'

# 5. Check the restored books.
docker compose run --rm -e POSTGRES_DB=mlets_restored web \
  manage system_analysis --community your-town
```

The last command must print `System analysis: 0.00 — the books balance.` You
can also start a second web process against the restored database and sign in
to a test account.

To make the restored database live:

1. `docker compose stop web`
2. Change `POSTGRES_DB` in `.env` to `mlets_restored`.
3. `docker compose up -d web`
4. Sign in and check a member and a statement.

To go back, restore the original `POSTGRES_DB` and start the web service again.
Do not restore over the live database while the application is running.

---

## 6. Monthly statements and email

### 6.1 Configure SMTP

In `.env`:

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.example.org
EMAIL_PORT=587
EMAIL_USE_TLS=1
EMAIL_HOST_USER=statements@example.org
EMAIL_HOST_PASSWORD=...
DEFAULT_FROM_EMAIL=statements@example.org
MLETS_SYSTEM_EMAIL=admin@example.org
```

Restart the web service after changing `.env`:

```bash
docker compose up -d web
```

To see the messages in the log instead of sending them, temporarily use
`EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`.

### 6.2 Send the statements

**Close Period End** sends the batch automatically after the period commits.
To resend or to send after a command-line close:

- **Period End → the period → Statements → Send statements**, or
- `docker compose run --rm web manage send_statements --latest`

The period page also lists every statement email, its status and any error.
Failures are reported to `MLETS_SYSTEM_EMAIL`.

### 6.3 Bounces

If an IMAP mailbox is configured in `.env`:

```dotenv
MLETS_IMAP_HOST=imap.example.org
MLETS_IMAP_PORT=993
MLETS_IMAP_USER=statements@example.org
MLETS_IMAP_PASSWORD=...
```

Poll it with:

```bash
docker compose run --rm web manage check_bounces
```

A bounce is matched to its statement by Message-ID (or the recipient address),
and the email log entry is marked bounced. Run this daily from cron or a
systemd timer.

The January email includes the membership renewal notice automatically.

---

## 7. When something is wrong

### 7.1 The books do not net to zero

This should be impossible: every payment is a balanced double-entry posting,
enforced by the database. If it is reported:

1. **Do not close the period.**
2. Run:

   ```bash
   docker compose run --rm web manage system_analysis --community your-town
   ```

3. Take a backup for investigation:

   ```bash
   docker compose run --rm web manage backup_database --actor "investigation"
   ```

4. Look at the recent audit events (section 8) and the period's charge runs.
5. Restore the most recent known-good backup into a separate database and
   compare (section 5.3). Do not restore over the live database until you have
   a copy of the current one.
6. If the restored books are sound, switch to the restored database and tell
   members which payments after the backup need re-entering.
7. If the restored books are also wrong, preserve both dumps and contact the
   maintainer. Do not attempt to edit `payment_line` by hand.

### 7.2 A period refuses to close

Use the table in section 4.5. The most common cause is that the monthly
charges have not been chosen in **System Settings**, or that the books do not
balance. The error is also written on the page.

### 7.3 A sign-out is stopped by a backup failure

The page shows the reason. The common causes are:

- `pg_dump` is not installed (the Docker image includes it; a host install
  needs the PostgreSQL client tools).
- The backup directory is not writable or is full.
- The database password in `.env` is wrong.

Fix it and sign out again. If you must continue without a backup, press
**Continue signing out without a backup**; the override is audited.

### 7.4 Statements did not send

1. Open **Period End → the period** and read the **Statement emails** table.
2. A failure is also sent to `MLETS_SYSTEM_EMAIL`.
3. Check the SMTP settings and restart the web service after changing `.env`.
4. Press **Send statements**, or run `send_statements --latest`.

### 7.5 A member is locked out

`unlock_login --username <name>` (section 2.4). If the password is also lost,
use `changepassword` (section 2.2) or a recovery link (section 2.3).

---

## 8. The audit log

The ledger's audit log is the append-only `audit_event` table. It records every
ledger change, membership status change, period open/close, charge-policy
change, role change, passkey change and backup override, with the actor and
the before/after values.

Read it with:

```bash
# The most recent events for the configured community
docker compose run --rm web manage show_audit --limit 50

# Only payment events
docker compose run --rm web manage show_audit --action payment --limit 50

# Only one person's actions
docker compose run --rm web manage show_audit --actor admin --limit 50

# All communities
docker compose run --rm web manage show_audit --all --limit 50
```

Each line shows the time, actor, action, object and a short summary. For
example:

```text
2026-01-31 18:04  admin            payment.posted               payment:...  description=Bread, kind=trade
2026-01-31 18:05  admin            charge_policy.updated        charge_policy:...  name=Demurrage 1%
```

The **Registry Settings → Log entries** page is Django's separate admin log.
It covers changes made in the admin that are not ledger events; the runbook's
`show_audit` is the authoritative ledger view.

---

## 9. Command cheat sheet

Run these from the application directory. Replace `manage` with
`python manage.py` on a host install.

| Purpose | Command |
|---|---|
| Create a community | `docker compose run --rm web manage create_community --slug town --name "Town" --unit "Credits"` |
| Create an administrator | `docker compose run --rm web manage createsuperuser` |
| Add a member | `docker compose run --rm web manage create_member --community town --number A1 --first Alice --last Anders --username alice --password 'temporary'` |
| Change a password | `docker compose run --rm web manage changepassword alice` |
| Unlock a login | `docker compose run --rm web manage unlock_login --username alice` |
| List expired memberships | `docker compose run --rm web manage expire_memberships` |
| Apply expiries | `docker compose run --rm web manage expire_memberships --apply` |
| Check the books | `docker compose run --rm web manage system_analysis` |
| Show audit events | `docker compose run --rm web manage show_audit --limit 50` |
| Manual backup | `docker compose run --rm web manage backup_database` |
| Open a period | `docker compose run --rm web manage open_period --label "January 2026" --opens 2026-01-01 --closes 2026-01-31` |
| Preview charges | `docker compose run --rm web manage run_charges --current-period --policy "Demurrage 1%" --dry-run` |
| Apply charges | `docker compose run --rm web manage run_charges --current-period --policy "Demurrage 1%"` |
| Close a period | `docker compose run --rm web manage close_period --current-period` |
| Send statements | `docker compose run --rm web manage send_statements --latest` |
| Check bounces | `docker compose run --rm web manage check_bounces` |
| Render agreements | `docker compose run --rm web manage render_agreements --output docs/agreements` |

---

## 10. Clean-install test checklist

Follow this on a fresh database before handing the system to a community.
Do not use a developer's shell for any step.

- [ ] Copy `.env.example` to `.env`; set the password, secret key, domain,
      community slug, system email and SMTP.
- [ ] `docker compose up -d --build` completes; `docker compose logs web` shows
      the migrations and the gunicorn start.
- [ ] `create_community` prints an Administration Account #1.
- [ ] `createsuperuser` succeeds; the superuser can sign in.
- [ ] System Settings save; the community name, unit and contact details are
      visible on the dashboard.
- [ ] A demurrage policy and an optional flat-fee policy are created in
      Registry Settings and selected in System Settings.
- [ ] `create_member` creates a member and a login; the member appears on the
      roster with a zero balance.
- [ ] A payment between two members is recorded; both balances change; the
      payment's lines sum to zero.
- [ ] The payee's response can be recorded; a trustee can reverse a payment.
- [ ] A period is opened; the charge preview lists members; **Close Period End**
      closes the period and writes snapshots.
- [ ] The period page shows the statement email log; with SMTP set, the member
      receives a PDF statement.
- [ ] `system_analysis` prints `0.00 — the books balance`.
- [ ] `show_audit` shows the payment, period and charge events with actors.
- [ ] `backup_database` writes a dump; the dump restores into a new database
      and `system_analysis` passes there.
- [ ] The member app at `/c/<slug>/app/` signs in, shows the balance, records a
      payment as payer, lists the marketplace and announcements, and shows the
      QR.
- [ ] A member can edit their own details; Member Lookup shows only the trading
      number, balance and turnover.
- [ ] A sign-out takes a backup and leaves the backup log entry.
- [ ] A locked login is cleared with `unlock_login`.

If every box is ticked, the community can be handed over.
