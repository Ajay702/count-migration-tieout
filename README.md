# Migration tie-out for QuickBooks → COUNT

An engine that proves a converted ledger ties to the old one to the penny, and names the exact entries behind every difference. Unofficial demo, built only from public information; not affiliated with COUNT or Intuit.

## The problem

Intuit discontinues QuickBooks Online Accountant on 31 December 2026 ([Intuit](https://accountants.intuit.com/taxprocenter/practice-management/workflow-tools/switching-from-quickbooks-online-accountant-to-intuit-accountant-suite/)), and COUNT sells "hands-on migration support" ([pricing](https://www.getcount.com/us/pricing)). After each conversion someone ties the new trial balance to the old one, account by month. That diff says *where* the books differ, not *why*: the dropped invoice, the re-imported journal, the line mapped to the wrong account sits among thousands of entries in the flagged cells.

## What the demo shows

One page, top to bottom: the account × month variance of a converted 256k-line ledger, every variance pinned to typed findings with source and COUNT entry IDs and a correcting journal, the re-tie to 0.00, and the measured results.

Measured on 5 seeded conversions of the DIB ledger, 1,000 labelled faults (`results/eval.json`):

| | Result |
|---|---|
| Faults found with the right type and exact entry IDs | **99.4%** (Wilson 95%: 98.7–99.7%) |
| Lowest per type (duplicates) | 96.8% (92.1–98.7%) |
| Findings that are real faults | 99.9% |
| Cells off after posting the corrections | 0 on every seed |
| False findings on clean conversions (same noise, no faults) | 0 |
| Entries to read per fault: TB diff vs engine | 1,007 vs 1.75 (576× fewer) |
| Tie-out time, 102k entries / 256k lines, laptop | 1.5 s |

All 6 misses are listed in `results/eval.json`; 5 are a fault reported on an identical twin entry (same day, item and amount, no surviving document number), where the fix is the same. Without the import-order signal, recall falls to 93.0% and clean runs show 19 false findings.

## Run it

```
npm install && npm run dev      # the page, from committed results
npm run check                   # unit tests + full eval with targets + UI build (~3 min)
python3 -m tieout demo --seed 1 # (from engine/) CLI tie-out of one simulated conversion
```

Python 3.10+ standard library only. No keys, no network, no model calls.

## How it works (`engine/tieout/`)

1. **Load and map** (`sources.py`, `mapping.py`): the source ledger (DIB CSV, or a QBO Journal CSV export) into integer-cent entries, mapped to a COUNT-style chart with two many-to-one merges.
2. **Variance matrix** (`tb.py`): COUNT minus source by account × month, plus checklist controls (AR, AP, bank, sales tax, opening balance equity, retained earnings).
3. **Align** (`match.py`, `assign.py`): exact hash on (date, lines collapsed per account), committed only when unambiguous; the rest goes to a min-cost assignment (Hungarian, per connected component) over blocked candidate pairs. A pair is admitted only if it has a type; cost weighs date distance, memo, document number and import order; every entry may stay unmatched at a fixed price. Duplicates are exact later twins. A bounded, uniqueness-guarded subset sum (k ≤ 3) explains consolidated batches as harmless.
4. **Explain** (`explain.py`): missing, duplicate, wrong account, sign flip, transposition (difference ÷ 9 plus a digit-swap check), wrong period, rounding, opening-balance plug, unsupported entry.
5. **Fix and re-tie** (`fixes.py`, `engine.py`): one correcting journal per finding (post the source, reverse COUNT, each on its own date), applied and tied out again from scratch. Idempotent: posted fixes are recognised by `refNumber`.

The simulator (`simulator.py`) adds conversion noise that must *not* be reported (new UUIDs, re-ordered and re-split lines, 40% lost document numbers, re-cased memos, entries re-dated within the month, consolidated cash batches) and 25 labelled faults of each of 8 types, including missing/duplicate pairs that cancel in the trial balance.

## How it would plug into COUNT

Read COUNT through the Partner API (`GET /partners/journal-entries`, `GET /partners/chart-of-accounts?includeBalances=true`), check the pull against `systemBalance`, tie out, and hand reviewed corrections to `POST /partners/journal-entries/bulk`. `count_api.py` reads and writes those documented field names (`journalLinkUuid`, `amountDebit`, `amountCredit`, `accountUuid`, `refNumber`, `accountNumber`, `systemBalance`) from local fixtures in `fixtures/count-api/`. The engine could run after every migration and give the migration team a ranked worklist instead of a spreadsheet.

## Honest limits

- Faults come from a seeded simulator on a public synthetic ledger, not from real client conversions.
- COUNT is offline fixtures; the list envelope (`data`, `hasMore`) is assumed, as the public page doesn't show it.
- One fault per entry. Two faults on one entry come out as missing plus unsupported entry (the fix is still right).
- The import-order signal assumes COUNT creates entries roughly in export order.

## Data

DIB General Ledger Data, Jan Gronewald, Sebastian Stephan, Alexander Rombach, Peter Fettke, v2, Zenodo 2026, [doi:10.5281/zenodo.22014653](https://doi.org/10.5281/zenodo.22014653), CC BY 4.0. See `data/dib/ATTRIBUTION.md`. Code: MIT.
