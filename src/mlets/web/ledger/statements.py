"""The Statement of Account and the account certificate.

One builder feeds the screen, the CSV and the PDF, so the three cannot
disagree. The layout follows the administrator's example at
``docs/design/statement-of-account-example.html`` with the three decided
differences: no credit/debit limits, the member's town/region in place of a
sub-area, and no separate Levy column.

The statement is a view of the ledger, not a stored document: it is derived
from the postings every time it is asked for.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date

from mlets.web.core.db import query_all, query_one

#: The correction notice on the statement. It is policy, not a contract term.
CORRECTION_NOTICE = (
    "Please examine this statement at once. If no error is reported within "
    "30 days after receipt, the statement will be considered correct."
)


@dataclass(frozen=True)
class StatementLine:
    date: date
    account_label: str
    description: str
    kind: str
    amount_minor: int
    balance_minor: int
    trustee_requested: bool = False


@dataclass(frozen=True)
class Statement:
    community: dict
    membership: object
    member: object
    period: object | None
    rows: tuple[StatementLine, ...]
    opening_minor: int
    closing_minor: int
    period_credit_minor: int
    period_debit_minor: int
    lifetime_credit_minor: int
    lifetime_debit_minor: int
    transaction_count: int
    as_of: date
    notes: dict = field(default_factory=dict)

    @property
    def title(self) -> str:
        if self.period is not None:
            return f"Statement of Account — {self.period.label}"
        return "Statement of Account — to date"

    @property
    def account_label(self) -> str:
        return f"{self.membership.member_number} — {self.member.full_name}"

    @property
    def closing_is_credit(self) -> bool:
        return self.closing_minor > 0


def build_statement(community: dict, membership, period=None) -> Statement:
    """Build the statement for one membership, for a period or to date."""
    account_id = str(membership.account)
    if period is not None:
        opening = _sum_before(account_id, period.opens_on)
        rows = _rows_between(account_id, period.opens_on, period.closes_on)
        as_of = period.closes_on
    else:
        opening = 0
        rows = _rows_between(account_id, None, None)
        as_of = date.today()

    lines: list[StatementLine] = []
    running = opening
    for row in rows:
        running += row["amount_minor"]
        lines.append(
            StatementLine(
                date=row["value_date"],
                account_label=row["account_label"],
                description=row["description"],
                kind=row["kind"],
                amount_minor=row["amount_minor"],
                balance_minor=running,
                trustee_requested=row["trustee_requested"],
            )
        )

    period_credit = sum(line.amount_minor for line in lines if line.amount_minor > 0)
    period_debit = sum(-line.amount_minor for line in lines if line.amount_minor < 0)
    lifetime = query_one(
        """
        SELECT COALESCE(SUM(amount_minor) FILTER (WHERE amount_minor > 0), 0)::bigint
                 AS credit,
               COALESCE(SUM(-amount_minor) FILTER (WHERE amount_minor < 0), 0)::bigint
                 AS debit,
               COUNT(*)::integer AS postings
          FROM payment_line
         WHERE account_id = %s
        """,
        [account_id],
    ) or {"credit": 0, "debit": 0, "postings": 0}

    notes = {
        "unit_name": community["unit_name"],
        "town": community["town"] or "",
        "region": community["region"] or "",
        "fee": _fee_description(community),
    }
    return Statement(
        community=community,
        membership=membership,
        member=membership.member,
        period=period,
        rows=tuple(lines),
        opening_minor=opening,
        closing_minor=running,
        period_credit_minor=period_credit,
        period_debit_minor=period_debit,
        lifetime_credit_minor=lifetime["credit"],
        lifetime_debit_minor=lifetime["debit"],
        transaction_count=lifetime["postings"],
        as_of=as_of,
        notes=notes,
    )


def _sum_before(account_id: str, start: date) -> int:
    row = query_one(
        """
        SELECT COALESCE(SUM(pl.amount_minor), 0)::bigint AS total
          FROM payment_line pl
          JOIN payment p ON p.id = pl.payment_id
         WHERE pl.account_id = %s AND p.value_date < %s
        """,
        [account_id, start],
    )
    return int(row["total"]) if row else 0


def _rows_between(account_id: str, start: date | None, end: date | None) -> list[dict]:
    clauses = ["pl.account_id = %s"]
    params: list[object] = [account_id]
    if start is not None:
        clauses.append("p.value_date >= %s")
        params.append(start)
    if end is not None:
        clauses.append("p.value_date <= %s")
        params.append(end)
    rows = query_all(
        f"""
        SELECT p.id AS payment_id, p.value_date, p.description, p.kind,
               p.trustee_requested, pl.amount_minor
          FROM payment_line pl
          JOIN payment p ON p.id = pl.payment_id
         WHERE {' AND '.join(clauses)}
         ORDER BY p.value_date, p.created_at, p.id, pl.amount_minor
        """,
        params,
    )
    if rows:
        labels = _counterparty_labels([row["payment_id"] for row in rows], account_id)
        for row in rows:
            row["account_label"] = labels.get(row["payment_id"], "Administration")
    return rows


def _counterparty_labels(payment_ids: list, own_account: str) -> dict:
    """The other party's "number — name" for each payment."""
    rows = query_all(
        """
        SELECT pl.payment_id, a.name, a.kind,
               ms.member_number,
               m.first_name, m.last_name
          FROM payment_line pl
          JOIN ledger_account a ON a.id = pl.account_id
          LEFT JOIN membership ms ON ms.id = a.membership_id
          LEFT JOIN member m ON m.id = ms.member_id
         WHERE pl.payment_id = ANY(%s)
           AND pl.account_id <> %s
         ORDER BY pl.payment_id, pl.amount_minor DESC
        """,
        [payment_ids, own_account],
    )
    labels: dict = {}
    for row in rows:
        if row["payment_id"] in labels:
            continue
        if row["kind"] == "member" and row["member_number"]:
            name = " ".join(
                part for part in (row["first_name"], row["last_name"]) if part
            ).strip()
            labels[row["payment_id"]] = (
                f"{row['member_number']} — {name}" if name else row["member_number"]
            )
        else:
            labels[row["payment_id"]] = row["name"]
    return labels


def _fee_description(community: dict) -> str:
    kind = community.get("transaction_fee_kind") or "none"
    if kind == "percent":
        return f"{community.get('transaction_fee_rate_bps', 0) / 100:.2f}% of a payment"
    return "No transaction fee"


# ---------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------


def statement_csv(statement: Statement) -> str:
    """The same rows the screen and PDF show, as CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    community = statement.community

    writer.writerow([community["name"]])
    if community.get("contact_email"):
        writer.writerow([community["contact_email"]])
    if community.get("contact_phone"):
        writer.writerow([community["contact_phone"]])
    writer.writerow([])
    writer.writerow(["Statement of Account"])
    writer.writerow(["Account", statement.account_label])
    writer.writerow(["Period", statement.period.label if statement.period else "To date"])
    writer.writerow(["Prepared", statement.as_of.isoformat()])
    writer.writerow([])
    writer.writerow(["Brought forward", "", "", "", "", "", _amount(statement.opening_minor)])
    writer.writerow(
        ["#", "Date", "Account # - Name", "Description", "Credit", "Debit", "Balance"]
    )
    for index, line in enumerate(statement.rows, start=1):
        writer.writerow(
            [
                index,
                line.date.isoformat(),
                line.account_label,
                line.description,
                _amount(line.amount_minor) if line.amount_minor > 0 else "",
                _amount(-line.amount_minor) if line.amount_minor < 0 else "",
                _amount(line.balance_minor),
            ]
        )
    writer.writerow([])
    writer.writerow(
        [
            "Totals for the period",
            "",
            "",
            "",
            _amount(statement.period_credit_minor),
            _amount(statement.period_debit_minor),
            "",
        ]
    )
    writer.writerow(["Carried forward", "", "", "", "", "", _amount(statement.closing_minor)])
    writer.writerow([])
    writer.writerow(
        [
            "Lifetime totals",
            "",
            "",
            "",
            _amount(statement.lifetime_credit_minor),
            _amount(statement.lifetime_debit_minor),
            "",
        ]
    )
    writer.writerow(["Account balance", "", "", "", "", "", _amount(statement.closing_minor)])
    writer.writerow([])
    writer.writerow([CORRECTION_NOTICE])
    writer.writerow(["Unit", statement.notes["unit_name"]])
    writer.writerow(
        [
            "Town / region",
            ", ".join(
                part for part in (statement.notes["town"], statement.notes["region"]) if part
            ),
        ]
    )
    writer.writerow(["Transaction fee", statement.notes["fee"]])
    return buffer.getvalue()


def certificate_csv(community: dict, membership, balance_minor: int, turnover_minor: int,
                    postings: int, as_of: date) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    member = membership.member
    writer.writerow([community["name"]])
    writer.writerow(["Certificate of Account"])
    writer.writerow(["As at", as_of.isoformat()])
    writer.writerow([])
    writer.writerow(["Account holder", member.full_name])
    writer.writerow(["Trading number", membership.member_number])
    writer.writerow(["Balance", _amount(balance_minor)])
    writer.writerow(["Turnover", _amount(turnover_minor)])
    writer.writerow(["Postings", postings])
    writer.writerow(["Unit", community["unit_name"]])
    writer.writerow([])
    writer.writerow(
        [
            "This certifies the position of the account named above, as recorded "
            "in the community's ledger."
        ]
    )
    return buffer.getvalue()


def certificate_data(community: dict, membership) -> dict:
    summary = query_one(
        """
        SELECT COALESCE(balance_minor, 0)::bigint AS balance_minor,
               COALESCE(turnover_minor, 0)::bigint AS turnover_minor,
               transaction_count
          FROM account_balance WHERE membership_id = %s
        """,
        [membership.id],
    ) or {"balance_minor": 0, "turnover_minor": 0, "transaction_count": 0}
    return {
        "community": community,
        "membership": membership,
        "member": membership.member,
        "balance_minor": summary["balance_minor"],
        "turnover_minor": summary["turnover_minor"],
        "transaction_count": summary["transaction_count"],
        "as_of": date.today(),
        "unit_name": community["unit_name"],
    }


def _amount(minor: int) -> str:
    sign = "-" if minor < 0 else ""
    digits = str(abs(int(minor))).rjust(3, "0")
    return f"{sign}{digits[:-2]}.{digits[-2:]}"
