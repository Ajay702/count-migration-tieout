"""COUNT Partner API adapter, offline only.

Shapes follow the public reference at developers.getcount.com:
  GET /partners/journal-entries      -> journal lines: id, journalLinkUuid,
      date, descriptionEntry, descriptionLine, refNumber, amountDebit,
      amountCredit (decimal strings or null), accountUuid, account{...}, createdAt
  GET /partners/chart-of-accounts?includeBalances=true -> accounts: id, name,
      accountNumber, type, status, systemBalance
The list envelope is not documented on the public page; we assume
{"data": [...], "hasMore": bool, "nextUpdatedSince": str} and read either a
bare list or that envelope. No network calls are made anywhere.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import OrderedDict

from .model import Entry, Line, to_cents, fmt
from .mapping import TARGET_CHART


def _money(c: int) -> str:
    return f"{c / 100:.2f}" if c % 100 else f"{c // 100}.00"


def account_uuid(number: str) -> str:
    # stable fake UUID per account number, so fixtures are readable
    return f"00000000-0000-4000-8000-{int(number):012d}"


def coa_payload(entries: list[Entry]) -> list[dict]:
    bal: dict[str, int] = {}
    for e in entries:
        for a, c in e.vec().items():
            bal[a] = bal.get(a, 0) + c
    out = []
    for num, (nm, typ) in TARGET_CHART.items():
        out.append({"id": account_uuid(num), "name": nm, "accountNumber": num, "type": typ,
                    "status": "active", "currency": "EUR",
                    "systemBalance": _money(bal.get(num, 0)) if bal.get(num, 0) >= 0
                    else "-" + _money(-bal.get(num, 0))})
    return out


def journal_lines_payload(entries: list[Entry], created_base: dt.datetime) -> list[dict]:
    rows = []
    for e in entries:
        created = (created_base + dt.timedelta(seconds=e.seq)).isoformat() + "Z"
        for i, ln in enumerate(e.lines):
            rows.append({
                "id": e.meta.get("line_ids", [None] * len(e.lines))[i] or f"{e.id}-{i}",
                "journalLinkUuid": e.id,
                "date": e.date.isoformat(),
                "descriptionEntry": e.memo,
                "descriptionLine": None,
                "refNumber": e.ref or None,
                "amountDebit": _money(ln.cents) if ln.cents > 0 else None,
                "amountCredit": _money(-ln.cents) if ln.cents < 0 else None,
                "accountUuid": account_uuid(ln.account),
                "account": {"id": account_uuid(ln.account), "accountNumber": ln.account,
                            "name": TARGET_CHART.get(ln.account, (ln.account,))[0]},
                "createdAt": created,
                "updatedAt": created,
            })
    return rows


def _rows(payload) -> list[dict]:
    if isinstance(payload, dict):
        return payload.get("data") or payload.get("results") or []
    return payload


def parse_coa(payload) -> dict[str, dict]:
    """accountUuid -> {number, name, type, systemBalance(cents)}"""
    out = {}
    for a in _rows(payload):
        out[a["id"]] = {"number": a["accountNumber"], "name": a["name"], "type": a["type"],
                        "systemBalance": to_cents(a.get("systemBalance"))}
    return out


def parse_journal_lines(pages, coa: dict[str, dict]) -> list[Entry]:
    """Group journal lines into postings by journalLinkUuid. Voided postings
    are skipped. Account numbers come from the COA (accountUuid lookup)."""
    groups: "OrderedDict[str, Entry]" = OrderedDict()
    # accept: one envelope, a bare list of rows, or a list of envelopes (pages)
    if isinstance(pages, list) and pages and isinstance(pages[0], dict) and "data" in pages[0]:
        page_list = pages
    else:
        page_list = [pages]
    for page in page_list:
        for r in _rows(page):
            if r.get("voidState") in ("voided", "VOIDED"):
                continue
            key = r["journalLinkUuid"]
            e = groups.get(key)
            if e is None:
                e = Entry(id=key, date=dt.date.fromisoformat(r["date"][:10]), lines=[],
                          memo=r.get("descriptionEntry") or "", ref=r.get("refNumber") or "",
                          seq=len(groups), meta={"createdAt": r.get("createdAt")})
                groups[key] = e
            num = coa[r["accountUuid"]]["number"] if r["accountUuid"] in coa else r["account"]["accountNumber"]
            c = to_cents(r.get("amountDebit")) - to_cents(r.get("amountCredit"))
            e.lines.append(Line(num, c, num))
    return list(groups.values())


def balance_check(entries: list[Entry], coa: dict[str, dict]) -> list[dict]:
    """Compare COA systemBalance with the sum of journal lines per account.
    A mismatch means the journal pull is incomplete (paging, voids, filters)."""
    sums: dict[str, int] = {}
    for e in entries:
        for a, c in e.vec().items():
            sums[a] = sums.get(a, 0) + c
    out = []
    for acc in coa.values():
        s = sums.get(acc["number"], 0)
        if s != acc["systemBalance"]:
            out.append({"account": acc["number"], "journals": fmt(s), "systemBalance": fmt(acc["systemBalance"])})
    return out


def load_fixture_dir(path: str) -> tuple[list[Entry], dict[str, dict]]:
    with open(f"{path}/chart-of-accounts.json") as f:
        coa = parse_coa(json.load(f))
    with open(f"{path}/journal-entries.json") as f:
        pages = json.load(f)
    return parse_journal_lines(pages, coa), coa
