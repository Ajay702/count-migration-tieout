import { useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowDown, Check, CircleAlert } from "lucide-react";
import raw from "@/data/results.json";
import type { Results } from "@/lib/types";
import { TYPE_LABEL } from "@/lib/types";
import { Heatmap } from "@/components/Heatmap";
import { FindingsExplorer } from "@/components/FindingsExplorer";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { money, pct } from "@/lib/utils";

const data = raw as unknown as Results;

function Section({ id, step, title, lead, children }: { id: string; step: string; title: string; lead?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section id={id} className="border-t border-line py-12">
      <div className="mx-auto max-w-[1100px] px-6">
        <div className="mb-1 text-[13px] text-faint">{step}</div>
        <h2 className="text-[22px] font-semibold tracking-[-0.01em]">{title}</h2>
        {lead && <p className="mt-2 max-w-[760px] text-[15px] text-muted">{lead}</p>}
        <div className="mt-6">{children}</div>
      </div>
    </section>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <div className="border-l border-line pl-4">
      <div className="num text-[26px] font-medium leading-tight">{value}</div>
      <div className="mt-1 text-[14px] text-muted">{label}</div>
    </div>
  );
}

export default function App() {
  if (!data?.showcase) {
    return (
      <div className="mx-auto max-w-[700px] px-6 py-24 text-muted">
        No results found. Run <code className="num">python3 engine/eval.py</code> to generate <code className="num">web/src/data/results.json</code>.
      </div>
    );
  }
  return <Page />;
}

function Page() {
  const s = data.summary;
  const sc = data.showcase;
  const hm = sc.heatmap;
  const acctName = useMemo(() => {
    const m: Record<string, string> = {};
    hm.accounts.forEach((a) => (m[a.number] = a.name));
    return (n: string) => m[n] ?? "";
  }, [hm.accounts]);

  const [cell, setCell] = useState<string | null>(null);
  const [fixed, setFixed] = useState(false);

  const pickCell = (k: string | null) => {
    setCell(k);
    if (k) document.getElementById("fix")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const hiddenPair = sc.findings.filter((f) => f.hiddenFromTb);

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-panel">
        <div className="mx-auto flex h-12 max-w-[1100px] items-center justify-between px-6 text-[14px]">
          <span className="font-medium">Migration tie-out</span>
          <span className="text-muted">Unofficial demo for COUNT, built from public information</span>
        </div>
      </header>

      {/* 1. What this is */}
      <section className="mx-auto max-w-[1100px] px-6 pt-16 pb-14">
        <div className="text-[14px] text-muted">QuickBooks Online to COUNT conversions</div>
        <h1 className="mt-3 max-w-[900px] text-[34px] font-semibold leading-[1.2] tracking-[-0.015em]">
          Prove a converted ledger ties to the penny, and find the exact entries behind every difference.
        </h1>
        <p className="mt-4 max-w-[760px] text-[16px] text-muted">
          Intuit retires QuickBooks Online Accountant on 31 December 2026, so firms are moving whole client books now. After each
          conversion someone ties the new ledger to the old one in a spreadsheet. That diff says which account is off in which
          month. It doesn't say which of thousands of entries caused it. This engine does, and writes the correcting journal.
        </p>
        <div className="mt-10 grid max-w-[900px] grid-cols-3 gap-8">
          <Stat value={pct(s.recall)} label={`of ${s.faults.toLocaleString()} injected conversion faults traced to the exact entry`} />
          <Stat value={`${Math.round(s.inspect_reduction)}x`} label="fewer entries to inspect than the account-by-month diff" />
          <Stat value={String(s.clean_findings)} label={`false findings on ${s.seeds} clean conversions of a 256k-line ledger`} />
        </div>
        <div className="mt-10">
          <Button onClick={() => document.getElementById("problem")?.scrollIntoView({ behavior: "smooth" })}>
            Walk through one conversion <ArrowDown />
          </Button>
        </div>
      </section>

      {/* 2. Problem */}
      <Section
        id="problem"
        step="1 · The problem"
        title="A trial-balance diff shows where the books differ, not why"
        lead={
          <>
            One conversion of the DIB general ledger ({sc.ledger.entries.toLocaleString()} entries, {sc.ledger.lines.toLocaleString()} lines,{" "}
            {sc.ledger.months.length} months) with 200 seeded faults. This is the manual check: COUNT minus QuickBooks, by account and month.
          </>
        }
      >
        <div className="grid grid-cols-[auto_1fr] gap-10">
          <Heatmap accounts={hm.accounts} months={hm.months} values={hm.before} cellFindings={hm.cellFindings} selected={cell} onSelect={pickCell} />
          <div className="space-y-6 pt-6">
            <div>
              <div className="num text-[22px] font-medium">{sc.baseline.flaggedCells}</div>
              <div className="text-[14px] text-muted">account-months off</div>
            </div>
            <div>
              <div className="num text-[22px] font-medium">{sc.baseline.entriesToInspect.toLocaleString()}</div>
              <div className="text-[14px] text-muted">entries post to those cells, on both sides. That is what someone would read to find 200 faults.</div>
            </div>
            <div>
              <div className="num text-[22px] font-medium">{hiddenPair.length}</div>
              <div className="text-[14px] text-muted">faults the diff can't see at all: a missing entry and a duplicate of the same amount cancel out.</div>
            </div>
          </div>
        </div>
      </Section>

      {/* 3. The fix working */}
      <Section
        id="fix"
        step="2 · The engine"
        title="Every difference is pinned to entries, typed, and given a correcting journal"
        lead="Entries are matched one to one with a min-cost assignment that tolerates merged accounts, re-split lines, new IDs and small date moves. What is left gets a type, the exact entry IDs and a fix."
      >
        <FindingsExplorer findings={sc.findings} cell={cell} onClearCell={() => setCell(null)} accountName={acctName} />
        <p className="mt-3 text-[13px] text-faint">
          Ignored as harmless on this run: {sc.benign.split?.toLocaleString()} re-split lines, {sc.benign.jitter?.toLocaleString()} entries
          re-dated within their month, {sc.benign.consolidated} same-day batches consolidated, {sc.benign.ref_dropped?.toLocaleString()} lost
          document numbers.
        </p>
      </Section>

      {/* 4. Result */}
      <Section
        id="result"
        step="3 · The result"
        title="Post the corrections and every account-month ties to 0.00"
        lead={`${sc.afterFix.corrections} correcting journals, then the full tie-out runs again from scratch.`}
      >
        <div className="mb-5 flex items-center justify-between">
          <Tabs value={fixed ? "after" : "before"} onValueChange={(v) => setFixed(v === "after")}>
            <TabsList>
              <TabsTrigger value="before">Before corrections</TabsTrigger>
              <TabsTrigger value="after">After corrections</TabsTrigger>
            </TabsList>
          </Tabs>
          <AnimatePresence mode="wait">
            {fixed ? (
              <motion.div key="ok" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="flex items-center gap-2 rounded-md border border-good/30 bg-good-soft px-3 py-1.5 text-[14px] text-good">
                <Check className="size-4" /> Ties to the penny · {sc.afterFix.openFindings} open findings · {sc.afterFix.nonzeroCells} cells off
              </motion.div>
            ) : (
              <motion.div key="bad" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="flex items-center gap-2 rounded-md border border-bad/30 bg-bad-soft px-3 py-1.5 text-[14px] text-bad">
                <CircleAlert className="size-4" /> Does not tie · {sc.findings.length} findings · {sc.baseline.flaggedCells} cells off
              </motion.div>
            )}
          </AnimatePresence>
        </div>
        <div className="grid grid-cols-[auto_1fr] gap-10">
          <Heatmap compact accounts={hm.accounts} months={hm.months} values={fixed ? hm.after : hm.before} zeroLabel="Every account-month is 0.00 against QuickBooks." />
          <div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Checklist control</TableHead>
                  <TableHead className="text-right">Difference</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(fixed ? sc.controlsAfter : sc.controlsBefore).map((c) => (
                  <TableRow key={c.control}>
                    <TableCell className="text-[14px]">{c.control}</TableCell>
                    <TableCell className={`num text-right text-[14px] ${c.diff ? "text-bad" : "text-good"}`}>{c.diff ? money(c.diff, { sign: true }) : "0.00"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <p className="mt-4 text-[13px] text-muted">
              Clean conversion, same noise and no faults: {sc.clean.findings} findings, {sc.clean.nonzeroCells} cells off, certified.
            </p>
          </div>
        </div>
      </Section>

      {/* 5. Measured */}
      <Section
        id="measured"
        step="4 · Measured"
        title={`Measured on ${s.seeds} seeded conversions, ${s.faults.toLocaleString()} labelled faults`}
        lead="A fault counts as found only if the engine names the right type and the exact source and COUNT entry IDs. Intervals are Wilson 95%."
      >
        <div className="grid grid-cols-[1fr_340px] gap-10">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Fault type</TableHead>
                <TableHead className="text-right">Found exactly</TableHead>
                <TableHead className="text-right">Recall</TableHead>
                <TableHead className="text-right">95% interval</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {Object.entries(s.per_type).map(([t, v]) => (
                <TableRow key={t}>
                  <TableCell className="text-[14px]">{TYPE_LABEL[t as keyof typeof TYPE_LABEL]}</TableCell>
                  <TableCell className="num text-right text-[14px]">{v.exact}/{v.n}</TableCell>
                  <TableCell className="num text-right text-[14px]">{pct(v.recall)}</TableCell>
                  <TableCell className="num text-right text-[14px] text-muted">{pct(v.recall_ci[0])} to {pct(v.recall_ci[1])}</TableCell>
                </TableRow>
              ))}
              <TableRow>
                <TableCell className="text-[14px] font-medium">All</TableCell>
                <TableCell className="num text-right text-[14px] font-medium">{Object.values(s.per_type).reduce((a, v) => a + v.exact, 0)}/{s.faults}</TableCell>
                <TableCell className="num text-right text-[14px] font-medium">{pct(s.recall)}</TableCell>
                <TableCell className="num text-right text-[14px] text-muted">{pct(s.recall_ci[0])} to {pct(s.recall_ci[1])}</TableCell>
              </TableRow>
            </TableBody>
          </Table>
          <div className="space-y-5 text-[14px]">
            <div>
              <div className="text-muted">Entries to read per fault</div>
              <div className="mt-1 flex items-baseline gap-3">
                <span className="num text-[22px] font-medium">{s.engine_inspect_per_fault.mean.toFixed(2)}</span>
                <span className="text-muted">vs <span className="num">{Math.round(s.baseline_inspect_per_fault.mean).toLocaleString()}</span> with the diff</span>
              </div>
            </div>
            <Row k="Findings that are real faults" v={pct(s.precision)} />
            <Row k="Variance explained" v={pct(s.explained_min, 2)} />
            <Row k="Cells off after corrections" v={String(s.after_fix_nonzero_cells)} />
            <Row k="False findings, clean runs" v={String(s.clean_findings)} />
            <Row k="Tie-out time, 256k lines" v={`${s.runtime_s.mean.toFixed(1)} s`} />
            <div className="border-t border-line pt-4 text-[13px] text-muted">
              Misses ({s.misses.length}):{" "}
              {s.misses.filter((m) => m.reported_as).length} were reported on an identical twin entry (same day, item, amount, no surviving
              document number), so the fix is the same; {s.misses.filter((m) => !m.reported_as).length} was not reported.
              {s.ablation_no_order && (
                <> Without the import-order signal recall drops to {pct(s.ablation_no_order.recall)} and clean runs show {s.ablation_no_order.clean_findings} false findings.</>
              )}
            </div>
          </div>
        </div>
      </Section>

      {/* 6. Fit and limits */}
      <Section id="fit" step="5 · Fit" title="How it would plug into COUNT, and what it doesn't do yet">
        <div className="grid grid-cols-2 gap-12 text-[14px] leading-relaxed">
          <div>
            <h3 className="mb-2 font-medium">Plugs in after each migration</h3>
            <ul className="space-y-2 text-muted">
              <li>Reads the QuickBooks Journal export and the account mapping the migration team already builds.</li>
              <li>
                Reads COUNT through the Partner API: <span className="num text-ink">GET /partners/journal-entries</span> and{" "}
                <span className="num text-ink">/partners/chart-of-accounts?includeBalances=true</span>, and checks the pull against{" "}
                <span className="num text-ink">systemBalance</span> first.
              </li>
              <li>
                Proposed corrections are Partner API journal shapes, ready for review and{" "}
                <span className="num text-ink">POST /partners/journal-entries/bulk</span>.
              </li>
              <li>Pure Python standard library, no model calls. One conversion ties out in under two seconds.</li>
            </ul>
          </div>
          <div>
            <h3 className="mb-2 font-medium">Honest limits</h3>
            <ul className="space-y-2 text-muted">
              <li>Faults are injected by a simulator into a public synthetic ledger, not taken from real client conversions.</li>
              <li>The COUNT side is offline fixtures in the documented field names; the list envelope is assumed.</li>
              <li>One fault per entry. Two faults on the same entry stay as missing plus unsupported entry, with a correct fix.</li>
              <li>Identical same-day entries with no document number can't be told apart; the fix is still right.</li>
            </ul>
          </div>
        </div>
      </Section>

      <footer className="border-t border-line py-8">
        <div className="mx-auto max-w-[1100px] px-6 text-[13px] text-faint">
          Data: DIB General Ledger Data, Gronewald, Stephan, Rombach and Fettke, Data in Brief (2026), Zenodo record 22014653, CC BY 4.0.
          Unofficial demo, not affiliated with COUNT or Intuit. COUNT and QuickBooks are named for reference only.
        </div>
      </footer>
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-4 border-t border-line pt-3">
      <span className="text-muted">{k}</span>
      <span className="num">{v}</span>
    </div>
  );
}
