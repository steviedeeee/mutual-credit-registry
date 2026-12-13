# Source documents

The rebuild is based on a 2002 manual by Stephen DeMeulenaere. The original
Word file is **held privately by the project author and is not included in this
public repository**. The searchable plain-text transcript is included, with
personal contact details redacted.

## The manual

Stephen DeMeulenaere, 2002 (last saved 16 April 2003). The document's internal
title is *"Operating a LETS without Dependence on Technology"*.

**This is the domain specification.** It is the source of:

| Section | What it defines | Where it lives in the code |
|---|---|---|
| 1. Membership and Accounts | The trading number, the three reserved system accounts (Administration #1, Balance #2, Membership Fund #3), and the account ledger layout | `Membership`, `LedgerAccount` |
| 2. Bulletin Board of Offers and Requests | The marketplace, the offer/request split, the category headings | `Listing`, `ListingCategory` |
| 3. Transactions | Who records a trade, and the double-entry principle | `Payment`, `PaymentLine` |
| 4. Accounts | Updating member ledgers from the transaction ledger | the derived `account_balance` view |
| 5. Periodic Account Clearing | The period-end cycle: charges, bulletin board tidy, statements | `Period`, `ChargePolicy`, `ChargeRun` |
| 6. System Analysis | The zero-sum audit — now a guarantee rather than a manual check | `community_balance_check`, the balance constraint trigger |
| 7. Administration | The five roles: Administrator, Accountant, Transaction Recorder, Trustee, Member | `Role` in `mlets.web.core.models` |
| 8. Development | Lending circles, cooperative enterprise, systems serving other systems | not yet built |
| Appendix | **The Account Holder's Agreement**, thirteen clauses | see [`../05-member-agreement.md`](../05-member-agreement.md) |

### `manual-operation-of-a-mutual-credit-system.txt`

A plain-text transcript of the original manual. It exists so that the text can
be searched and quoted without opening a binary document. Personal contact
details have been replaced with synthetic values; the original file remains
private.

## Provenance

The original Word document is held privately by the project author. It was
copied for the rebuild, and this public release includes the transcript rather
than the binary original.

## Related documents not copied here

Two other files from the same folder are quoted in
[`../01-legacy-analysis.md`](../01-legacy-analysis.md) but are not duplicated
here:

- `mlets software architecture.doc` (2004) — the screen-by-screen specification
  for an "Internet Version" that was never built.
- `Mlets Suite/Mlets V1R3/` — the 1994 working program: Clarion/TopSpeed
  executables and the `.DAT` data files. `tools/legacy_dat_extractor.py` reads
  those `.DAT` files directly; the format is documented in
  [`../01-legacy-analysis.md`](../01-legacy-analysis.md).
