import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { X } from "lucide-react";
import type { EntrySide, FaultType, Finding, Journal } from "@/lib/types";
import { TYPE_LABEL } from "@/lib/types";
import { cn, money, monthLabel } from "@/lib/utils";

interface Props {
  findings: Finding[];
  cell: string | null;
  onClearCell: () => void;
  accountName: (n: string) => string;
}

const ORDER: FaultType[] = ["missing", "duplicate", "wrong_account", "sign_flip", "transposition", "period_shift", "rounding", "ob_plug", "extra"];

export function FindingsExplorer({ findings, cell, onClearCell, accountName }: Props) {
  const [type, setType] = useState<FaultType | "all">("all");
  const counts = useMemo(() => {
    const c: Partial<Record<FaultType, number>> = {};
    findings.forEach((f) => (c[f.type] = (c[f.type] ?? 0) + 1));
    return c;
  }, [findings]);

  const shown = useMemo(() => {
    let xs = findings;
    if (cell) {
      const [a, m] = cell.split("|");
      xs = xs.filter((f) => f.cells.some((c) => c.account === a && c.month === m));
    }
    if (type !== "all") xs = xs.filter((f) => f.type === type);
    return xs;
  }, [findings, cell, type]);

  const [selId, setSelId] = useState<string | null>(findings[0]?.id ?? null);
  useEffect(() => {
    if (!shown.find((f) => f.id === selId)) setSelId(shown[0]?.id ?? null);
  }, [shown, selId]);
  const sel = shown.find((f) => f.id === selId) ?? null;

  const [ca, cm] = cell ? cell.split("|") : [null, null];

  return (
    <div className="grid grid-cols-[350px_1fr] overflow-hidden rounded-lg border border-line bg-panel" style={{ height: 500 }}>
      <div className="flex min-h-0 flex-col border-r border-line">
        <div className="flex items-center gap-2 border-b border-line px-4 py-3">
          <label className="sr-only" htmlFor="type">Finding type</label>
          <select
            id="type"
            value={type}
            onChange={(e) => setType(e.target.value as FaultType | "all")}
            className="h-8 flex-1 rounded-md border border-line bg-panel px-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <option value="all">All types ({findings.length})</option>
            {ORDER.filter((t) => counts[t]).map((t) => (
              <option key={t} value={t}>
                {TYPE_LABEL[t]} ({counts[t]})
              </option>
            ))}
          </select>
        </div>
        {cell && (
          <div className="flex items-center justify-between gap-2 border-b border-line bg-accent-soft px-4 py-2 text-[13px]">
            <span>
              Cell <span className="font-medium">{ca} {accountName(ca!)}</span>, {monthLabel(cm!)}
            </span>
            <button onClick={onClearCell} className="inline-flex items-center gap-1 text-accent hover:underline">
              <X className="size-3.5" /> Clear
            </button>
          </div>
        )}
        <ul className="min-h-0 flex-1 overflow-y-auto">
          {shown.length === 0 && <li className="px-4 py-6 text-sm text-muted">No findings match this filter.</li>}
          {shown.map((f) => (
            <li key={f.id}>
              <button
                onClick={() => setSelId(f.id)}
                className={cn(
                  "block w-full border-b border-line px-4 py-2.5 text-left transition-colors hover:bg-paper",
                  f.id === selId && "bg-paper shadow-[inset_2px_0_0_var(--color-accent)]",
                )}
              >
                <div className="flex items-baseline justify-between gap-3">
                  <span className="text-[13px] font-medium">{TYPE_LABEL[f.type]}</span>
                  <span className="num text-[13px] text-muted">{f.amount}</span>
                </div>
                <div className="truncate text-[13px] text-muted">{f.explanation}</div>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="min-h-0 overflow-y-auto">
        <AnimatePresence mode="wait">
          {sel ? (
            <motion.div
              key={sel.id}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.12 }}
              className="px-6 py-5"
            >
              <Detail f={sel} accountName={accountName} />
            </motion.div>
          ) : (
            <div className="px-6 py-6 text-sm text-muted">Select a finding.</div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}

function Detail({ f, accountName }: { f: Finding; accountName: (n: string) => string }) {
  return (
    <div className="space-y-5">
      <div>
        <div className="text-[13px] text-faint">
          {TYPE_LABEL[f.type]} · finding <span className="num">{f.id}</span>
          {f.truth && <> · matches injected fault <span className="num">{f.truth}</span></>}
        </div>
        <p className="mt-1 text-[15px]">{f.explanation}</p>
        {f.hiddenFromTb && (
          <p className="mt-2 text-[13px] text-bad">
            This one cancels against another fault in the same account-months, so the trial-balance diff shows nothing.
          </p>
        )}
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Side title="QuickBooks (source)" entries={f.source} empty={f.type === "ob_plug" || f.type === "extra" ? "No source entry." : ""} />
        <Side
          title="COUNT (migrated)"
          entries={f.target}
          empty={f.type === "missing" ? "Not in COUNT." : ""}
          note={f.type === "duplicate" ? "Second copy, created later" : undefined}
        />
      </div>
      <div>
        <h4 className="mb-2 text-[13px] font-medium">Correcting journal</h4>
        <div className="space-y-3">
          {f.correction.map((j, i) => (
            <JournalTable key={i} j={j} />
          ))}
        </div>
      </div>
      <div className="text-[13px] text-muted">
        Clears {f.cells.length} account-month{f.cells.length > 1 ? "s" : ""}:{" "}
        {f.cells.map((c, i) => (
          <span key={i}>
            {i > 0 && ", "}
            <span title={accountName(c.account)}>{c.account}</span> {monthLabel(c.month)}{" "}
            <span className="num">{money(c.cents, { sign: true })}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

function Side({ title, entries, empty, note }: { title: string; entries: EntrySide[]; empty: string; note?: string }) {
  return (
    <div className="rounded-md border border-line">
      <div className="border-b border-line px-3 py-2 text-[13px] font-medium">{title}</div>
      {entries.length === 0 ? (
        <div className="px-3 py-4 text-[13px] text-muted">{empty}</div>
      ) : (
        entries.map((e) => (
          <div key={e.id} className="px-3 py-2">
            <div className="mb-1 flex justify-between text-[12px] text-faint">
              <span className="num">{e.date}</span>
              <span className="num truncate pl-2">{e.kind === "source" ? e.ref : e.id.slice(0, 8)}</span>
            </div>
            <div className="mb-1 text-[13px]">{e.memo || <span className="text-faint">No memo</span>}</div>
            {note && <div className="mb-1 text-[12px] text-faint">{note}</div>}
            <table className="w-full table-fixed text-[13px]">
              <colgroup>
                <col />
                <col className="w-[76px]" />
                <col className="w-[76px]" />
              </colgroup>
              <tbody>
                {e.lines.map((l, i) => (
                  <tr key={i}>
                    <td className="truncate py-0.5 pr-2 text-muted" title={l.account}>{l.account}</td>
                    <td className="num py-0.5 text-right">{l.debit}</td>
                    <td className="num py-0.5 pl-2 text-right">{l.credit}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))
      )}
    </div>
  );
}

function JournalTable({ j }: { j: Journal }) {
  return (
    <div className="rounded-md border border-line">
      <div className="flex justify-between border-b border-line px-3 py-2 text-[12px] text-faint">
        <span>
          <span className="num">{j.date}</span> · {j.descriptionEntry}
        </span>
        <span className="num">{j.refNumber}</span>
      </div>
      <table className="w-full text-[13px]">
        <thead>
          <tr className="text-[11px] uppercase tracking-wide text-faint">
            <th className="px-3 pt-1.5 text-left font-medium">Account</th>
            <th className="px-3 pt-1.5 text-right font-medium">Debit</th>
            <th className="px-3 pt-1.5 text-right font-medium">Credit</th>
          </tr>
        </thead>
        <tbody>
          {j.lines.map((l, i) => (
            <tr key={i}>
              <td className="px-3 py-1">{l.accountName}</td>
              <td className="num px-3 py-1 text-right">{l.amountDebit ?? ""}</td>
              <td className="num px-3 py-1 text-right">{l.amountCredit ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
