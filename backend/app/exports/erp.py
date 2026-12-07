import csv
import io
from collections.abc import Sequence

from app.db.models import Invoice


def _journal_lines_for_invoice(inv: Invoice) -> tuple[str, str, str, float]:
    amt = round(float(inv.total_amount), 2)
    is_ar = inv.direction.lower() == "receivable"
    offset_acct = "1200 Accounts Receivable" if is_ar else "2000 Accounts Payable"
    gl_acct = inv.gl_account or ("4000 Revenue" if is_ar else "5000 Operating Expense")
    return offset_acct, gl_acct, ("receivable" if is_ar else "payable"), amt


def build_quickbooks_iif(invoices: Sequence[Invoice]) -> str:
    """Build balanced QuickBooks Desktop IIF (`!TRNS`/`!SPL`/`!ENDTRNS`) journal entries."""
    lines = [
        "!TRNS\tTRNSID\tTRNSTYPE\tDATE\tACCNT\tNAME\tAMOUNT\tMEMO",
        "!SPL\tSPLID\tTRNSTYPE\tDATE\tACCNT\tNAME\tAMOUNT\tMEMO",
        "!ENDTRNS",
    ]
    for idx, inv in enumerate(invoices, start=1):
        amt = round(float(inv.total_amount), 2)
        if amt <= 0:
            continue
        offset_acct, gl_acct, direction, amt = _journal_lines_for_invoice(inv)
        dt = inv.issue_date.strftime("%m/%d/%Y")
        memo = f"Invoice {inv.invoice_number} ({inv.match_status})".replace("\t", " ")
        name = inv.counterparty_name.replace("\t", " ")
        # In QuickBooks IIF general journals, debits are positive and credits are negative.
        if direction == "payable":
            trns_amt = f"{-amt:.2f}"
            spl_amt = f"{amt:.2f}"
            trns_acct = offset_acct
            spl_acct = gl_acct
        else:
            trns_amt = f"{amt:.2f}"
            spl_amt = f"{-amt:.2f}"
            trns_acct = offset_acct
            spl_acct = gl_acct

        lines.append(
            f"TRNS\tJE-{idx}\tGENERAL JOURNAL\t{dt}\t{trns_acct}\t{name}\t{trns_amt}\t{memo}"
        )
        lines.append(
            f"SPL\tJE-{idx}S\tGENERAL JOURNAL\t{dt}\t{spl_acct}\t{name}\t{spl_amt}\t{memo}"
        )
        lines.append("ENDTRNS")
    return "\n".join(lines) + "\n"


def build_quickbooks_journal_csv(invoices: Sequence[Invoice]) -> str:
    """Build balanced QuickBooks Online multi-line journal CSV export."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["JournalNo", "JournalDate", "AccountName", "Debits", "Credits", "Description", "Name"]
    )
    for inv in invoices:
        offset_acct, gl_acct, direction, amt = _journal_lines_for_invoice(inv)
        if amt <= 0:
            continue
        dt = inv.issue_date.isoformat()
        jno = f"JE-{inv.invoice_number}"
        desc = f"Invoice {inv.invoice_number} ({inv.match_status})"
        if direction == "payable":
            writer.writerow([jno, dt, gl_acct, f"{amt:.2f}", "", desc, inv.counterparty_name])
            writer.writerow([jno, dt, offset_acct, "", f"{amt:.2f}", desc, inv.counterparty_name])
        else:
            writer.writerow([jno, dt, offset_acct, f"{amt:.2f}", "", desc, inv.counterparty_name])
            writer.writerow([jno, dt, gl_acct, "", f"{amt:.2f}", desc, inv.counterparty_name])
    return buf.getvalue()


def build_netsuite_journal_csv(
    invoices: Sequence[Invoice], *, subsidiary: str = "HQ"
) -> str:
    """Build balanced NetSuite Journal Entry CSV import payload."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "External ID",
            "Date",
            "Subsidiary",
            "Currency",
            "Account",
            "Debit",
            "Credit",
            "Memo",
            "Entity",
        ]
    )
    for inv in invoices:
        offset_acct, gl_acct, direction, amt = _journal_lines_for_invoice(inv)
        if amt <= 0:
            continue
        ext_id = f"NS-JE-{inv.invoice_number}"
        dt = inv.issue_date.isoformat()
        memo = f"Auto-reconciled {direction} {inv.invoice_number}"
        curr = inv.currency.upper()
        if direction == "payable":
            writer.writerow(
                [
                    ext_id,
                    dt,
                    subsidiary,
                    curr,
                    gl_acct,
                    f"{amt:.2f}",
                    "",
                    memo,
                    inv.counterparty_name,
                ]
            )
            writer.writerow(
                [
                    ext_id,
                    dt,
                    subsidiary,
                    curr,
                    offset_acct,
                    "",
                    f"{amt:.2f}",
                    memo,
                    inv.counterparty_name,
                ]
            )
        else:
            writer.writerow(
                [
                    ext_id,
                    dt,
                    subsidiary,
                    curr,
                    offset_acct,
                    f"{amt:.2f}",
                    "",
                    memo,
                    inv.counterparty_name,
                ]
            )
            writer.writerow(
                [
                    ext_id,
                    dt,
                    subsidiary,
                    curr,
                    gl_acct,
                    "",
                    f"{amt:.2f}",
                    memo,
                    inv.counterparty_name,
                ]
            )
    return buf.getvalue()
