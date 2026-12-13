"""Measured evaluation of the tie-out engine on the DIB general ledger.

For each seed: simulate a migration with ~200 labelled faults, push the
migrated ledger through the COUNT Partner API JSON shapes and back, tie it
out, score findings against ground truth, post the corrections and re-tie,
then repeat on a clean migration (benign noise only). The manual baseline is
the account x month trial-balance diff.

  python3 engine/eval.py            # writes results/ and web/src/data/results.json
  python3 engine/eval.py --assert   # also fails if a target is missed
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics
import sys
import time
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from tieout import count_api  # noqa: E402
from tieout.baseline import tb_diff, detects  # noqa: E402
from tieout.engine import run, fix_and_retie  # noqa: E402
from tieout.mapping import SOURCE_TO_TARGET, TARGET_CHART, label  # noqa: E402
from tieout.model import fmt  # noqa: E402
from tieout.simulator import simulate, FAULT_TYPES  # noqa: E402
from tieout.sources import load_dib, map_ledger  # noqa: E402
from tieout.tb import controls, months  # noqa: E402

DATA = os.path.join(ROOT, "data", "dib", "journal_entries_4203.csv")
SEEDS = [1, 2, 3, 4, 5]
SHOWCASE_SEED = 1

TARGETS = {"recall_overall": 0.95, "recall_per_type": 0.95, "precision": 0.90,
           "explained": 0.999, "clean_findings": 0, "runtime_s": 60.0, "inspect_reduction": 50.0}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def via_count_api(entries):
    """Serialize to Partner API shapes (journal lines + COA with
    systemBalance), split into pages, and parse back with the adapter."""
    rows = count_api.journal_lines_payload(entries, dt.datetime(2026, 12, 1, 9, 0, 0))
    coa_json = {"data": count_api.coa_payload(entries)}
    page = 5000
    pages = [{"data": rows[i:i + page], "hasMore": i + page < len(rows),
              "nextUpdatedSince": rows[min(i + page, len(rows)) - 1]["updatedAt"]}
             for i in range(0, len(rows), page)]
    coa = count_api.parse_coa(json.loads(json.dumps(coa_json)))
    parsed = count_api.parse_journal_lines(json.loads(json.dumps(pages)), coa)
    # carry creation order (createdAt) as seq
    for i, e in enumerate(parsed):
        e.seq = i
    gaps = count_api.balance_check(parsed, coa)
    return parsed, gaps, len(rows)


def score(src, truth, res):
    S = {s.id: s for s in src}
    faults = truth["faults"]
    fk = {(f.type, tuple(f.source_ids), tuple(f.target_ids)): f for f in res.findings}
    cites = defaultdict(set)
    for f in res.findings:
        for i in f.source_ids + f.target_ids:
            cites[i].add(f.id)

    def twin(a, b):
        x, y = S[a], S[b]
        return x.date == y.date and x.vkey() == y.vkey() and x.norm_memo() == y.norm_memo()

    per = {t: Counter() for t in FAULT_TYPES}
    matched_findings = set()
    misses = []
    for g in faults:
        k = (g["type"], tuple(g["source_ids"]), tuple(g["target_ids"]))
        c = per[g["type"]]
        c["n"] += 1
        if any(cites.get(i) for i in g["source_ids"] + g["target_ids"]):
            c["detected"] += 1
        if k in fk:
            c["exact"] += 1
            c["equiv"] += 1
            matched_findings.add(fk[k].id)
            continue
        eq = next((f for f in res.findings if f.type == g["type"] and f.id not in matched_findings
                   and tuple(f.target_ids) == tuple(g["target_ids"])
                   and len(f.source_ids) == len(g["source_ids"])
                   and all(twin(a, b) for a, b in zip(f.source_ids, g["source_ids"]))), None)
        if eq:
            c["equiv"] += 1
            matched_findings.add(eq.id)
            why = "source entry has an identical twin (same date, amounts, memo, no surviving doc number)"
        else:
            why = "not reported"
        s0 = S[g["source_ids"][0]] if g["source_ids"] else None
        misses.append({"seed": truth["seed"], "fault": g["id"], "type": g["type"],
                       "source": s0.ref if s0 else None,
                       "memo": s0.memo if s0 else "Opening balance adjustment",
                       "date": s0.date.isoformat() if s0 else None,
                       "reported_as": eq.source_ids[0].upper().replace("_", "-") if eq else None,
                       "why": why})
    false_f = [f for f in res.findings if f.id not in matched_findings]
    return per, false_f, misses


def run_seed(src, seed, order_weight=None, verbose=True):
    t0 = time.perf_counter()
    tgt_raw, truth = simulate(src, seed)
    tgt, gaps, n_rows = via_count_api(tgt_raw)
    # map ground-truth target ids through (journalLinkUuid is kept as id)
    res = run(src, tgt, order_weight=order_weight)
    per, false_f, misses = score(src, truth, res)
    base = tb_diff(src, tgt)
    flagged = set(base["flagged_cells"])
    base_detected = sum(1 for g in truth["faults"] if detects(g["cells"], flagged))
    hidden = [g for g in truth["faults"] if not detects(g["cells"], flagged)]
    fixed, res2 = fix_and_retie(src, tgt, res, order_weight=order_weight)
    clean_raw, clean_truth = simulate(src, seed, clean=True)
    clean, _, _ = via_count_api(clean_raw)
    rc = run(src, clean, order_weight=order_weight)
    cited = {i for f in res.findings for i in f.source_ids + f.target_ids}
    n = len(truth["faults"])
    out = {
        "seed": seed,
        "faults": n,
        "per_type": {t: dict(c) for t, c in per.items()},
        "findings": len(res.findings),
        "false_findings": len(false_f),
        "explained": res.explained_share(),
        "explained_typed": res.explained_share(typed_only=True),
        "variance_cells_before": len(res.variance_before),
        "abs_variance_before": sum(abs(v) for v in res.variance_before.values()),
        "after_fix_nonzero_cells": len(res2.variance_open),
        "after_fix_open_findings": len(res2.open_findings),
        "after_fix_certified": res2.certified,
        "corrections_posted": len(fixed) - len(tgt),
        "clean_findings": len(rc.findings),
        "clean_certified": rc.certified,
        "clean_benign": clean_truth["benign"],
        "baseline_flagged_cells": len(flagged),
        "baseline_entries_to_inspect": base["entries_to_inspect"],
        "baseline_faults_visible": base_detected,
        "baseline_faults_hidden": len(hidden),
        "engine_entries_cited": len(cited),
        "runtime_s": res.timings["total_s"],
        "runtime_with_retie_s": time.perf_counter() - t0,
        "api_rows": n_rows,
        "api_balance_gaps": len(gaps),
        "match_stats": res.matching.stats,
    }
    if verbose:
        ex = sum(c["exact"] for c in per.values())
        print(f"seed {seed}: {ex}/{n} exact, {len(false_f)} false, explained {out['explained']:.4%}, "
              f"re-tie cells {out['after_fix_nonzero_cells']}, clean findings {out['clean_findings']}, "
              f"{out['runtime_s']:.2f}s", flush=True)
    return out, misses, (tgt, truth, res, res2, rc, base, clean_truth)


def showcase(src, tgt, truth, res, res2, rc, base, clean_truth):
    S = {s.id: s for s in src}
    T = {t.id: t for t in tgt}
    mths = months(src)
    acct_rows = [a for a in TARGET_CHART if any(k[0] == a for k in res.variance_before)]
    cell_findings = defaultdict(list)
    for f in res.findings:
        for k in f.cells:
            cell_findings[f"{k[0]}|{k[1]}"].append(f.id)
    gt_by_ids = {(g["type"], tuple(g["source_ids"]), tuple(g["target_ids"])): g for g in truth["faults"]}

    def lines(e):
        return [{"account": label(a), "debit": fmt(c) if c > 0 else "", "credit": fmt(-c) if c < 0 else ""}
                for a, c in sorted(e.vec().items(), key=lambda x: -x[1])]

    def side(e, kind):
        return {"id": e.id, "ref": e.ref, "date": e.date.isoformat(), "memo": e.memo,
                "lines": lines(e), "kind": kind}

    findings = []
    for f in res.findings:
        g = gt_by_ids.get((f.type, tuple(f.source_ids), tuple(f.target_ids)))
        findings.append({
            "id": f.id, "type": f.type, "amount": fmt(f.amount // 2 if f.type != "rounding" else f.amount),
            "amountCents": f.amount,
            "explanation": f.explanation,
            "source": [side(S[i], "source") for i in f.source_ids],
            "target": [side(T[i], "target") for i in f.target_ids],
            "cells": [{"account": k[0], "month": k[1], "cents": c, "display": fmt(c)} for k, c in sorted(f.cells.items())],
            "correction": f.correction,
            "truth": g["id"] if g else None,
            "cancels": bool(g and g["detail"].get("cancels_with")),
        })
    hidden = [g for g in truth["faults"] if not detects(g["cells"], set(base["flagged_cells"]))]
    hidden_ids = set()
    for g in hidden:
        hidden_ids.update(g["source_ids"] + g["target_ids"])
    for fd in findings:
        fd["hiddenFromTb"] = any(s["id"] in hidden_ids for s in fd["source"] + fd["target"]) and \
            fd["type"] in ("missing", "duplicate")
    return {
        "seed": SHOWCASE_SEED,
        "ledger": {"entries": len(src), "lines": sum(len(e.lines) for e in src),
                   "months": mths, "first": mths[0], "last": mths[-1],
                   "target_entries": len(tgt), "target_lines": sum(len(e.lines) for e in tgt)},
        "mapping": [{"source": s, "target": t, "targetName": TARGET_CHART[t][0],
                     "merged": list(SOURCE_TO_TARGET.values()).count(t) > 1}
                    for s, t in SOURCE_TO_TARGET.items()],
        "benign": truth["benign"],
        "heatmap": {
            "accounts": [{"number": a, "name": TARGET_CHART[a][0]} for a in acct_rows],
            "months": mths,
            "before": {f"{a}|{m}": v for (a, m), v in res.variance_before.items()},
            "after": {f"{a}|{m}": v for (a, m), v in res2.variance_open.items()},
            "cellFindings": dict(cell_findings),
        },
        "baseline": {"flaggedCells": len(base["flagged_cells"]),
                     "entriesToInspect": base["entries_to_inspect"],
                     "sourceEntries": base["source_entries"], "targetEntries": base["target_entries"],
                     "hiddenFaults": [{"id": g["id"], "type": g["type"],
                                       "source": g["source_ids"], "target": g["target_ids"],
                                       "cancelsWith": g["detail"].get("cancels_with")} for g in hidden]},
        "findings": findings,
        "controlsBefore": controls(src, [t for t in tgt]),
        "controlsAfter": res2.controls,
        "afterFix": {"openFindings": len(res2.open_findings), "nonzeroCells": len(res2.variance_open),
                     "certified": res2.certified,
                     "corrections": sum(len(f.correction) for f in res.findings)},
        "clean": {"findings": len(rc.findings), "certified": rc.certified,
                  "benign": clean_truth["benign"], "nonzeroCells": len(rc.variance_before),
                  "consolidations": len(rc.matching.consolidations)},
        "stats": res.matching.stats,
        "timings": res.timings,
    }


def aggregate(seed_rows, misses, ablation):
    def ms(xs):
        return {"mean": statistics.mean(xs), "sd": statistics.stdev(xs) if len(xs) > 1 else 0.0}

    per_type = {}
    tot = Counter()
    for t in FAULT_TYPES:
        c = Counter()
        for r in seed_rows:
            c.update(r["per_type"][t])
        tot.update(c)
        per_type[t] = {
            "n": c["n"],
            "detected": c["detected"], "exact": c["exact"], "equiv": c["equiv"],
            "recall": c["exact"] / c["n"], "recall_ci": wilson(c["exact"], c["n"]),
            "detection": c["detected"] / c["n"], "detection_ci": wilson(c["detected"], c["n"]),
            "recall_by_seed": ms([r["per_type"][t].get("exact", 0) / r["per_type"][t]["n"] for r in seed_rows]),
        }
    n_findings = sum(r["findings"] for r in seed_rows)
    n_false = sum(r["false_findings"] for r in seed_rows)
    exact = tot["exact"]
    base_inspect = [r["baseline_entries_to_inspect"] / r["faults"] for r in seed_rows]
    eng_inspect = [r["engine_entries_cited"] / r["faults"] for r in seed_rows]
    return {
        "seeds": len(seed_rows),
        "faults": tot["n"],
        "recall": exact / tot["n"], "recall_ci": wilson(exact, tot["n"]),
        "recall_by_seed": ms([sum(c.get("exact", 0) for c in r["per_type"].values()) / r["faults"] for r in seed_rows]),
        "detection": tot["detected"] / tot["n"], "detection_ci": wilson(tot["detected"], tot["n"]),
        "equiv_recall": tot["equiv"] / tot["n"], "equiv_recall_ci": wilson(tot["equiv"], tot["n"]),
        "precision": (n_findings - n_false) / n_findings, "precision_ci": wilson(n_findings - n_false, n_findings),
        "findings": n_findings, "false_findings": n_false,
        "explained": ms([r["explained"] for r in seed_rows]),
        "explained_min": min(r["explained"] for r in seed_rows),
        "after_fix_nonzero_cells": sum(r["after_fix_nonzero_cells"] for r in seed_rows),
        "after_fix_all_certified": all(r["after_fix_certified"] for r in seed_rows),
        "clean_findings": sum(r["clean_findings"] for r in seed_rows),
        "clean_all_certified": all(r["clean_certified"] for r in seed_rows),
        "clean_entries": sum(r["api_rows"] for r in seed_rows),
        "baseline_inspect_per_fault": ms(base_inspect),
        "engine_inspect_per_fault": ms(eng_inspect),
        "inspect_reduction": statistics.mean(base_inspect) / statistics.mean(eng_inspect),
        "baseline_visible": ms([r["baseline_faults_visible"] / r["faults"] for r in seed_rows]),
        "baseline_hidden_total": sum(r["baseline_faults_hidden"] for r in seed_rows),
        "baseline_flagged_cells": ms([r["baseline_flagged_cells"] for r in seed_rows]),
        "runtime_s": ms([r["runtime_s"] for r in seed_rows]),
        "runtime_max_s": max(r["runtime_s"] for r in seed_rows),
        "per_type": per_type,
        "misses": misses,
        "ablation_no_order": ablation,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--assert", dest="check", action="store_true")
    ap.add_argument("--seeds", type=int, default=len(SEEDS))
    ap.add_argument("--no-ablation", action="store_true")
    a = ap.parse_args()
    t0 = time.perf_counter()
    src_raw = load_dib(DATA)
    assert all(e.balanced() for e in src_raw), "source entries must balance"
    src = map_ledger(src_raw)
    print(f"loaded {len(src):,} entries / {sum(len(e.lines) for e in src):,} lines "
          f"in {time.perf_counter() - t0:.1f}s", flush=True)
    rows, misses, show = [], [], None
    for seed in SEEDS[:a.seeds]:
        row, m, ctx = run_seed(src, seed)
        rows.append(row)
        misses += m
        if seed == SHOWCASE_SEED:
            show = showcase(src, *ctx)
    ablation = None
    if not a.no_ablation:
        abl = []
        for seed in SEEDS[:a.seeds]:
            row, _, _ = run_seed(src, seed, order_weight=0.0, verbose=False)
            abl.append(row)
        ex = sum(sum(c.get("exact", 0) for c in r["per_type"].values()) for r in abl)
        n = sum(r["faults"] for r in abl)
        ablation = {"recall": ex / n, "recall_ci": wilson(ex, n),
                    "false_findings": sum(r["false_findings"] for r in abl),
                    "clean_findings": sum(r["clean_findings"] for r in abl)}
        print(f"ablation without import order: recall {ex}/{n}, clean findings {ablation['clean_findings']}")
    agg = aggregate(rows, misses, ablation)
    out = {"generated": dt.date.today().isoformat(), "targets": TARGETS, "summary": agg,
           "seeds": rows, "showcase": show,
           "dataset": {"name": "DIB General Ledger Data", "file": "journal_entries_4203.csv",
                       "record": "https://zenodo.org/records/22014653", "licence": "CC BY 4.0"}}
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "eval.json"), "w") as f:
        json.dump({k: v for k, v in out.items() if k != "showcase"}, f, indent=1, default=str)
    web = os.path.join(ROOT, "web", "src", "data")
    os.makedirs(web, exist_ok=True)
    with open(os.path.join(web, "results.json"), "w") as f:
        json.dump(out, f, separators=(",", ":"), default=str)

    s = agg
    print()
    print(f"faults {s['faults']} over {s['seeds']} seeds")
    print(f"exact recall      {s['recall']:.2%}  95% CI {s['recall_ci'][0]:.2%}-{s['recall_ci'][1]:.2%}")
    print(f"detection         {s['detection']:.2%}")
    print(f"precision         {s['precision']:.2%}  ({s['false_findings']} of {s['findings']} findings unmatched)")
    for t, v in s["per_type"].items():
        print(f"  {t:14s} {v['exact']:3d}/{v['n']:3d}  {v['recall']:.1%}  CI {v['recall_ci'][0]:.1%}-{v['recall_ci'][1]:.1%}")
    print(f"variance explained min {s['explained_min']:.4%}")
    print(f"after fixes: {s['after_fix_nonzero_cells']} non-zero cells, certified {s['after_fix_all_certified']}")
    print(f"clean runs: {s['clean_findings']} findings, certified {s['clean_all_certified']}")
    print(f"entries to inspect per fault: baseline {s['baseline_inspect_per_fault']['mean']:.0f}, "
          f"engine {s['engine_inspect_per_fault']['mean']:.2f} ({s['inspect_reduction']:.0f}x fewer)")
    print(f"TB diff misses {s['baseline_hidden_total']} faults that cancel in the trial balance")
    print(f"runtime per tie-out {s['runtime_s']['mean']:.2f}s (max {s['runtime_max_s']:.2f}s)")

    if a.check:
        fails = []
        if s["recall"] < TARGETS["recall_overall"]:
            fails.append("overall recall")
        for t, v in s["per_type"].items():
            if v["recall"] < TARGETS["recall_per_type"]:
                fails.append(f"recall {t}")
        if s["precision"] < TARGETS["precision"]:
            fails.append("precision")
        if s["explained_min"] < TARGETS["explained"]:
            fails.append("variance explained")
        if s["after_fix_nonzero_cells"] or not s["after_fix_all_certified"]:
            fails.append("re-tie to zero")
        if s["clean_findings"] > TARGETS["clean_findings"]:
            fails.append("clean run findings")
        if s["runtime_max_s"] > TARGETS["runtime_s"]:
            fails.append("runtime")
        if s["inspect_reduction"] < TARGETS["inspect_reduction"]:
            fails.append("inspect reduction")
        if fails:
            print("FAILED:", ", ".join(fails))
            sys.exit(1)
        print("all targets met")


if __name__ == "__main__":
    main()
