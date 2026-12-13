import { useState } from "react";
import { cn, money, monthLabel } from "@/lib/utils";

interface Props {
  accounts: { number: string; name: string }[];
  months: string[];
  values: Record<string, number>;
  cellFindings?: Record<string, string[]>;
  selected?: string | null;
  onSelect?: (key: string | null) => void;
  zeroLabel?: string;
  compact?: boolean;
}

const CELL = 24;

function shade(cents: number, max: number) {
  if (!cents) return undefined;
  // log scale so a 2-cent rounding cell is visible next to a 40k duplicate
  const t = Math.log10(1 + Math.abs(cents)) / Math.log10(1 + max);
  const a = 0.12 + 0.78 * t;
  return `rgba(22, 24, 29, ${a.toFixed(3)})`;
}

export function Heatmap({ accounts, months, values, cellFindings, selected, onSelect, zeroLabel, compact }: Props) {
  const [hover, setHover] = useState<string | null>(null);
  const max = Math.max(1, ...Object.values(values).map((v) => Math.abs(v)));
  const focus = hover ?? selected ?? null;
  const [fa, fm] = focus ? focus.split("|") : [null, null];
  const acct = accounts.find((a) => a.number === fa);
  const nonzero = Object.values(values).filter(Boolean).length;

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="border-separate" style={{ borderSpacing: 2 }}>
          <thead>
            <tr>
              <th />
              {months.map((m, i) => (
                <th key={m} className="h-6 text-[11px] font-normal text-faint" style={{ width: CELL }}>
                  {i % 3 === 0 ? monthLabel(m).split(" ")[0] : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {accounts.map((a) => (
              <tr key={a.number}>
                <td className="whitespace-nowrap pr-3 text-[13px] text-muted" title={a.name}>
                  <span className="num text-faint">{a.number}</span>
                  {!compact && <> {a.name}</>}
                </td>
                {months.map((m) => {
                  const key = `${a.number}|${m}`;
                  const v = values[key] ?? 0;
                  const isSel = selected === key;
                  return (
                    <td key={m} className="p-0">
                      <button
                        type="button"
                        aria-label={`${a.name} ${m}`}
                        disabled={!onSelect || !v}
                        onMouseEnter={() => setHover(key)}
                        onMouseLeave={() => setHover(null)}
                        onClick={() => onSelect?.(isSel ? null : key)}
                        className={cn(
                          "block rounded-[3px] transition-[outline-color] outline-2 outline-offset-1 outline-transparent",
                          v ? "cursor-pointer" : "cursor-default",
                          isSel && "outline-accent",
                        )}
                        style={{ width: CELL, height: 19, background: shade(v, max) ?? "#f1efea" }}
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
            <tr>
              <td />
              {months.map((m, i) => (
                <td key={m} className="pt-1 text-center text-[11px] text-faint">
                  {i % 12 === 0 ? m.slice(0, 4) : ""}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <div className="mt-2 h-6 text-[13px] text-muted">
        {focus && acct ? (
          <span>
            <span className="text-ink">{acct.number} {acct.name}</span>, {monthLabel(fm!)}:{" "}
            <span className="num text-ink">{money(values[focus] ?? 0, { sign: true })}</span>
            {cellFindings && (cellFindings[focus]?.length ?? 0) > 0 && (
              <span> · {cellFindings[focus].length} finding{cellFindings[focus].length > 1 ? "s" : ""}</span>
            )}
          </span>
        ) : nonzero ? (
          <span>Darker means a larger difference. Hover a cell for the amount{onSelect ? ", click to see the entries behind it" : ""}.</span>
        ) : (
          <span>{zeroLabel ?? "Every cell is 0.00."}</span>
        )}
      </div>
    </div>
  );
}
