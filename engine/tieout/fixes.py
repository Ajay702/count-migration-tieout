"""Correcting journals.

One rule covers every finding type: post what the source says, reverse what
COUNT holds, each on its own date. For a period shift that gives a reversal
in the wrong month and a re-post in the right one; for a duplicate, a single
reversal; for a sign flip, twice the source entry. Each journal balances
because each side is made of balanced entries dated together.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from .model import Entry, Line, fmt
from .mapping import label

FIX_PREFIX = "TIEOUT-FIX:"

MEMO = {
    "missing": "Post entry missing from migration",
    "duplicate": "Reverse duplicate posting",
    "wrong_account": "Reclass to the mapped account",
    "sign_flip": "Correct reversed debit/credit",
    "transposition": "Correct transposed amount",
    "period_shift": "Move entry to its source period",
    "rounding": "Rounding adjustment to source amounts",
    "ob_plug": "Reverse unsupported opening balance plug",
    "extra": "Reverse entry with no source support",
}


def correction_for(f, src: list[Entry], tgt: list[Entry]) -> list[dict]:
    by_date: dict[dt.date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for s in src:
        for a, c in s.vec().items():
            by_date[s.date][a] += c
    for t in tgt:
        for a, c in t.vec().items():
            by_date[t.date][a] -= c
    out = []
    for d in sorted(by_date):
        lines = [(a, c) for a, c in sorted(by_date[d].items()) if c]
        if not lines:
            continue
        assert sum(c for _, c in lines) == 0, "correction must balance"
        out.append({
            "date": d.isoformat(),
            "refNumber": FIX_PREFIX + f.id,
            "descriptionEntry": MEMO[f.type],
            "lines": [{"account": a, "accountName": label(a),
                       "amountDebit": fmt(c) if c > 0 else None,
                       "amountCredit": fmt(-c) if c < 0 else None, "cents": c}
                      for a, c in sorted(lines, key=lambda x: -x[1])],
        })
    return out


def apply_corrections(tgt: list[Entry], findings) -> list[Entry]:
    """Returns a new target ledger with the correcting journals appended.
    Findings that already have a posted fix are skipped (idempotent)."""
    posted = {t.ref for t in tgt if t.ref.startswith(FIX_PREFIX)}
    out = list(tgt)
    seq = max((t.seq for t in tgt), default=0) + 1
    for f in findings:
        for k, j in enumerate(f.correction):
            if j["refNumber"] in posted and k == 0:
                break
            out.append(Entry(f"fix-{f.id}-{k}", dt.date.fromisoformat(j["date"]),
                             [Line(l["account"], l["cents"], l["account"]) for l in j["lines"]],
                             j["descriptionEntry"], j["refNumber"], seq))
            seq += 1
    return out
