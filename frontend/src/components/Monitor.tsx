import { useState, useEffect } from "react";
type Span = {
  span_id: string;
  kind: string;
  agent_id: string;
  tool?: string;
  status?: string;
  start_ms: number;
  end_ms: number;
  input_tokens?: number;
  output_tokens?: number;
};
type Run = {
  trace_id: string;
  run_id: string;
  started_at: string;
  model: string;
  strategy: string;
  task_type: string;
  route: string;
  status: string;
  latency_ms: number;
  first_token_ms: number | null;
  total_tokens: number | null;
  cost_usd: number | null;
  complexity: string;
  agents: Record<string, string>;
  spans: Span[];
  retry_count: number;
  failure?: string;
  model_calls: number;
};
function distribution(values: string[]) {
  const counts = new Map<string, number>();
  for (const v of values) counts.set(v, (counts.get(v) || 0) + 1);
  return counts.size
    ? [...counts]
        .sort((a, b) => b[1] - a[1])
        .map(([v, n]) => (
          <div key={v} className="flex gap-2 items-center">
            <span>{v}</span>
            <meter
              className="ml-auto w-16"
              min="0"
              max={values.length}
              value={n}
            />
            {n}
          </div>
        ))
    : "—";
}
function trend(values: (number | null)[]) {
  const peak = Math.max(...values.map((x) => x ?? 0));
  return values.some((x) => x != null) ? (
    <div className="flex gap-px h-12 items-end">
      {[...values].reverse().map((v, i) => (
        <i
          key={i}
          title={v == null ? "Unknown" : String(v)}
          style={{
            height: v == null ? 1 : Math.max(3, (48 * v) / (peak || 1)),
            background: v == null ? "#64748b" : "#818cf8",
            flex: 1,
          }}
        />
      ))}
    </div>
  ) : (
    "Unknown"
  );
}
function download(rows: Run[], csv: boolean) {
  const fields = [
    "started_at",
    "run_id",
    "model",
    "strategy",
    "task_type",
    "route",
    "status",
    "latency_ms",
    "first_token_ms",
    "total_tokens",
    "cost_usd",
    "retry_count",
  ] as const;
  const text = csv
    ? [
        fields.join(","),
        ...rows.map((r) =>
          fields
            .map(
              (k) =>
                '"' +
                String(r[k] ?? "")
                  .replace(/^[=+@\-\s]/, "'$&")
                  .replace(/"/g, '""') +
                '"',
            )
            .join(","),
        ),
      ].join("\r\n")
    : JSON.stringify(rows, null, 2);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([text], { type: csv ? "text/csv" : "application/json" }),
  );
  a.download = "runs." + (csv ? "csv" : "json");
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function Timeline({ run: r }: { run: Run }) {
  return (
    <article>
      <h3>Trace · {r.trace_id.slice(0, 10)}</h3>
      <p>
        Lead → {Object.values(r.agents).join(" + ") || "no delegates"} ·{" "}
        {r.model_calls} model calls · {r.retry_count} retries ·{" "}
        {r.total_tokens ?? "Unknown"} tokens
      </p>
      {r.spans.map((s) => (
        <details key={s.span_id}>
          <summary>
            <span
              className={
                s.agent_id === "lead" ? "text-indigo-300" : "ml-4 text-teal-300"
              }
            >
              {s.agent_id}
            </span>{" "}
            / {s.tool || s.kind} {s.status} · {Math.round(s.start_ms)} ms
            <div className="h-1 rounded bg-slate-800 my-2">
              <div
                className="h-1 bg-indigo-400"
                style={{
                  marginLeft:
                    Math.min(99, (s.start_ms / (r.latency_ms || 1)) * 100) +
                    "%",
                  width:
                    Math.max(
                      0.6,
                      ((s.end_ms - s.start_ms) / (r.latency_ms || 1)) * 100,
                    ) + "%",
                }}
              />
            </div>
          </summary>
          <pre>{JSON.stringify(s, null, 2)}</pre>
        </details>
      ))}
    </article>
  );
}
export function Monitor() {
  const [runs, set] = useState<Run[]>([]),
    [state, note] = useState("Loading…"),
    [filters, change] = useState<Record<string, string>>({}),
    [id, pick] = useState("");
  const load = () => {
    note("Loading…");
    fetch("/api/traces?limit=500")
      .then((r) => {
        if (!r.ok) throw Error("History unavailable");
        return r.json();
      })
      .then((x) => {
        set(x.runs);
        note("");
      })
      .catch((e) => note(String(e)));
  };
  useEffect(load, []);
  const dims = ["model", "task_type", "strategy", "status", "agent"] as const;
  const options = (r: Run, k: (typeof dims)[number]) =>
    k === "agent" ? ["lead", ...Object.values(r.agents)] : [r[k]];
  const rows = runs.filter(
    (r) =>
      dims.every((k) => !filters[k] || options(r, k).includes(filters[k])) &&
      (!filters.since || Date.parse(r.started_at) >= Date.parse(filters.since)),
  );
  const selected = rows.find((r) => r.trace_id === id) || rows[0];
  const latency = rows.map((r) => r.latency_ms).sort((a, b) => a - b);
  const first = rows.flatMap((r) =>
    r.first_token_ms == null ? [] : [r.first_token_ms],
  );
  const avg = (xs: number[]) =>
    xs.length
      ? Math.round(xs.reduce((a, b) => a + b, 0) / xs.length) + " ms"
      : "Unknown";
  return (
    <>
      <div className="flex gap-2 flex-wrap">
        {dims.map((k) => (
          <select
            key={k}
            aria-label={k}
            value={filters[k] || ""}
            onChange={(e) => change({ ...filters, [k]: e.target.value })}
          >
            <option value="">All {k}</option>
            {[...new Set(runs.flatMap((r) => options(r, k)))].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        ))}
        <input
          aria-label="Since"
          type="date"
          onChange={(e) => change({ ...filters, since: e.target.value })}
        />
        <button onClick={load}>Refresh</button>
        {["JSON", "CSV"].map((f) => (
          <button
            key={f}
            disabled={!rows.length}
            onClick={() => download(rows, f === "CSV")}
          >
            {f}
          </button>
        ))}
      </div>
      <p className="my-3">
        Latest 500 runs · 30 days · Completion reflects runtime state. Usage
        requires provider metadata.
      </p>
      {state ||
        (!selected ? (
          "No matching runs. Start a task or adjust filters."
        ) : (
          <>
            <section className="grid grid-cols-2 md:grid-cols-5 gap-3">
              {Object.entries({
                Runs: rows.length,
                Completed:
                  Math.round(
                    (100 *
                      rows.filter((x) => x.status === "completed").length) /
                      rows.length,
                  ) + "%",
                Mean: avg(latency),
                P95:
                  Math.round(latency[Math.ceil(rows.length * 0.95) - 1]) +
                  " ms",
                "First token": avg(first),
              }).map(([k, v]) => (
                <div key={k}>
                  <label>{k}</label>
                  <h2>{v}</h2>
                </div>
              ))}
            </section>
            <section className="grid sm:grid-cols-2 lg:grid-cols-4 gap-x-6 my-5">
              {Object.entries({
                Routes: rows.map((r) => r.route),
                Complexity: rows.map((r) => r.complexity),
                Agents: rows.flatMap((r) => options(r, "agent")),
                Tools: rows.flatMap((r) =>
                  r.spans.flatMap((s) =>
                    s.kind === "tool_start" && s.tool ? [s.tool] : [],
                  ),
                ),
                Exceptions: rows.flatMap((r) => (r.failure ? [r.failure] : [])),
                Retries: rows.map((r) => String(r.retry_count)),
              }).map(([k, list]) => (
                <div key={k}>
                  <h3>{k}</h3>
                  {distribution(list)}
                </div>
              ))}
              <div>
                <h3>Tokens</h3>
                {trend(rows.map((r) => r.total_tokens))}
              </div>
              <div>
                <h3>Estimated cost · USD</h3>
                {trend(rows.map((r) => r.cost_usd))}
              </div>
            </section>
            <div className="grid gap-5 md:grid-cols-[2fr_3fr]">
              <div className="max-h-[540px] overflow-auto">
                <h3>Recent runs</h3>
                {rows.map((r) => (
                  <button
                    key={r.trace_id}
                    className="w-full text-left mb-1"
                    aria-pressed={r === selected}
                    onClick={() => pick(r.trace_id)}
                  >
                    {new Date(r.started_at).toLocaleString()} · {r.status}
                    <br />
                    {r.route} · {Math.round(r.latency_ms)} ms
                  </button>
                ))}
              </div>
              <Timeline key={selected.trace_id} run={selected} />
            </div>
          </>
        ))}
    </>
  );
}
