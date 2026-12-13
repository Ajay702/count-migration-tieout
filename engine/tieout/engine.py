"""Tie-out orchestration: variance matrix -> alignment -> typed findings ->
correcting journals -> re-tie -> certificate."""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field

from .explain import Finding, finding_id, cells_delta, describe, BENIGN
from .fixes import correction_for, apply_corrections
from .match import match, FIX_PREFIX, Matching
from .mapping import OBE
from .model import Entry
from .tb import variance, controls

FAULT_ORDER = ["missing", "duplicate", "wrong_account", "sign_flip", "transposition",
               "period_shift", "rounding", "ob_plug", "extra"]


@dataclass
class Result:
    findings: list[Finding]
    variance_before: dict
    variance_open: dict          # variance still open after posted fixes
    residual: dict               # variance not explained by any finding
    controls: list
    matching: Matching
    timings: dict = field(default_factory=dict)

    @property
    def open_findings(self):
        return [f for f in self.findings if f.status == "open"]

    @property
    def certified(self) -> bool:
        return not self.open_findings and not self.variance_open and all(
            c["diff"] == 0 for c in self.controls)

    def explained_share(self, typed_only: bool = False) -> float:
        tot = sum(abs(v) for v in self.variance_before.values())
        if tot == 0:
            return 1.0
        F: dict = defaultdict(int)
        for f in self.findings:
            if typed_only and f.type == "extra":
                continue
            for k, c in f.cells.items():
                F[k] += c
        res = sum(abs(self.variance_before.get(k, 0) - F.get(k, 0))
                  for k in set(self.variance_before) | set(F))
        return max(0.0, 1 - res / tot)


def run(src: list[Entry], tgt: list[Entry], order_weight: float | None = None) -> Result:
    t0 = time.perf_counter()
    main_tgt = [t for t in tgt if not t.ref.startswith(FIX_PREFIX)]
    var_before = variance(src, main_tgt)
    t1 = time.perf_counter()
    M = match(src, tgt) if order_weight is None else match(src, tgt, order_weight)
    t2 = time.perf_counter()

    findings: list[Finding] = []

    def add(ftype, S, T, detail):
        fid = finding_id(ftype, [s.id for s in S], [t.id for t in T])
        # a duplicate cites its source entry, but that entry is already counted
        # by the original migrated copy, so only the extra copy moves the TB
        S_eff = [] if ftype == "duplicate" else S
        f = Finding(fid, ftype, [s.id for s in S], [t.id for t in T], cells_delta(S_eff, T), detail)
        f.explanation = describe(ftype, S[0] if S else None, T[0] if T else None, detail)
        findings.append(f)

    for s, t, stage, typ, det in M.pairs:
        if typ == "exact" or typ in BENIGN:
            continue
        add(typ, [s], [t], det)
    for t_dup, t_orig, s in M.duplicates:
        add("duplicate", [s], [t_dup], {"original_target_id": t_orig.id})
    for s in M.unmatched_s:
        add("missing", [s], [], {})
    for t in M.unmatched_t:
        add("ob_plug" if OBE in t.vec() else "extra", [], [t], {})

    findings.sort(key=lambda f: (-f.amount, FAULT_ORDER.index(f.type)))

    # residual: anything in the variance matrix not accounted for by findings
    F: dict = defaultdict(int)
    for f in findings:
        for k, c in f.cells.items():
            F[k] += c
    residual = {k: var_before.get(k, 0) - F.get(k, 0) for k in set(var_before) | set(F)}
    residual = {k: v for k, v in residual.items() if v}

    by_id = {s.id: s for s in src}
    tgt_by_id = {t.id: t for t in tgt}
    posted = {t.ref[len(FIX_PREFIX):] for t in M.fixes}
    for f in findings:
        f.correction = correction_for(f, [] if f.type == "duplicate" else
                                      [by_id[i] for i in f.source_ids],
                                      [tgt_by_id[i] for i in f.target_ids])
        if f.id in posted:
            f.status = "resolved"
    var_open = variance(src, tgt)  # includes posted fixes
    t3 = time.perf_counter()
    return Result(findings, var_before, var_open, residual, controls(src, tgt), M,
                  {"variance_s": t1 - t0, "match_s": t2 - t1, "explain_s": t3 - t2,
                   "total_s": t3 - t0})


def fix_and_retie(src: list[Entry], tgt: list[Entry], result: Result, **kw) -> tuple[list[Entry], Result]:
    """Post every proposed correction, then run the whole tie-out again."""
    fixed = apply_corrections(tgt, result.open_findings)
    return fixed, run(src, fixed, **kw)
