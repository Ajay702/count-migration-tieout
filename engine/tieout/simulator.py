"""Seeded QuickBooks -> COUNT migration simulator.

Takes the source ledger (already in the target chart) and produces the ledger
a conversion would leave behind, plus labelled ground truth.

Benign conversion noise (present in clean runs too, must NOT be reported):
  new UUIDs, lines re-ordered, 3% of entries have a line re-split in two,
  40% lose their reference number, 5% have memos re-cased or truncated,
  2% are re-dated by 1-2 days inside the same month, and some same-day
  cash payments are consolidated into one batch entry (2-3 into 1).

Faults (labelled, ~25 per type, from public QBO/Xero migration checklists):
  missing, duplicate, wrong_account, sign_flip, transposition,
  period_shift (incl. across the fiscal-year cutover), rounding, ob_plug.
A few missing/duplicate pairs are placed so they cancel exactly in the
trial balance, which a TB diff cannot see.
"""
from __future__ import annotations

import calendar
import datetime as dt
import random
import uuid
from collections import defaultdict

from .model import Entry, Line, effects, vec_add
from .mapping import WRONG_SIBLING, OBE

FAULT_TYPES = ["missing", "duplicate", "wrong_account", "sign_flip",
               "transposition", "period_shift", "rounding", "ob_plug"]

FISCAL_CUTOVER = dt.date(2024, 1, 1)


def _uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _swap_candidates(cents: int) -> list[int]:
    s = str(abs(cents))
    out = []
    for i in range(len(s) - 1):
        if s[i] != s[i + 1]:
            t = s[:i] + s[i + 1] + s[i] + s[i + 2:]
            if t[0] != "0" and int(t) != abs(cents):
                out.append(int(t))
    return out


def _lines_from_vec(vec: dict[str, int], orig: dict[str, str]) -> list[Line]:
    return [Line(a, c, orig.get(a, a)) for a, c in vec.items()]


def _clone(e: Entry, vec: dict | None = None, date: dt.date | None = None) -> Entry:
    orig = {ln.account: ln.orig_account for ln in e.lines}
    lines = _lines_from_vec(vec, orig) if vec is not None else [Line(l.account, l.cents, l.orig_account) for l in e.lines]
    return Entry(e.id, date or e.date, lines, e.memo, e.ref, e.seq, dict(e.meta))


def simulate(src: list[Entry], seed: int, per_type: int = 25, cancel_pairs: int = 6,
             clean: bool = False):
    rng = random.Random(seed)
    used: set[str] = set()
    faults: list[dict] = []
    by_id = {e.id: e for e in src}
    plan: dict[str, tuple[str, dict]] = {}  # source id -> (fault type, params)

    def pick(pred, n):
        pool = [e for e in src if e.id not in used and pred(e)]
        chosen = rng.sample(pool, min(n, len(pool)))
        for e in chosen:
            used.add(e.id)
        return chosen

    extra_dups: list[str] = []
    if not clean:
        # cancelling pairs: same month, same collapsed vector, different dates
        groups = defaultdict(list)
        for e in src:
            groups[(e.month(), e.vkey())].append(e)
        cands = [g for g in groups.values() if len({x.date for x in g}) >= 2]
        rng.shuffle(cands)
        pairs = 0
        for g in cands:
            if pairs >= cancel_pairs:
                break
            a, b = rng.sample(g, 2)
            if a.date == b.date or a.id in used or b.id in used:
                continue
            used.update([a.id, b.id])
            plan[a.id] = ("missing", {"cancel_with": b.id})
            extra_dups.append(b.id)
            pairs += 1
        n_cancel = pairs

        for e in pick(lambda e: True, per_type - n_cancel):
            plan[e.id] = ("missing", {})
        for e in pick(lambda e: True, per_type - n_cancel):
            extra_dups.append(e.id)
        for e in pick(lambda e: any(a in WRONG_SIBLING and not set(WRONG_SIBLING[a]) & set(e.vec())
                                    for a in e.vec()), per_type):
            opts = [a for a in e.vec() if a in WRONG_SIBLING and not set(WRONG_SIBLING[a]) & set(e.vec())]
            a = rng.choice(opts)
            plan[e.id] = ("wrong_account", {"from": a, "to": rng.choice(WRONG_SIBLING[a])})
        for e in pick(lambda e: True, per_type):
            plan[e.id] = ("sign_flip", {})

        def transposable(e):
            v = e.vec()
            if len(v) == 2:
                return bool(_swap_candidates(max(v.values())))
            gross = max(v, key=lambda a: abs(v[a]))
            return any(_swap_candidates(c) for a, c in v.items() if a != gross)
        for e in pick(transposable, per_type):
            plan[e.id] = ("transposition", {})

        def near_month_end(e):
            last = calendar.monthrange(e.date.year, e.date.month)[1]
            return e.date.day >= last - 2 and not (e.date.year == 2024 and e.date.month == 12)
        n_fy = 5
        for e in pick(lambda e: near_month_end(e) and e.date.month == 12 and e.date.year == 2023, n_fy):
            plan[e.id] = ("period_shift", {})
        for e in pick(near_month_end, per_type - n_fy):
            plan[e.id] = ("period_shift", {})

        def roundable(e):
            v = e.vec()
            return len(v) == 3 and bool({"1350", "2200"} & set(v))
        for e in pick(roundable, per_type):
            plan[e.id] = ("rounding", {})

    # ---------------- build the migrated ledger ----------------
    target: list[Entry] = []
    benign = {"jitter": 0, "split": 0, "ref_dropped": 0, "memo_changed": 0, "consolidated": 0}
    src_to_tgt: dict[str, str] = {}

    # consolidation of same-day cash payments (benign)
    cash_groups = defaultdict(list)
    for e in src:
        if e.id not in used and set(e.vec()) == {"1000", "2000"}:
            cash_groups[e.date].append(e)
    consolidated: dict[str, list[Entry]] = {}
    for d in sorted(cash_groups):
        g = cash_groups[d]
        if len(g) >= 3 and rng.random() < 0.08:
            k = rng.choice([2, 3])
            members = rng.sample(g, k)
            for m in members:
                used.add(m.id)
            consolidated[members[0].id] = members
            for m in members[1:]:
                consolidated[m.id] = []  # folded into the first
    consolidations = []

    seq = 0

    def emit(e: Entry, src_ids: list[str]) -> Entry:
        nonlocal seq
        e.id = _uuid(rng)
        e.seq = seq
        seq += 1
        rng.shuffle(e.lines)
        target.append(e)
        for s in src_ids:
            src_to_tgt.setdefault(s, e.id)
        return e

    def benign_touch(t: Entry, allow_date: bool):
        if rng.random() < 0.40:
            t.ref = ""
            benign["ref_dropped"] += 1
        r = rng.random()
        if r < 0.03:
            t.memo = t.memo.upper()
            benign["memo_changed"] += 1
        elif r < 0.05:
            t.memo = t.memo[:24]
            benign["memo_changed"] += 1
        if allow_date and rng.random() < 0.02:
            delta = rng.choice([-2, -1, 1, 2])
            nd = t.date + dt.timedelta(days=delta)
            if nd.month == t.date.month:
                t.date = nd
                benign["jitter"] += 1
        if rng.random() < 0.03:
            big = max(t.lines, key=lambda l: abs(l.cents))
            if abs(big.cents) >= 2:
                part = int(big.cents * rng.uniform(0.2, 0.8)) or (1 if big.cents > 0 else -1)
                t.lines.remove(big)
                t.lines += [Line(big.account, part, big.orig_account),
                            Line(big.account, big.cents - part, big.orig_account)]
                benign["split"] += 1

    fault_no = 0

    def record(ftype, s_ids, t_ids, cells, detail):
        nonlocal fault_no
        fault_no += 1
        faults.append({"id": f"F{fault_no:03d}", "type": ftype, "source_ids": s_ids,
                       "target_ids": t_ids, "cells": {f"{a}|{m}": c for (a, m), c in cells.items() if c},
                       "detail": detail})

    for e in src:
        if e.id in consolidated:
            members = consolidated[e.id]
            if not members:
                continue
            v: dict = {}
            for m in members:
                v = vec_add(v, m.vec())
            t = _clone(members[0], v)
            t.memo = f"Cash payments batch {e.date.isoformat()}"
            t.ref = ""
            emit(t, [m.id for m in members])
            consolidations.append({"target_id": t.id, "source_ids": [m.id for m in members]})
            benign["consolidated"] += 1
            continue
        ftype, params = plan.get(e.id, (None, {}))
        if ftype == "missing":
            record("missing", [e.id], [], effects(e, -1),
                   {"cancels_with": params.get("cancel_with")} if params.get("cancel_with") else {})
            continue
        if ftype is None:
            t = _clone(e)
            benign_touch(t, allow_date=True)
            emit(t, [e.id])
            continue
        v = dict(e.vec())
        date = e.date
        detail = {}
        if ftype == "wrong_account":
            a, b = params["from"], params["to"]
            v[b] = v.pop(a)
            detail = {"from": a, "to": b}
        elif ftype == "sign_flip":
            v = {a: -c for a, c in v.items()}
        elif ftype == "transposition":
            if len(v) == 2:
                a = max(v, key=lambda x: v[x])
                new = rng.choice(_swap_candidates(v[a]))
                other = next(x for x in v if x != a)
                v[a], v[other] = new, -new
                detail = {"account": a}
            else:
                gross = max(v, key=lambda x: abs(v[x]))
                opts = [x for x in v if x != gross and _swap_candidates(v[x])]
                a = rng.choice(opts)
                sgn = 1 if v[a] > 0 else -1
                new = rng.choice(_swap_candidates(v[a])) * sgn
                v[gross] -= new - v[a]
                v[a] = new
                detail = {"account": a}
        elif ftype == "period_shift":
            first_next = (date.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
            date = first_next + dt.timedelta(days=rng.randint(0, 2))
            detail = {"from": e.date.isoformat(), "to": date.isoformat(),
                      "crosses_fiscal_year": e.date < FISCAL_CUTOVER <= date}
        elif ftype == "rounding":
            tax = next(a for a in v if a in ("1350", "2200"))
            gross = max(v, key=lambda x: abs(v[x]))
            k = rng.choice([1, 1, 2, 3]) * rng.choice([1, -1])
            v[tax] += k
            v[gross] -= k
            detail = {"cents": k}
        t = _clone(e, v, date)
        benign_touch(t, allow_date=False)
        emit(t, [e.id])
        record(ftype, [e.id], [t.id], _cells_delta(e, t), detail)

    # duplicates: a later re-import of an already migrated entry
    tgt_by_id = {t.id: t for t in target}
    for sid in extra_dups:
        orig_t = tgt_by_id[src_to_tgt[sid]]
        d = _clone(orig_t)
        d.lines = [Line(l.account, l.cents, l.orig_account) for l in orig_t.lines]
        emit(d, [])
        cancel = next((f["source_ids"][0] for f in faults
                       if f["type"] == "missing" and f["detail"].get("cancels_with") == sid), None)
        record("duplicate", [sid], [d.id], effects(d), {"cancels_with": cancel} if cancel else {})

    if not clean:
        for _ in range(per_type):
            acct = rng.choice(["1010", "1010", "1200", "2000", "1000"])
            amt = rng.randint(5_00, 4_000_00)
            sgn = 1 if acct in ("1010", "1000", "1200") else -1
            sgn *= rng.choice([1, -1])
            mth = rng.randint(1, 24)
            y, m = 2023 + (mth - 1) // 12, (mth - 1) % 12 + 1
            d = dt.date(y, m, calendar.monthrange(y, m)[1])
            p = Entry("", d, [Line(acct, sgn * amt, acct), Line(OBE, -sgn * amt, OBE)],
                      memo="Opening balance adjustment", ref="")
            emit(p, [])
            record("ob_plug", [], [p.id], effects(p), {"account": acct})

    truth = {"seed": seed, "clean": clean, "faults": faults, "consolidations": consolidations,
             "benign": benign, "n_source_entries": len(src), "n_target_entries": len(target),
             "src_to_tgt": src_to_tgt}
    return target, truth


def _cells_delta(s: Entry, t: Entry) -> dict:
    out: dict = {}
    for k, c in effects(t).items():
        out[k] = out.get(k, 0) + c
    for k, c in effects(s).items():
        out[k] = out.get(k, 0) - c
    return {k: c for k, c in out.items() if c}
