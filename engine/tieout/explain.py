"""Typed explanations.

classify_pair() decides what relation, if any, links a source entry and a
migrated entry. It is used twice: to decide which candidate edges may enter
the assignment at all (so a missing entry can never be "paired" with an
unrelated leftover), and to type the finding once the pair is chosen.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import Entry, fmt, effects
from .mapping import label, OBE

ROUND_TOL = 5      # cents per account: rounding / FX drift
MAX_DAYS = 45      # beyond this a re-dated entry is not the same entry

BENIGN = {"benign_date", "consolidated"}


def swaps(cents: int) -> set[int]:
    s = str(abs(cents))
    out = set()
    for i in range(len(s) - 1):
        if s[i] != s[i + 1]:
            out.add(int(s[:i] + s[i + 1] + s[i] + s[i + 2:]))
    return out


def classify_pair(s: Entry, t: Entry) -> tuple[str, dict] | None:
    days = abs((t.date - s.date).days)
    if days > MAX_DAYS:
        return None
    vs, vt = s.vec(), t.vec()
    same_month = s.month() == t.month()
    if vs == vt:
        if same_month:
            return ("benign_date", {})
        return ("period_shift", {"from": s.date.isoformat(), "to": t.date.isoformat()})
    if not same_month:
        return None  # one fault per pair; compound faults stay missing + extra
    if len(vs) == len(vt) and all(vt.get(a) == -c for a, c in vs.items()):
        return ("sign_flip", {})
    if set(vs) != set(vt) and sorted(vs.values()) == sorted(vt.values()):
        gone = {a: c for a, c in vs.items() if vt.get(a) != c}
        new = {a: c for a, c in vt.items() if vs.get(a) != c}
        moves = []
        for a, c in gone.items():
            b = next((x for x, y in new.items() if y == c and x not in [m[1] for m in moves]), None)
            moves.append((a, b, c))
        return ("wrong_account", {"moves": moves})
    if set(vs) == set(vt):
        diffs = {a: vt[a] - vs[a] for a in vs if vt[a] != vs[a]}
        if diffs and all(abs(d) <= ROUND_TOL for d in diffs.values()):
            return ("rounding", {"diffs": diffs})
        if diffs and all(d % 9 == 0 for d in diffs.values()):
            hit = [a for a in diffs if abs(vt[a]) in swaps(vs[a]) and (vt[a] > 0) == (vs[a] > 0)]
            if hit:
                return ("transposition", {"account": hit[0], "from": vs[hit[0]], "to": vt[hit[0]],
                                          "diffs": diffs})
    return None


@dataclass
class Finding:
    id: str
    type: str
    source_ids: list[str]
    target_ids: list[str]
    cells: dict          # (acct, month) -> cents (target - source)
    detail: dict = field(default_factory=dict)
    explanation: str = ""
    correction: list = field(default_factory=list)   # list of journal dicts
    status: str = "open"

    @property
    def amount(self) -> int:
        return sum(abs(c) for c in self.cells.values())


def finding_id(ftype: str, s_ids: list[str], t_ids: list[str]) -> str:
    import hashlib
    h = hashlib.sha1(f"{ftype}|{','.join(sorted(s_ids))}|{','.join(sorted(t_ids))}".encode()).hexdigest()
    return h[:10]


def cells_delta(src: list[Entry], tgt: list[Entry]) -> dict:
    out: dict = {}
    for e in tgt:
        for k, c in effects(e).items():
            out[k] = out.get(k, 0) + c
    for e in src:
        for k, c in effects(e).items():
            out[k] = out.get(k, 0) - c
    return {k: c for k, c in out.items() if c}


def describe(ftype: str, s: Entry | None, t: Entry | None, detail: dict) -> str:
    def amt(e):
        return fmt(e.size())
    if ftype == "missing":
        return f"Source entry {s.ref or s.id} ({s.date}, {s.memo}, {amt(s)}) has no counterpart in COUNT."
    if ftype == "duplicate":
        return (f"Posted twice in COUNT: this entry repeats the one migrated from "
                f"{s.ref or s.id} ({s.date}, {s.memo}, {amt(s)}).")
    if ftype == "extra":
        return f"COUNT entry ({t.date}, {t.memo or 'no memo'}, {amt(t)}) has no source entry."
    if ftype == "ob_plug":
        acct = next(a for a in t.vec() if a != OBE)
        return (f"Plug of {amt(t)} between {label(acct)} and {label(OBE)} on {t.date}. "
                f"Nothing in the source books supports it.")
    if ftype == "period_shift":
        fy = " Crosses the fiscal year, so retained earnings move too." if s.date.year != t.date.year else ""
        return f"{s.ref or s.id} ({s.memo}) dated {s.date} in the source, {t.date} in COUNT.{fy}"
    if ftype == "sign_flip":
        return f"{s.ref or s.id} ({s.memo}, {amt(s)}) migrated with debits and credits swapped."
    if ftype == "wrong_account":
        parts = [f"{fmt(abs(c))} went to {label(b)} instead of {label(a)}" for a, b, c in detail["moves"]]
        return f"{s.ref or s.id} ({s.memo}): " + "; ".join(parts) + "."
    if ftype == "transposition":
        a = detail["account"]
        return (f"{s.ref or s.id} ({s.memo}): {label(a)} {fmt(abs(detail['from']))} became "
                f"{fmt(abs(detail['to']))}. Digits swapped; the difference is divisible by 9.")
    if ftype == "rounding":
        tot = sum(abs(d) for d in detail["diffs"].values()) // 2 or 1
        return f"{s.ref or s.id} ({s.memo}): tax and total re-rounded, off by {tot} cent{'s' if tot != 1 else ''}."
    return ftype
