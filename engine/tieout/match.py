"""Entry alignment across the two ledgers.

Stage 1  exact: hash on (date, lines collapsed per mapped account). Splits and
         merges of lines inside an entry vanish in the collapse; account
         merges vanish because the source is mapped first.
         Only unambiguous groups are committed: equal counts on both sides,
         no conflicting document numbers, and (when no number survives)
         agreeing import order. Everything else goes to stage 2.
Stage 2  min-cost assignment over the leftovers. Candidate pairs come from
         blocking keys (amount vector, negated vector, amount profile,
         reference, date+accounts) and are admitted only if classify_pair()
         gives them a type. Cost = type prior + days apart + memo disagreement
         + import-order distance. Each connected component is solved with the
         Hungarian method; every entry may stay unmatched at a fixed price,
         so a weak pair loses to "missing + extra".
Dups     an unmatched migrated entry that is an exact twin (date, amounts,
         memo, ref) of a matched one, created later, is a re-import. A
         duplicate never pairs with a missing entry of the same amounts,
         which would cancel in the trial balance and hide both.
Stage 3  consolidation: an unmatched migrated entry equal to the sum of 2-3
         unmatched source entries on the same day (bounded subset sum,
         indexed, unique solution required, else left alone), then a one-step
         augmenting repair when a batch member was taken by a re-dated twin.
"""
from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass, field

from .assign import assign_with_reject, greedy
from .explain import classify_pair
from .model import Entry

from .fixes import FIX_PREFIX  # noqa: E402
TYPE_COST = {"benign_date": 0.0, "period_shift": 0.05, "rounding": 0.1, "sign_flip": 0.2,
             "wrong_account": 0.2, "transposition": 0.25}
REJECT = 0.25           # per side; a pair must cost < 0.5 to beat 'missing + extra'
ORDER_WEIGHT = 10.0     # import-order proximity (createdAt order vs export order)
MEMO_WEIGHT = 0.35
ORDER_GATE = 0.0015      # stage 1 commits a ref-less 1:1 pair only this close in import order
MAX_COMPONENT = 300
MAX_SUBSET_CANDIDATES = 400


@dataclass
class Matching:
    pairs: list = field(default_factory=list)            # (s, t, stage, type, detail)
    duplicates: list = field(default_factory=list)       # (t_dup, t_orig, s)
    consolidations: list = field(default_factory=list)   # (t, [s...])
    unmatched_s: list = field(default_factory=list)
    unmatched_t: list = field(default_factory=list)
    fixes: list = field(default_factory=list)            # target entries posted by us
    stats: dict = field(default_factory=dict)


def _gap(pos: dict, a: Entry, b: Entry) -> float:
    return abs(pos.get(id(a), 0.0) - pos.get(id(b), 0.0))


def _memo_agree(a: Entry, b: Entry) -> bool:
    x, y = a.norm_memo(), b.norm_memo()
    if x == y:
        return True
    short, long_ = sorted((x, y), key=len)
    return len(short) >= 12 and long_.startswith(short)  # truncated on import


def _twin_key(e: Entry):
    return (e.date, e.vkey(), e.norm_memo(), e.ref)


def match(src: list[Entry], tgt: list[Entry], order_weight: float = ORDER_WEIGHT) -> Matching:
    M = Matching()
    # import-order position as a rank in [0, 1) on each side, so subsets and
    # differently numbered systems compare on the same scale
    pos = {}
    for side in (src, [t for t in tgt if not t.ref.startswith(FIX_PREFIX)]):
        for k, e in enumerate(sorted(side, key=lambda x: x.seq)):
            pos[id(e)] = k / max(1, len(side))
    tgt_main = []
    for t in tgt:
        (M.fixes if t.ref.startswith(FIX_PREFIX) else tgt_main).append(t)

    # ---------- stage 1: exact ----------
    sg, tg = defaultdict(list), defaultdict(list)
    for s in src:
        sg[(s.date, s.vkey())].append(s)
    for t in tgt_main:
        tg[(t.date, t.vkey())].append(t)
    tref = defaultdict(list)
    for t in tgt_main:
        if t.ref:
            tref[t.ref].append(t)
    left_s, left_t = [], []
    for key, S in sg.items():
        T = tg.get(key, [])
        if len(S) != len(T):
            # ambiguous (something missing, added or moved in): let the
            # global assignment decide, never a greedy local guess
            left_s.extend(S)
            left_t.extend(T)
            continue
        if len(S) == 1:
            s, t = S[0], T[0]
            if s.ref and t.ref:
                ok = s.ref == t.ref
            elif s.ref and any(x is not t for x in tref.get(s.ref, ())):
                ok = False  # the source's document number survives on another entry
            else:  # no document number to confirm identity: require import order to agree
                ok = not order_weight or _gap(pos, s, t) <= ORDER_GATE
            if ok:
                M.pairs.append((s, t, "exact", "exact", {}))
            else:
                left_s.append(s)
                left_t.append(t)
            continue
        # several identical entries on one day: pair by reference, then by order
        S_rest = sorted(S, key=lambda x: x.seq)
        T_rest = sorted(T, key=lambda x: x.seq)
        got = []
        for t in list(T_rest):
            hit = next((s for s in S_rest if t.ref and s.ref == t.ref), None)
            if hit:
                S_rest.remove(hit)
                T_rest.remove(t)
                got.append((hit, t))
        no_ref_s = [s for s in S_rest]
        no_ref_t = [t for t in T_rest]
        conflict = any((s.ref and t.ref) or
                       (s.ref and any(x is not t for x in tref.get(s.ref, ()))) or
                       (order_weight and _gap(pos, s, t) > ORDER_GATE)
                       for s, t in zip(no_ref_s, no_ref_t))
        if conflict:
            left_s.extend(S)
            left_t.extend(T)
            continue
        got += list(zip(no_ref_s, no_ref_t))
        for s, t in got:
            M.pairs.append((s, t, "exact", "exact", {}))
    for key, T in tg.items():
        if key not in sg:
            left_t.extend(T)
    M.stats["exact_pairs"] = len(M.pairs)

    # ---------- stage 2: blocked min-cost assignment ----------
    def neg_key(e):
        return tuple(sorted((a, -c) for a, c in e.vec().items()))

    def profile(e):
        return tuple(sorted(e.vec().values()))

    keyers_s = [lambda e: ("v", e.vkey()), lambda e: ("n", e.vkey()), lambda e: ("p", profile(e)),
                lambda e: ("r", e.ref) if e.ref else None,
                lambda e: ("d", e.date, frozenset(e.vec()))]
    keyers_t = [lambda e: ("v", e.vkey()), lambda e: ("n", neg_key(e)), lambda e: ("p", profile(e)),
                lambda e: ("r", e.ref) if e.ref else None,
                lambda e: ("d", e.date, frozenset(e.vec()))]
    blocks_t = defaultdict(list)
    for j, t in enumerate(left_t):
        for kf in keyers_t:
            k = kf(t)
            if k is not None:
                blocks_t[k].append(j)
    edges: dict[tuple[int, int], tuple[float, str, dict]] = {}
    tried = 0
    for i, s in enumerate(left_s):
        for kf in keyers_s:
            k = kf(s)
            if k is None:
                continue
            for j in blocks_t.get(k, ()):
                if (i, j) in edges:
                    continue
                tried += 1
                r = classify_pair(s, left_t[j])
                if r is None:
                    continue
                t = left_t[j]
                if s.ref and t.ref and s.ref != t.ref:
                    continue  # document numbers are identity when both survive
                c = TYPE_COST[r[0]] + 0.01 * abs((t.date - s.date).days)
                c += 0.0 if _memo_agree(s, t) else MEMO_WEIGHT
                if s.ref and t.ref:
                    c -= 0.1
                if order_weight:
                    c += order_weight * _gap(pos, s, t)
                c += 1e-9 * t.seq
                edges[(i, j)] = (c, r[0], r[1])
    M.stats["candidate_pairs_scored"] = tried
    M.stats["admitted_edges"] = len(edges)

    # connected components (union-find over rows and cols)
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for (i, j) in edges:
        parent[find(("s", i))] = find(("t", j))
    comps = defaultdict(list)
    for (i, j) in edges:
        comps[find(("s", i))].append((i, j))
    used_s, used_t = set(), set()
    largest = 0
    for ce in comps.values():
        rows = sorted({i for i, _ in ce})
        cols = sorted({j for _, j in ce})
        largest = max(largest, len(rows) + len(cols))
        ri = {r: k for k, r in enumerate(rows)}
        ci = {c: k for k, c in enumerate(cols)}
        local = {(ri[i], ci[j]): edges[(i, j)][0] for i, j in ce}
        if len(rows) + len(cols) <= MAX_COMPONENT:
            sol = assign_with_reject(len(rows), len(cols), local, REJECT)
        else:
            sol = greedy(local, REJECT)
        for a, b in sol:
            i, j = rows[a], cols[b]
            _, typ, det = edges[(i, j)]
            M.pairs.append((left_s[i], left_t[j], "assigned", typ, det))
            used_s.add(i)
            used_t.add(j)
    M.stats["components"] = len(comps)
    M.stats["largest_component"] = largest
    M.unmatched_s = [s for i, s in enumerate(left_s) if i not in used_s]
    rest_t = [t for j, t in enumerate(left_t) if j not in used_t]

    # ---------- duplicates: an unmatched entry that is an exact twin (date,
    # amounts, memo, reference) of a matched one, created later ----------
    twins = {}
    for s, t, *_ in M.pairs:
        twins.setdefault(_twin_key(t), (t, s))
    residue_t = []
    for t in sorted(rest_t, key=lambda x: x.seq):
        tw = twins.get(_twin_key(t))
        if tw and tw[0].seq < t.seq:
            M.duplicates.append((t, tw[0], tw[1]))
        else:
            residue_t.append(t)

    # ---------- stage 3: consolidation of the residue (bounded subset sum,
    # k <= 3). Runs last so a 1:1 match is always preferred to a sum. ----------
    s_by_date = defaultdict(list)
    for s in M.unmatched_s:
        s_by_date[s.date].append(s)
    consumed: set[str] = set()
    M.unmatched_t = []
    for t in residue_t:
        found = _subset_sum(t, [s for s in s_by_date.get(t.date, []) if s.id not in consumed],
                            pos)
        if found:
            M.consolidations.append((t, found))
            consumed.update(s.id for s in found)
        else:
            M.unmatched_t.append(t)
    M.unmatched_s = [s for s in M.unmatched_s if s.id not in consumed]

    # stage 3b: augmenting repair. A batch member may have been taken 1:1 by a
    # re-dated twin from another day. Allow matched same-day entries into the
    # pool, but only if each displaced migrated entry can be re-homed on a
    # still-unmatched source entry with the same amounts (same month). The
    # repair is accepted only when it leaves strictly fewer loose entries.
    _repair_consolidations(M, pos)
    M.stats["consolidations"] = len(M.consolidations)
    M.stats["assigned_pairs"] = len(M.pairs) - M.stats["exact_pairs"]
    return M



def _subset_sum(t: Entry, pool: list[Entry], pos: dict) -> list[Entry] | None:
    """Find 2 or 3 source entries (same day, accounts within t's accounts)
    whose collapsed lines sum exactly to t. Indexed by amount vector, so a
    pair costs O(n) and a triple O(n^2). Solutions that differ only by
    swapping entries with identical amounts count as one; anything else
    that is ambiguous returns None (an ambiguous sum explains nothing)."""
    vt = t.vec()
    accts = set(vt)
    size = t.size()
    cands = [s for s in pool if set(s.vec()) <= accts and s.size() < size]
    if len(cands) < 2 or len(cands) > MAX_SUBSET_CANDIDATES:
        return None
    by_key = defaultdict(list)
    for s in cands:
        by_key[s.vkey()].append(s)
    keys = list(by_key)

    def minus(a: dict, b: dict) -> tuple:
        out = dict(a)
        for k, c in b.items():
            out[k] = out.get(k, 0) - c
        return tuple(sorted((k, c) for k, c in out.items() if c))

    sols = set()
    for i, k1 in enumerate(keys):
        need = minus(vt, dict(k1))
        if need in by_key and (need != k1 or len(by_key[k1]) >= 2):
            sols.add(tuple(sorted([k1, need])))
    if not sols:
        for i, k1 in enumerate(keys):
            for k2 in keys[i:]:
                if k2 == k1 and len(by_key[k1]) < 2:
                    continue
                need = minus(dict(minus(vt, dict(k1))), dict(k2))
                if need in by_key:
                    combo = sorted([k1, k2, need])
                    cnt = defaultdict(int)
                    for k in combo:
                        cnt[k] += 1
                    if all(len(by_key[k]) >= n for k, n in cnt.items()):
                        sols.add(tuple(combo))
                if len(sols) > 1:
                    break
            if len(sols) > 1:
                break
    if len(sols) != 1:
        return None
    combo = next(iter(sols))
    out, taken = [], set()
    for k in combo:
        # among identical candidates take the one nearest in import order
        best = min((s for s in by_key[k] if s.id not in taken),
                   key=lambda s: _gap(pos, s, t))
        taken.add(best.id)
        out.append(best)
    return out


def _repair_consolidations(M: Matching, pos: dict) -> None:
    if not M.unmatched_t or not M.unmatched_s:
        return
    soft = {}  # source id -> index in M.pairs, for re-dated / exact 1:1 pairs
    for k, (s, t, stage, typ, det) in enumerate(M.pairs):
        if typ in ("exact", "benign_date"):
            soft.setdefault(s.date, []).append(k)
    loose_s = {s.id: s for s in M.unmatched_s}
    loose_by_key = defaultdict(list)
    for s in M.unmatched_s:
        loose_by_key[(s.month(), s.vkey())].append(s)
    still_t = []
    for t in M.unmatched_t:
        pool = [s for s in M.unmatched_s if s.id in loose_s and s.date == t.date]
        matched_here = {M.pairs[k][0].id: k for k in soft.get(t.date, []) if M.pairs[k] is not None}
        pool += [M.pairs[k][0] for k in matched_here.values()]
        found = _subset_sum(t, pool, pos)
        if not found:
            still_t.append(t)
            continue
        displaced = [matched_here[s.id] for s in found if s.id in matched_here]
        rehome, taken = [], {s.id for s in found}
        ok = True
        for k in displaced:
            t_m = M.pairs[k][1]
            cands = [u for u in loose_by_key.get((t_m.month(), t_m.vkey()), [])
                     if u.id in loose_s and u.id not in taken
                     and not (u.ref and t_m.ref and u.ref != t_m.ref)
                     and abs((u.date - t_m.date).days) <= 31]
            if not cands:
                ok = False
                break
            u = min(cands, key=lambda u: _gap(pos, u, t_m))
            taken.add(u.id)
            rehome.append((k, u, t_m))
        if not ok:
            still_t.append(t)
            continue
        for k, u, t_m in rehome:
            typ = "exact" if u.date == t_m.date else "benign_date"
            M.pairs[k] = (u, t_m, "repaired", typ, {})
            loose_s.pop(u.id, None)
        for s in found:
            loose_s.pop(s.id, None)
        M.consolidations.append((t, found))
        M.stats["repairs"] = M.stats.get("repairs", 0) + 1
    M.unmatched_t = still_t
    M.unmatched_s = [s for s in M.unmatched_s if s.id in loose_s]
