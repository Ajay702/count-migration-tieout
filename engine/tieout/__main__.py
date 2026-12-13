"""Command line.

  python3 -m tieout demo [--seed N] [--clean]      simulate a migration of the DIB ledger and tie it out
  python3 -m tieout check --source FILE --count DIR [--from D --to D]
                                                    tie a source export (DIB CSV or QBO Journal CSV)
                                                    to COUNT Partner API JSON (journal-entries.json,
                                                    chart-of-accounts.json) in DIR
  python3 -m tieout fixtures                        rebuild fixtures/count-api from seed 1 (two days)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import count_api
from .engine import run, fix_and_retie
from .mapping import label
from .model import fmt
from .simulator import simulate
from .sources import load_dib, load_qbo_journal_csv, map_ledger

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIB = os.path.join(ROOT, "data", "dib", "journal_entries_4203.csv")


def report(src, tgt, out=None):
    r = run(src, tgt)
    print(f"source {len(src):,} entries, COUNT {len(tgt):,} entries, "
          f"{len(r.variance_before)} account-month cells off, tie-out {r.timings['total_s']:.2f}s")
    by = {}
    for f in r.findings:
        by[f.type] = by.get(f.type, 0) + 1
    print("findings:", ", ".join(f"{k} {v}" for k, v in by.items()) or "none")
    for f in r.findings[:12]:
        print(f"  [{f.type:13s}] {f.explanation}")
    if len(r.findings) > 12:
        print(f"  ... {len(r.findings) - 12} more")
    for c in r.controls:
        flag = "ok" if c["diff"] == 0 else f"off by {fmt(c['diff'])}"
        print(f"  control {c['control']:34s} {flag}")
    if r.findings:
        fixed, r2 = fix_and_retie(src, tgt, r)
        print(f"posted {len(fixed) - len(tgt)} correcting journals; re-tie: "
              f"{len(r2.variance_open)} cells off, {len(r2.open_findings)} open findings, "
              f"{'ties to the penny' if r2.certified else 'NOT certified'}")
    else:
        print("ties to the penny" if r.certified else "NOT certified")
    if out:
        with open(out, "w") as f:
            json.dump([{"id": x.id, "type": x.type, "explanation": x.explanation,
                        "source_ids": x.source_ids, "target_ids": x.target_ids,
                        "correction": x.correction} for x in r.findings], f, indent=1)
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tieout")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--seed", type=int, default=1)
    d.add_argument("--clean", action="store_true")
    d.add_argument("--out")
    c = sub.add_parser("check")
    c.add_argument("--source", required=True)
    c.add_argument("--count", required=True)
    c.add_argument("--from", dest="date_from")
    c.add_argument("--to", dest="date_to")
    c.add_argument("--out")
    sub.add_parser("fixtures")
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        src = map_ledger(load_dib(DIB))
        tgt, truth = simulate(src, a.seed, clean=a.clean)
        print(f"simulated migration, seed {a.seed}: {len(truth['faults'])} labelled faults")
        report(src, tgt, a.out)
    elif a.cmd == "check":
        raw = load_dib(a.source) if a.source.endswith("4203.csv") or ";" in open(a.source).readline() \
            else load_qbo_journal_csv(a.source)
        src = map_ledger(raw)
        if a.date_from:
            src = [e for e in src if e.date >= dt.date.fromisoformat(a.date_from)]
        if a.date_to:
            src = [e for e in src if e.date <= dt.date.fromisoformat(a.date_to)]
        tgt, coa = count_api.load_fixture_dir(a.count)
        gaps = count_api.balance_check(tgt, coa)
        if gaps:
            print("warning: journal pull does not sum to systemBalance for", len(gaps), "accounts")
        report(src, tgt, a.out)
    elif a.cmd == "fixtures":
        src = map_ledger(load_dib(DIB))
        tgt, truth = simulate(src, 1)
        lo, hi = dt.date(2023, 1, 2), dt.date(2023, 1, 3)
        # select by the SOURCE date, so entries re-dated by the migration stay in
        in_src = {x.id for x in src if lo <= x.date <= hi}
        keep = {truth["src_to_tgt"][i] for i in in_src if i in truth["src_to_tgt"]}
        keep |= {tid for g in truth["faults"] if set(g["source_ids"]) & in_src for tid in g["target_ids"]}
        win = [t for t in tgt if t.id in keep]
        win_ids = {t.id for t in win}
        for i, t in enumerate(win):
            t.seq = i
        outdir = os.path.join(ROOT, "fixtures", "count-api")
        os.makedirs(outdir, exist_ok=True)
        rows = count_api.journal_lines_payload(win, dt.datetime(2026, 12, 1, 9, 0, 0))
        with open(os.path.join(outdir, "journal-entries.json"), "w") as f:
            json.dump({"data": rows, "hasMore": False, "nextUpdatedSince": rows[-1]["updatedAt"]}, f, indent=1)
        with open(os.path.join(outdir, "chart-of-accounts.json"), "w") as f:
            json.dump({"data": count_api.coa_payload(win)}, f, indent=1)
        faults = [g for g in truth["faults"] if set(g["target_ids"]) & win_ids or
                  any(lo.isoformat() <= x.date.isoformat() <= hi.isoformat()
                      for x in src if x.id in g["source_ids"])]
        with open(os.path.join(outdir, "ground-truth.json"), "w") as f:
            json.dump({"window": [lo.isoformat(), hi.isoformat()], "faults": faults}, f, indent=1)
        print(f"wrote {len(win)} postings / {len(rows)} lines, {len(faults)} labelled faults to {outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
