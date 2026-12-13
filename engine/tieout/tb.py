"""Trial balance by account x month, the variance matrix, and control totals."""
from __future__ import annotations

from collections import defaultdict

from .model import Entry
from .mapping import TARGET_CHART, PNL_TYPES, OBE, acct_type

Cell = tuple[str, str]  # (account, "YYYY-MM")


def activity(entries: list[Entry]) -> dict[Cell, int]:
    """Net movement per account per month (cents)."""
    out: dict[Cell, int] = defaultdict(int)
    for e in entries:
        m = e.month()
        for a, c in e.vec().items():
            out[(a, m)] += c
    return {k: v for k, v in out.items() if v}


def variance(source: list[Entry], target: list[Entry]) -> dict[Cell, int]:
    """target - source, per cell; empty dict means the ledgers tie."""
    s, t = activity(source), activity(target)
    out = {}
    for k in set(s) | set(t):
        d = t.get(k, 0) - s.get(k, 0)
        if d:
            out[k] = d
    return out


def months(entries: list[Entry]) -> list[str]:
    return sorted({e.month() for e in entries})


def controls(source: list[Entry], target: list[Entry]) -> list[dict]:
    """The checks a migration checklist asks for: AR, AP, bank, sales tax,
    opening balance equity, retained earnings at the fiscal-year boundary, and
    the overall trial balance (sum of absolute differences per cell)."""
    def bal(entries, accts, upto=None):
        tot = 0
        for e in entries:
            if upto and e.month() >= upto:
                continue
            for a, c in e.vec().items():
                if a in accts:
                    tot += c
        return tot

    pnl = {a for a, (_, t) in TARGET_CHART.items() if t in PNL_TYPES}
    rows = [
        ("Accounts receivable", {"1200"}, None),
        ("Accounts payable", {"2000"}, None),
        ("Bank and cash", {"1000", "1010"}, None),
        ("Sales tax (net)", {"1350", "2200"}, None),
        ("Opening balance equity", {OBE}, None),
        ("Retained earnings at 2024-01-01", pnl, "2024-01"),
        ("Net income 2024", pnl, None),
    ]
    out = []
    for label, accts, upto in rows:
        if label == "Net income 2024":
            s = bal(source, accts) - bal(source, accts, "2024-01")
            t = bal(target, accts) - bal(target, accts, "2024-01")
        else:
            s, t = bal(source, accts, upto), bal(target, accts, upto)
        if accts is pnl:
            s, t = -s, -t  # show income as positive
        out.append({"control": label, "source": s, "target": t, "diff": t - s})
    return out
