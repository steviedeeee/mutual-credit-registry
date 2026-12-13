# The Account Holder's Agreement

The sample member agreement from *Manual Operation of a Mutual Credit System*
(Stephen DeMeulenaere, 2002), with the amendment to clause 6 and the
side-letter that accompanies it.

**Status:** clause 6 has been amended. The agreement and the side-letter are
generated from the templates in `templates/agreements/`, so the wording has one
home and the printable PDFs cannot drift from it.

| | |
|---|---|
| The agreement, as amended | `templates/agreements/account_holders_agreement.html` |
| The side-letter | `templates/agreements/currency_side_letter.html` |
| Printable PDFs | `docs/agreements/` |
| Plain-text versions | `docs/agreements/*.md` |
| Render a batch for signing | `python manage.py render_agreements --output docs/agreements` |
| View in the browser | `/agreements/account-holders-agreement/` |
| A member's side-letter | `/agreements/side-letter/<membership id>/` |

Add `?format=pdf` to either view for the PDF.

Plain-text versions of both documents, with no commentary, are in
[`agreements/account-holders-agreement.md`](agreements/account-holders-agreement.md)
and [`agreements/currency-side-letter.md`](agreements/currency-side-letter.md).
The templates above remain authoritative; a test checks the two against each
other.

The **original** 2002 document is kept unaltered in
[`source/`](source/) as the historical record. It is what the amendment was
drafted against, and what the analysis in §4 below refers to.

---

## 1. The original agreement

> **Mutual Credit System**
> **Account Holder's Agreement**
>
> 1. The LETS System provides members with an information exchange that supports trading, records transactions and keeps accounts as members request.
> 2. Members shall be willing to trade using the internal currency for items they have listed in the Noticeboard.
> 3. Units of the internal currency can only be transferred from one member's account to another's by the member making payment, or by the Administration applying service charges.
> 4. The Administration of the system will not create the internal currency, and will commit to maintaining a balance of zero in the system as a whole.
> 5. The Trustee may decline to record or may rescind a transaction that is considered inappropriate, or detrimental to the integrity or reputation of the system.
> 6. One Unit of internal currency is considered to represent the nearest equivalent of one National Unit of currency.
> 7. Any account holder may know the trading number, balance and turnover of another account holder at any time.
> 8. Members are responsible for recording their internal currency income for tax purposes.
> 9. The LETS System is not responsible for the quality of goods or services listed and exchanged by members.
> 10. The Administration is authorized to levy charges on member's accounts in the internal currency at rates assessed by the Trustee in liaison with the Member's Board.
> 11. At termination or dormancy of a membership, the member is responsible for returning their balance to zero, if they have a negative account balance.
> 12. Account defaults will become the collective debt of the LETS membership, and serviced by member's fees in an account separate to the Administration account.
> 13. The Trustee may request on behalf of the membership that the member make up their commitment to the community and the request may be made public.

---

## 2. The amendment to clause 6

### 2.1 Why

Clause 6 states a *notional parity*: it tells members roughly what a unit is
worth, so that prices can be set in familiar terms. It does not, on its own,
promise value.

That distinction is the whole of the community currency's legal position. A
currency that is convertible or redeemable for national currency is a payment
instrument, and brings licensing, AML/KYC, reserve safeguarding and audit
obligations with it. A currency that cannot be exchanged for national currency
is a unit of account within an association, and is not.

The 2002 manual already says the system is *"issued interest-free or at an
interest rate"*, and clause 4 forbids the Administration from creating currency
and commits the system to a balance of zero. There is no redemption mechanism
anywhere in the design. The software matches the position exactly: no exchange
rate, no redemption function, no way to convert a balance.

**The gap was in the wording, not the design.** Read cold, clause 6 sounded
like a redemption promise, and a member, an auditor or a regulator could read
it that way.

### 2.2 The amended clause

> 6. One Unit of internal currency is considered to represent the nearest
> equivalent of one National Unit of currency, **for the convenience of pricing
> only. The internal currency is not convertible into national currency and is
> not redeemable. The System has no obligation to exchange internal currency
> for national currency at any rate or in any circumstances, and no member
> acquires any right to national currency in respect of any balance. Where the
> Administration charges a member in national currency, that charge is made in
> respect of the System's own costs and creates no entitlement to internal
> currency.**

### 2.3 What each addition does

| Addition | Why |
|---|---|
| *"for the convenience of pricing only"* | Keeps the parity statement, but limits what it is a statement *about*. |
| *"not convertible into national currency and is not redeemable"* | States the two properties the legal position depends on, in the plainest words available. |
| *"no obligation to exchange … at any rate or in any circumstances"* | Closes the door on an implied exchange promise. |
| *"no member acquires any right to national currency in respect of any balance"* | Answers the question a member would actually ask: *can I get my money out?* |
| *"Where the Administration charges a member in national currency … creates no entitlement to internal currency"* | Closes a second ambiguity: membership fees are real money, and a member could otherwise think paying dollars buys them internal currency. It does not. |

### 2.4 A note on the drafting

The amendment uses **"the System"**, **"the Administration"**, **"member"** and
**"national currency"** — the agreement's own vocabulary, lower-cased in the
same way as the rest of the document. It deliberately introduces no new term.
The 2002 manual titles the document *Mutual Credit System* while clauses 1, 9
and 12 refer to "the LETS System" and "the LETS membership"; aligning those
references was left out of this pass, so the new wording stays inside the
existing vocabulary rather than quietly half-aligning it.

---

## 3. The side-letter

A short document each member signs and holds with their copy of the Agreement.
It states the same position in the plainest language available, and gets the
member to acknowledge it.

> **Mutual Credit System**
> **Side-Letter to the Account Holder's Agreement**
>
> This side-letter applies to the member named below and is signed and held
> with that member's copy of the Account Holder's Agreement.
>
> **The member acknowledges**
>
> 1. Clause 6 of the Agreement provides that one Unit of internal currency is
>    considered to represent the nearest equivalent of one National Unit of
>    currency, **for the convenience of pricing only**.
> 2. The internal currency is **not convertible into national currency and is
>    not redeemable**. The System has no obligation to exchange internal
>    currency for national currency at any rate or in any circumstances.
> 3. **No member acquires any right to national currency in respect of any
>    balance.** A balance is a record of trading between members of the System;
>    it is not a deposit.
> 4. Where the Administration charges a member in national currency, including
>    membership fees and the annual renewal charge, that charge is made in
>    respect of the System's own costs. It creates no entitlement to internal
>    currency, and the System acquires no obligation in respect of internal
>    currency.
> 5. The internal currency is a unit of account within this System. It is not a
>    payment instrument, a deposit, or a financial product, and it is not
>    covered by any scheme for the protection of deposits.
> 6. Nothing in this side-letter varies the Agreement. If this side-letter and
>    the Agreement differ, the Agreement prevails.

Point 5 is the one addition beyond the clause 6 amendment: it rules out the
assumption that a balance might be covered by a deposit-protection scheme,
which is the question a member would ask second.

Point 6 makes the relationship between the two documents explicit. The amended
Agreement governs; the side-letter is the plain-language statement the member
signs having read it.

---

## 4. Every clause against the software

| # | Clause requires | The software | Enforced? |
|---|---|---|---|
| 1 | an information exchange supporting trading; records transactions; keeps accounts as members request | `Listing` (the bulletin board); `Payment`; the member statement. Announcements are table-only and planned | ✅ |
| 2 | members trade using internal currency for items listed on the Noticeboard | `Listing.kind` is `offer` or `request`; the board is a first-class page | ✅ *(the "shall be willing" half is social, not technical)* |
| 3 | units transfer only member→member, or by the Administration applying service charges | `payment.kind` is a constrained enum: `trade`, `charge`, `adjustment`, `opening`, `reversal`. Every posting is a balanced pair of lines | ✅ **by the database** — an unbalanced payment cannot be committed |
| 4 | the Administration will not create currency; the system as a whole balances to zero | The zero-sum invariant, enforced by a deferred constraint trigger. `community_balance_check` reports it; the dashboard shows it; closing a period is refused **before anything is written** unless it reads zero | ✅ **by the database** |
| 5 | the Trustee may decline to record or rescind a transaction | The trustee role; `payment.status = 'disputed'`; reversal payments that reference the original; nothing is ever deleted; every ledger change is in the audit log, as are membership status changes, period open/close and charge-policy changes; other administrative edits are in Django's admin log | ✅ |
| 6 | the 1:1 parity, with the amendment above | No exchange rate, no redemption function, no way to convert a balance — anywhere in the system | ✅ **amended, and the side-letter makes the position explicit** |
| 7 | any member may know any other member's trading number, balance and turnover | Everyone sees the roster's trading number, balance and turnover. Statements are shown to staff and to the member only, so a member's transactions are not open to other members. | ✅ |
| 8 | members are responsible for their own tax | The member statement. The annual tax statement is planned; its format is recorded in [`08`](08-planned.md) | ⏳ |
| 9 | the System is not responsible for the quality of goods or services | The bulletin board page carries the clause 9 disclaimer: the System is not responsible for the quality of goods or services exchanged | ✅ |
| 10 | the Administration may levy charges at rates assessed by the Trustee with the Member's Board | `charge_policy` — kind, rate in basis points, which balances it applies to, rounding mode. Applied at period end by the charge run, with a dry-run preview first. A separate percentage transaction fee is applied at the time of a member-to-member payment; a flat fee is a monthly charge, applied before demurrage | ✅ |
| 11 | at termination or dormancy, a member must return a negative balance to zero | `membership.status` covers active, dormant, expired and closed. The admin shows the balance and **warns** when a membership is closed with a debt outstanding; it does not block, and the administrator may proceed. The debt stays on the account | ✅ **warned, not blocked** — the community decided the administrator may close it, and resolving the debt is the administration's business |
| 12 | defaults become the collective debt of the membership, serviced by member's fees in an account separate to the Administration account | The program records only internal-currency fees, credited to Administration Account #1. National-currency fees — joining and annual — are outside this program and recorded separately. Account #2 and Membership Fund #3 are deferred | ✅ **national-currency side outside the program; internal fees to Account #1** |
| 13 | the Trustee may request that a member make up their commitment, and the request may be made public | The trustee-request flag on the payment; only a trustee may set it; it is shown on the payment and the member's statement, and the change is audited | ✅ |

### 4.1 The remaining gaps

Clause 8 is the only remaining item, and its implementation is deferred until
it is needed. Clauses 9 and 13 are built, clause 11 is settled, and clause 12
is satisfied outside the program for national-currency fees; internal fees go
to Administration Account #1.

- **Clause 8** — the annual tax statement, PDF and CSV, is planned; its format
  is recorded in [`08`](08-planned.md).

---

## 5. The new set of clauses — a draft

The complete Agreement as it would be issued, with clause 6 amended. This is
the version members would sign; §1 is what they signed before.

**This is a draft for the community to adopt.** It is not yet in force.

> **Mutual Credit System**
> **Account Holder's Agreement**
>
> *As amended, 12 November 2026*
>
> 1. The LETS System provides members with an information exchange that supports trading, records transactions and keeps accounts as members request.
>
> 2. Members shall be willing to trade using the internal currency for items they have listed in the Noticeboard.
>
> 3. Units of the internal currency can only be transferred from one member's account to another's by the member making payment, or by the Administration applying service charges.
>
> 4. The Administration of the system will not create the internal currency, and will commit to maintaining a balance of zero in the system as a whole.
>
> 5. The Trustee may decline to record or may rescind a transaction that is considered inappropriate, or detrimental to the integrity or reputation of the system.
>
> 6. One Unit of internal currency is considered to represent the nearest equivalent of one National Unit of currency, for the convenience of pricing only. The internal currency is not convertible into national currency and is not redeemable. The System has no obligation to exchange internal currency for national currency at any rate or in any circumstances, and no member acquires any right to national currency in respect of any balance. Where the Administration charges a member in national currency, that charge is made in respect of the System's own costs and creates no entitlement to internal currency.
>
> 7. Any account holder may know the trading number, balance and turnover of another account holder at any time.
>
> 8. Members are responsible for recording their internal currency income for tax purposes.
>
> 9. The LETS System is not responsible for the quality of goods or services listed and exchanged by members.
>
> 10. The Administration is authorized to levy charges on member's accounts in the internal currency at rates assessed by the Trustee in liaison with the Member's Board.
>
> 11. At termination or dormancy of a membership, the member is responsible for returning their balance to zero, if they have a negative account balance.
>
> 12. Account defaults will become the collective debt of the LETS membership, and serviced by member's fees in an account separate to the Administration account.
>
> 13. The Trustee may request on behalf of the membership that the member make up their commitment to the community and the request may be made public.
>
> ---
>
> **Member**
>
> Name:　　　　　　　　　Member number:
>
> Signature:
>
> Date:
>
> **For and on behalf of the Community**
>
> Name:
>
> Signature:
>
> Date:

### 5.1 Where this draft lives

The same wording is held in three places, and they are checked against each
other by `tests/unit/test_agreement_docs.py`:

| Copy | Purpose |
|---|---|
| `templates/agreements/account_holders_agreement.html` | **Authoritative.** The printable PDF is generated from this. |
| `docs/agreements/account-holders-agreement.md` | Plain text, for reading and diffing. |
| §5 above | This draft, so a reader sees the whole new set in one place. |

When the clauses change, change the template first and run the test; it will
tell you if the other two have fallen behind.
