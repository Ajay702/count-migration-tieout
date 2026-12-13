"""Canonical ledger model shared by every adapter and stage.

Amounts are integer cents (debit positive, credit negative) so every
comparison is exact. A ledger is a plain list of Entry objects.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal


def to_cents(text: str | float | int | None) -> int:
    if text in (None, ""):
        return 0
    return int((Decimal(str(text)) * 100).to_integral_value())


def fmt(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    c = abs(cents)
    return f"{sign}{c // 100:,}.{c % 100:02d}"


def month(d: dt.date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


@dataclass
class Line:
    account: str          # account number in the chart this ledger uses
    cents: int            # debit > 0, credit < 0
    orig_account: str = ""  # source-chart account before mapping (for display)


@dataclass
class Entry:
    id: str
    date: dt.date
    lines: list[Line]
    memo: str = ""
    ref: str = ""
    seq: int = 0          # creation order in its system
    meta: dict = field(default_factory=dict)

    _vec: dict | None = field(default=None, repr=False, compare=False)

    def vec(self) -> dict[str, int]:
        """Lines collapsed per account; splits and merges of lines vanish here."""
        if self._vec is None:
            v: dict[str, int] = {}
            for ln in self.lines:
                v[ln.account] = v.get(ln.account, 0) + ln.cents
            self._vec = {a: c for a, c in v.items() if c != 0}
        return self._vec

    def vkey(self) -> tuple:
        return tuple(sorted(self.vec().items()))

    def size(self) -> int:
        return sum(c for c in self.vec().values() if c > 0)

    def month(self) -> str:
        return month(self.date)

    def balanced(self) -> bool:
        return sum(ln.cents for ln in self.lines) == 0

    def norm_memo(self) -> str:
        return " ".join(self.memo.lower().split())


def vec_add(a: dict, b: dict, k: int = 1) -> dict:
    out = dict(a)
    for acct, c in b.items():
        out[acct] = out.get(acct, 0) + k * c
    return {x: y for x, y in out.items() if y != 0}


def effects(entry: Entry, sign: int = 1) -> dict[tuple[str, str], int]:
    """(account, month) -> cents contributed by one entry."""
    m = entry.month()
    return {(a, m): sign * c for a, c in entry.vec().items()}
