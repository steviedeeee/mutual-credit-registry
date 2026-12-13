# Legacy Analysis — MultiLETS Manager V1R3

Recovered from the source material in
`~/Desktop/2 Areas - Long Term Responsibility/Complementary - Community Currencies/Mlets Rebuild/`

| Artifact | Date | What it is |
|---|---|---|
| `mlets software architecture.doc` | 2004 | The screen-by-screen spec for an "Internet Version" (attached by you) |
| `Manual operation of a Mutual Credit System.doc` | 2002 | Stephen DeMeulenaere — the **domain** spec and sample member agreement |
| `Mlets Suite/Mlets V1R3/` | 1994 | The actual working program: Clarion/TopSpeed DOS app + data files |
| `mlets3.zip` | 1993 | The predecessor build (same schema, earlier revision) |
| `README.XCH` | 1994 | Formal spec of the CSV import/export formats |

---

## 1. What the system actually is

MultiLETS is a **multi-tenant mutual credit (LETS) ledger manager**. It is *not* a
general ledger: it tracks balances of community currency inside one or more closed
trading networks ("systems").

The critical domain rules come from the 2002 manual, not from the code:

- **Zero-sum invariant.** `sum(positive balances) − sum(negative balances) == 0`.
  The administration must never create currency. Every account opens at zero and
  closes at zero.
- **Double entry**, but only for internal-currency trades. National currency and
  barter are explicitly *not* recorded.
- **Transparency.** Clause 7 of the member agreement: *"Any account holder may know
  the trading number, balance and turnover of another account holder at any time."*
  Balance visibility is therefore a **product feature**, not a privacy leak.
- **Interest on positive balances only** (i.e. demurrage), to fund administration.
- **Trustee authority.** A trustee may decline or rescind a transaction.
- **Period end** every 2–3 months: apply charges, clean the bulletin board, publish
  statements, run "System Analysis" (the zero-sum audit).
- **Defaults** become the collective debt of the membership.

> **Domain note.** The legacy app called a person an *Origin* and a person's
> participation in a system a *Ledger*. That naming is the single biggest source of
> confusion in the old schema and is worth renaming in the rebuild.

---

## 2. Recovered schema (from the live data files)

Extracted from the `.DAT` files. Every column below is real, read from disk.

### `ORIGINS` → people (2 records in the sample install)

| Column | Type | Notes |
|---|---|---|
| `ORIGINID` | text(16) | member/trading number (`adm` = administration account, `2` = a member) |
| `LASTNAME` / `FIRSTNAME` / `ALTNAME` | text(40/20/20) | `ALTNAME` held the trading name ("TA") |
| `STREET` / `STREET2` / `TOWN` / `POSTCODE` | text(40/40/20/10) | address |
| `PHONE` / `ALTPHONE` | text(14/30) | |
| `REGION` | text(4) | |
| `JOINDATE` | date (4) | days since **1800-01-01** |
| `STATUS` | byte | `A`=Active, `D`=Dormant, `E`=Expired |
| `CHARGE` | byte | `Y`/`N` — is this member charged at period end |
| `DISTRIB` | text(3) | distribution code (mailing/report grouping) |
| indexes | | `BY_ORIGINID`, `BY_LNAME`, `BY_DISTRIB` |

### `LEDGERS` → membership + running balances

| Column | Type | Notes |
|---|---|---|
| `ORIGINID` | text(16) | FK → ORIGINS |
| `NETWORKID` | text(16) | FK → NETWORKS |
| `OBALANCE` / `OTURNOVER` | decimal(8,2) / (10,2) | **opening** balance & turnover for the period |
| `ORATIO` | decimal(6,2) | opening balance-to-turnover ratio |
| `OTRANSACT` | long | opening transaction count |
| `CBALANCE` / `CTURNOVER` | decimal(8,2) / (10,2) | **current** balance & turnover |
| `CRATIO` | decimal(6,2) | current balance-to-turnover ratio |
| `CTRANSACT` | long | current transaction count |
| `NCRATIO` | decimal(6,2) | net credit ratio |
| `CHARGEFRACT` | decimal(3,2) | **fractional remainder of applied charges** ← rounding hack, see §4 |
| indexes | | `BY_ORIGINS`, `BY_NETWORKS` |

This table is three things crammed together: a **join table** (person × network),
**materialized balances**, and **period snapshots**. It also mixes *opening* and
*current* values in one row, so it can only ever hold one open period.

### `NETWORKS` → currency systems

`NETWORKID` text(16) · `NETWORKNAME` text(30) · `UNITNAME` text(8) ·
`CONTACT` text(25) · `PHONE` text(14) · index `BY_NETWORKID`

### `JOURNAL` (stack) / `JOUHIST` (history) → transactions

Identical column sets:

`POSTDATE` date · `ACKDATE` date · `ORIGINID` text(16) (trader) ·
`WITHID` text(16) (counterparty) · `AMOUNT` decimal(8,2) ·
`NETWORKID` text(16) · `DESCRIPTION` text(40) ·
`ACKTYPE` text(2) (`NT`=normal, `TA`=adjustment, `TC`=charge) · index `BY_ORIGINID`

`JOURNAL` = unposted stack; `JOUHIST` = posted history. The period-end "close off"
step copies stack → history.

### `ACKSTACK` (stack) / `ACKHIST` (history) → payment acknowledgements

`ACKNOWLID` long · `ACKDATE` date · `GIVID` text(16) · `GIVNAME` text(8) ·
`RECID` text(16) · `RECNAME` text(8) · `AMOUNT` decimal(8,2) ·
`NETWORKID` text(16) · `DESCRIPTION` text(40) · `ERROR_FLAG` long ·
`ACKTYPE` text(2) · index `BY_ID` / `BY_DATE`

This is the LETS distinctive feature: **the payee confirms receipt**. The payer's
right to verify is in the member agreement.

### `NOTICES` → bulletin board

`ACCOUNTID` text(16) · `CATEGORY` text(2) · `TYPE` text(2) (offer/request) ·
`CREATEDATE` date · `EXPIRYDATE` date · `CONTENTS` text(240) ·
indexes `BY_ACCOUNTID`, `BY_CATEGORY`

### `CATEGORY` → notice categories

`CATEGORY` text(2) · `DESCRIPTION` text(2) · indexes `BY_CATID`, `BY_DESC`

### `SETUP` → configuration

`CLOSE_DATE` date · `CLOSE_STATUS` byte (0=complete, 1=charges posted,
2=statements printed) · `PAGE_LENGTH` byte · `SETP_LENGTH` text(10) ·
`CONDENSED_ON` text(10) · `PRINT_PORT` text(4) · `REG_NAME` text(16) (admin
account id) · `HOME_NAME` text(16) (default system id)

### `ACCOUNTS` → per-system account list

`ACCOUNTID` text(16) · `NAME` text(20) · `PHONE` text(14) · index `BY_ACCOUNTID`
— undocumented in `README.XCH`; effectively vestigial in the modern model.

---

## 3. The binary format (reverse engineered, validated)

`tools/legacy_dat_extractor.py` reads these files directly.

```
0x00  'C3' 0xa0|0x80      signature
0x25  'RECORD' + padding + 3-char table name
      field descriptors:
        'PFX:FIELD'  (space padded)
        u16 offset   byte offset of the column inside the record body
        u16 width    width of the column in bytes
      index-descriptor trailers   (names containing ':BY_' — not data columns)
      records, each:
        5-byte record header
        field body, laid out at the descriptor offsets
```

Key facts:

- **Date encoding** is 4 bytes LE = days since **1800-01-01** (validated: the
  sample install decodes to 1993-11-27, consistent with the Nov 1994 build).
- **Decimals** are Clarion scaled decimals: `width-1` bytes of little-endian
  magnitude plus a 1-byte sign, value = magnitude / 10^scale.
- The **record count is not stored reliably**, but records are appended at EOF, so
  `first_record = filesize − n × (5 + record_width)`; the extractor scores each
  candidate `n` and picks the one whose records all decode cleanly.
- The `.K01` / `.K02` files are B-tree index files, not needed for extraction.

### Verified sample output

```
ORI  ORIGINID='adm'  LASTNAME='Registry Administration'  JOINDATE=1993-11-27  STATUS=A CHARGE=N
ORI  ORIGINID='2'    LASTNAME='Transition Account' FIRSTNAME='Sample Member' ALTNAME=TA
                     PHONE=000 000 0000  JOINDATE=1993-11-27  STATUS=A CHARGE=N
NET  NETWORKID='reg' NETWORKNAME='Example LETS Registry Admin.' CONTACT='Sample Member'
LED  ORIGINID='adm' NETWORKID='reg'
LED  ORIGINID='2'   NETWORKID='reg'
SET  CLOSE_DATE=1993-11-27  REG_NAME='adm'  HOME_NAME='reg'
```

The sample install is essentially empty (no transactions, no notices), so it
exercises the schema but not the data volume.

---

## 4. Design problems in the legacy model (fix these)

1. **Not a real double-entry ledger.** `JOURNAL` stores a *single* signed amount
   with two party IDs. There is no chart of accounts, no debit/credit lines, and
   no way for the database to prove a transaction is balanced. The zero-sum
   invariant was checked **manually**, at period end, by a human summing two
   printed reports. → **Enforce it in the database at write time.**

2. **`LEDGERS` mixes join table, materialized balance, and period snapshot.**
   Balances are denormalized counters maintained by application code, so they can
   and do drift from `JOURNAL`. They can only represent one open period.
   → **Separate the tables; derive balances from journal lines.**

3. **Acknowledgement data is kept in a parallel stack/history pair** with its own
   amount, its own IDs and its own copy of the description — entirely independent
   of `JOURNAL`. The two can disagree, and nothing detects it.
   → **Make acknowledgement a *state* on the payment, in the same row.**

4. **`CHARGEFRACT`** — a per-member "fractional remainder of applied charges" —
   exists purely to paper over decimal rounding on demurrage. The system admits
   it cannot represent a charge cleanly.
   → **Integer minor units; the fractional remainder is reported as dust on the charge run, not posted.**

5. **`ACKTYPE` is a 2-char magic string** (`NT`/`TA`/`TC`) with no referential
   integrity. → **Enum / lookup table.**

6. **No audit trail.** Nothing records *who* recorded a transaction, when it was
   posted, or what it was before a correction. Corrections were made by editing
   or by writing an adjustment transaction with no link to the original.
   → **Append-only journal + reversal entries + an audit event log.**

7. **No idempotency.** A retried or double-clicked transaction entry posts twice.
   → **Idempotency key, unique per community.**

8. **No referential integrity.** `ACCOUNTS.DAT` is empty while `ORIGINS.DAT`
   holds people; `LEDGERS` references IDs with nothing enforcing they exist.
   → **Real foreign keys.**

9. **Names are denormalized into transaction rows** (`GIVNAME`, `RECNAME`), so
   renaming a member leaves stale names scattered across history.
   → **Names come from the member record; history stores IDs.**

10. **The "Internet Version" spec (2004) has no authentication model** beyond
    `UserID / Pass` on a flat screen list, and no notion of the five roles the
    2002 manual actually defines (Administrator, Accountant, Transaction Recorder,
    Trustee, Member). → **Real roles and permissions.**

---

## 5. Legacy → modern mapping

| Legacy | Modern | Notes |
|---|---|---|
| `NETWORKS` | `Community` | + `unit_name`, `decimal_scale`, `status`, contact |
| `ORIGINS` | `Member` | + email, photo, privacy settings |
| `LEDGERS` (join part) | `Membership` | Member × Community, with status + `charges_apply` |
| `LEDGERS` (balances) | *(derived)* | from `payment_line`; `account_balance` is a view, not a cache |
| `LEDGERS` (snapshots) | `PeriodBalance` | per (membership, period) |
| `JOURNAL` / `JOUHIST` | `Payment` + `PaymentLine` | one table, `status` replaces stack-vs-history |
| `ACKSTACK` / `ACKHIST` | `Acknowledgement` | linked to the payment it acknowledges |
| `NOTICES` | `Listing` | offer/request, with expiry |
| `CATEGORY` | `ListingCategory` | |
| — | `Announcement` | the 2004 spec's noticeboard/announcements, never implemented |
| `SETUP` | `Community` settings + `Period` | `REG_NAME` → admin membership, `HOME_NAME` → default community |
| `ACCOUNTS` | *(dropped)* | redundant with memberships |
| `SET:CLOSE_DATE` / `CLOSE_STATUS` | `Period` | one row per period-end cycle |
| `CHARGEFRACT` | *(reported)* | the charge run reports the fractional remainder as dust; it is not posted |
