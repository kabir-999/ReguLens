import type { DiffOp } from "@/types";

/** Word-level diff (LCS). Capped to keep it O(n*m) bounded for long clauses. */
export function wordDiff(a: string, b: string, cap = 1500): DiffOp[] {
  const aw = a.split(/\s+/).filter(Boolean).slice(0, cap);
  const bw = b.split(/\s+/).filter(Boolean).slice(0, cap);
  const n = aw.length;
  const m = bw.length;
  const dp: Uint16Array[] = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = aw[i] === bw[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const ops: DiffOp[] = [];
  const push = (op: DiffOp["op"], w: string) => {
    const last = ops[ops.length - 1];
    if (last && last.op === op) last.text += ` ${w}`;
    else ops.push({ op, text: w });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (aw[i] === bw[j]) { push("equal", aw[i]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) push("delete", aw[i++]);
    else push("insert", bw[j++]);
  }
  while (i < n) push("delete", aw[i++]);
  while (j < m) push("insert", bw[j++]);
  return ops;
}
