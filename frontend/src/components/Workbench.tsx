import { useState, useEffect } from "react";
import { X, BookOpen, Activity } from "lucide-react";
import { Monitor } from "./Monitor";
import "./workbench.css";

type Base = {
  base_id: string;
  name: string;
  repository?: string;
  sha?: string;
  documents: { name: string; chunks: number }[];
};
type Results = {
  method: string;
  warning?: string;
  hits: {
    name: string;
    start: number;
    end: number;
    page?: number;
    text: string;
    url?: string;
    score: number;
    symbol?: string;
  }[];
};
export type View = "knowledge" | "monitor";

async function api(path = "", init?: RequestInit) {
  const res = await fetch("/api/knowledge" + path, init);
  if (!res.ok) throw new Error(String((await res.json()).detail || res.status));
  return res.json();
}
function Library({ send }: { send: (s: string) => void }) {
  const [bases, setBases] = useState<Base[]>([]),
    [id, select] = useState(""),
    [name, setName] = useState("");
  const [query, setQuery] = useState(""),
    [mode, setMode] = useState("hybrid"),
    [rerank, toggle] = useState(false);
  const [results, setResults] = useState<Results>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState("Loading…");
  const base = bases.find((b) => b.base_id === id);
  async function run(message: string, fn: () => Promise<void>) {
    setError("");
    setBusy(message);
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy("");
    }
  }
  async function reload(preferred = "") {
    const { bases }: { bases: Base[] } = await api();
    setBases(bases);
    select(preferred || bases[0]?.base_id || "");
    setResults(undefined);
  }
  useEffect(() => {
    void run("Loading…", () => reload());
  }, []);
  const src = (file: string) =>
    "/api/knowledge/" + id + "/source?name=" + encodeURIComponent(file);
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {busy && (
        <div role="status">
          {busy}
          <progress />
        </div>
      )}
      <fieldset
        disabled={!!busy}
        className="grid min-w-0 gap-6 md:grid-cols-[260px_1fr]"
      >
        <aside>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void run("Creating…", async () => {
                const b = await api("", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ name }),
                });
                await reload(b.base_id);
                setName("");
              });
            }}
          >
            <label>New collection</label>
            <div className="flex gap-1">
              <input
                required
                placeholder="Collection name"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <button>Create</button>
            </div>
          </form>
          <h3>Collections · {bases.length}</h3>
          {bases.map((b) => (
            <button
              key={b.base_id}
              className="block w-full text-left mb-1"
              aria-pressed={id === b.base_id}
              onClick={() => {
                select(b.base_id);
                setResults(undefined);
                setError("");
              }}
            >
              {b.name} · {b.documents.length}
            </button>
          ))}
        </aside>
        {!base ? (
          <article>
            <BookOpen />
            <h2>Connect a source</h2>Create a collection and upload a document,
            or run <code>/deep yemuxi/AgentFlow</code> in chat to index a public
            repository.
          </article>
        ) : (
          <section className="min-w-0">
            <div className="flex justify-between gap-2 items-center">
              <h2>{base.name}</h2>
              <button
                onClick={() => {
                  if (confirm("Delete this index and its documents?"))
                    void run("Deleting…", async () => {
                      await api("/" + id, { method: "DELETE" });
                      await reload();
                    });
                }}
              >
                Delete
              </button>
            </div>
            {base.repository ? (
              <div>
                {base.sha?.slice(0, 10)} · Download report{" "}
                {["html", "md"].map((f) => (
                  <a
                    className="mr-2"
                    key={f}
                    href={"/api/knowledge/" + id + "/report?format=" + f}
                  >
                    {f.toUpperCase()}
                  </a>
                ))}
              </div>
            ) : (
              <label>
                Upload or replace by name · 2 MiB max
                <input
                  className="block my-2"
                  type="file"
                  accept=".pdf,.docx,.txt,.md,.json,.csv,.py,.js,.ts,.tsx,.jsx"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) {
                      const data = new FormData();
                      data.set("file", file);
                      void run("Uploading and indexing…", async () => {
                        await api("/" + id + "/documents", {
                          method: "POST",
                          body: data,
                        });
                        await reload(id);
                      });
                    }
                  }}
                />
              </label>
            )}
            <details>
              <summary>Indexed documents · {base.documents.length}</summary>
              {base.documents.map((d) => (
                <div key={d.name}>
                  <a target="_blank" rel="noreferrer" href={src(d.name)}>
                    {d.name}
                  </a>{" "}
                  · {d.chunks} chunks
                </div>
              ))}
            </details>
            <h3>Find evidence</h3>
            <form
              className="flex flex-wrap gap-2 items-center"
              onSubmit={(e) => {
                e.preventDefault();
                setResults(undefined);
                void run("Retrieving…", async () =>
                  setResults(
                    await api(
                      "/" +
                        id +
                        "/search?" +
                        new URLSearchParams({
                          q: query,
                          mode,
                          rerank: String(rerank),
                        }),
                    ),
                  ),
                );
              }}
            >
              <input
                required
                value={query}
                placeholder="Search documents and source code"
                onChange={(e) => {
                  setResults(undefined);
                  setQuery(e.target.value);
                }}
              />
              <select
                aria-label="Retrieval method"
                value={mode}
                onChange={(e) => {
                  setMode(e.target.value);
                  setResults(undefined);
                }}
              >
                {["hybrid", "bm25", "dense"].map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
              <label>
                <input
                  type="checkbox"
                  checked={rerank}
                  onChange={() => {
                    toggle(!rerank);
                    setResults(undefined);
                  }}
                />{" "}
                Rerank
              </label>
              <button aria-pressed="true">Preview</button>
              <button
                type="button"
                disabled={!query.trim()}
                onClick={() => send("/kb " + id + " " + query)}
              >
                Ask in chat
              </button>
            </form>
            {results && (
              <>
                <h3>
                  {results.method} · {results.hits.length} hits
                </h3>
                {results.warning}
                {!results.hits.length && "Insufficient evidence."}
                {results.hits.map((h, i) => (
                  <article key={i}>
                    <a
                      target="_blank"
                      rel="noreferrer"
                      href={
                        h.url?.startsWith("https://github.com/")
                          ? h.url
                          : src(h.name)
                      }
                    >
                      {h.name} {h.page ? "p." + h.page : ""} L{h.start}–{h.end}
                    </a>{" "}
                    · {h.score.toFixed(4)}
                    <pre>{h.text}</pre>
                  </article>
                ))}
              </>
            )}
          </section>
        )}
      </fieldset>
    </>
  );
}

export function Workbench({
  view,
  close,
  send,
}: {
  view: View;
  close: () => void;
  send: (s: string) => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);
  return (
    <div
      className="workbench fixed inset-0 z-50 overflow-y-auto bg-slate-950"
      role="dialog"
      aria-modal="true"
    >
      <main className="max-w-6xl mx-auto px-4 sm:px-8 pb-12">
        <header className="flex items-center gap-3 py-6 border-b border-slate-800 mb-7">
          {view === "knowledge" ? <BookOpen /> : <Activity />}
          <h2>{view === "knowledge" ? "Knowledge base" : "Run monitor"}</h2>
          <button className="ml-auto" aria-label="Back to chat" onClick={close}>
            <X size={17} />
          </button>
        </header>
        {view === "knowledge" ? <Library send={send} /> : <Monitor />}
      </main>
    </div>
  );
}
