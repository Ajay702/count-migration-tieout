"""Source-side adapters: the DIB general ledger CSV and a QuickBooks Online
"Journal" report CSV export. Both produce canonical Entry lists in the
source chart; map_ledger() moves them onto the target chart.
"""
from __future__ import annotations

import csv
import datetime as dt
from collections import OrderedDict

from .model import Entry, Line, to_cents
from .mapping import SOURCE_TO_TARGET


def load_dib(path: str) -> list[Entry]:
    """DIB columns: posting_id;document_date;posting_date;...;gl_account;
    gl_account_name;amount;cd_flag;user;tax_rate;ref_id;text;..."""
    entries: "OrderedDict[str, Entry]" = OrderedDict()
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            pid = row["posting_id"]
            e = entries.get(pid)
            if e is None:
                e = Entry(
                    id=pid,
                    date=dt.date.fromisoformat(row["posting_date"]),
                    lines=[],
                    memo=row["text"],
                    ref=pid.upper().replace("_", "-"),  # stands in for the QBO "Num"
                    seq=len(entries),
                    meta={"user": row["user"], "entered": row["entered_date"]},
                )
                entries[pid] = e
            c = to_cents(row["amount"])
            e.lines.append(Line(row["gl_account"], c if row["cd_flag"] == "D" else -c,
                                row["gl_account"]))
    return list(entries.values())


def load_qbo_journal_csv(path: str) -> list[Entry]:
    """QBO Reports > Journal, exported to CSV. Columns used: Date, Transaction
    Type, Num, Name, Memo/Description, Account, Debit, Credit. A transaction
    starts on a row with a Date; following rows without a Date belong to it.
    Account cells look like "1600 Trade payables" (number first)."""
    out: list[Entry] = []
    cur: Entry | None = None
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header_idx = next(i for i, r in enumerate(rows) if "Account" in r and "Debit" in r)
    hdr = [h.strip() for h in rows[header_idx]]
    col = {h: i for i, h in enumerate(hdr)}
    for r in rows[header_idx + 1:]:
        if not any(x.strip() for x in r):
            continue
        get = lambda k: r[col[k]].strip() if k in col and col[k] < len(r) else ""
        if get("Account") == "":
            continue  # transaction total / blank row
        date_s = get("Date")
        if date_s:
            m, d, y = (int(x) for x in date_s.split("/"))
            cur = Entry(id=f"{get('Transaction Type')}:{get('Num') or len(out)}",
                        date=dt.date(y, m, d), lines=[], memo=get("Memo/Description"),
                        ref=get("Num"), seq=len(out))
            out.append(cur)
        if cur is None:
            continue
        acct = get("Account").split(" ")[0]
        c = to_cents(get("Debit").replace(",", "")) - to_cents(get("Credit").replace(",", ""))
        cur.lines.append(Line(acct, c, acct))
    return out


def map_ledger(entries: list[Entry], mapping: dict[str, str] = SOURCE_TO_TARGET) -> list[Entry]:
    """Copy of the source ledger expressed in the target chart."""
    out = []
    for e in entries:
        out.append(Entry(e.id, e.date,
                         [Line(mapping[ln.account], ln.cents, ln.orig_account or ln.account)
                          for ln in e.lines],
                         e.memo, e.ref, e.seq, e.meta))
    return out
