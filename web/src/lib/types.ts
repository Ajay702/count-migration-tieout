export type FaultType =
  | "missing"
  | "duplicate"
  | "wrong_account"
  | "sign_flip"
  | "transposition"
  | "period_shift"
  | "rounding"
  | "ob_plug"
  | "extra";

export interface EntrySide {
  id: string;
  ref: string;
  date: string;
  memo: string;
  kind: "source" | "target";
  lines: { account: string; debit: string; credit: string }[];
}

export interface Journal {
  date: string;
  refNumber: string;
  descriptionEntry: string;
  lines: { account: string; accountName: string; amountDebit: string | null; amountCredit: string | null; cents: number }[];
}

export interface Finding {
  id: string;
  type: FaultType;
  amount: string;
  amountCents: number;
  explanation: string;
  source: EntrySide[];
  target: EntrySide[];
  cells: { account: string; month: string; cents: number; display: string }[];
  correction: Journal[];
  truth: string | null;
  cancels: boolean;
  hiddenFromTb: boolean;
}

export interface Control {
  control: string;
  source: number;
  target: number;
  diff: number;
}

export interface TypeStats {
  n: number;
  detected: number;
  exact: number;
  equiv: number;
  recall: number;
  recall_ci: [number, number];
  detection: number;
}

export interface MeanSd {
  mean: number;
  sd: number;
}

export interface Miss {
  seed: number;
  fault: string;
  type: FaultType;
  source: string | null;
  memo: string;
  date: string | null;
  reported_as: string | null;
  why: string;
}

export interface Results {
  generated: string;
  summary: {
    seeds: number;
    faults: number;
    recall: number;
    recall_ci: [number, number];
    detection: number;
    equiv_recall: number;
    equiv_recall_ci: [number, number];
    precision: number;
    precision_ci: [number, number];
    findings: number;
    false_findings: number;
    explained: MeanSd;
    explained_min: number;
    after_fix_nonzero_cells: number;
    after_fix_all_certified: boolean;
    clean_findings: number;
    clean_all_certified: boolean;
    baseline_inspect_per_fault: MeanSd;
    engine_inspect_per_fault: MeanSd;
    inspect_reduction: number;
    baseline_visible: MeanSd;
    baseline_hidden_total: number;
    baseline_flagged_cells: MeanSd;
    runtime_s: MeanSd;
    runtime_max_s: number;
    per_type: Record<string, TypeStats>;
    misses: Miss[];
    ablation_no_order: { recall: number; recall_ci: [number, number]; false_findings: number; clean_findings: number } | null;
  };
  showcase: {
    seed: number;
    ledger: { entries: number; lines: number; months: string[]; first: string; last: string; target_entries: number; target_lines: number };
    mapping: { source: string; target: string; targetName: string; merged: boolean }[];
    benign: Record<string, number>;
    heatmap: {
      accounts: { number: string; name: string }[];
      months: string[];
      before: Record<string, number>;
      after: Record<string, number>;
      cellFindings: Record<string, string[]>;
    };
    baseline: { flaggedCells: number; entriesToInspect: number; sourceEntries: number; targetEntries: number };
    findings: Finding[];
    controlsBefore: Control[];
    controlsAfter: Control[];
    afterFix: { openFindings: number; nonzeroCells: number; certified: boolean; corrections: number };
    clean: { findings: number; certified: boolean; benign: Record<string, number>; nonzeroCells: number; consolidations: number };
    timings: Record<string, number>;
  };
}

export const TYPE_LABEL: Record<FaultType, string> = {
  missing: "Missing entry",
  duplicate: "Duplicate",
  wrong_account: "Wrong account",
  sign_flip: "Sign flip",
  transposition: "Transposed digits",
  period_shift: "Wrong period",
  rounding: "Rounding",
  ob_plug: "Opening balance plug",
  extra: "Unsupported entry",
};
