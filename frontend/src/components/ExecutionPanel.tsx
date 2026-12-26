import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Check,
  CheckCircle2,
  Circle,
  Clock,
  Copy,
  Download,
  FileCode2,
  FileImage,
  FileText,
  FolderOpen,
  GitBranch,
  History,
  Layers,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Upload,
  Wrench,
  X,
  XCircle,
  Cpu,
} from "lucide-react";
import { api } from "../api/client";
import type {
  ArtifactsResponse,
  CheckpointInfo,
  FileEntry,
  InspectorTab,
  MiddlewareLogItem,
  PlanStep,
  SubagentCardState,
  ToolCallItem,
} from "../types";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface ExecutionPanelProps {
  threadId: string | null;
  activeTab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  plan: PlanStep[];
  subagents: SubagentCardState[];
  toolCalls: ToolCallItem[];
  eventLogs: MiddlewareLogItem[];
  artifacts: ArtifactsResponse;
  artifactsLoading: boolean;
  isUploading: boolean;
  onRefreshArtifacts: () => void;
  onUploadFile: (file: File) => void;
  checkpoints: CheckpointInfo[];
  checkpointsLoading: boolean;
  onRefreshCheckpoints: () => void;
  onCloseMobile?: () => void;
}

type LogFilter = "all" | "middleware" | "tool" | "system";

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatTimeShort(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function isImagePath(path: string): boolean {
  return /\.(png|jpe?g|gif|webp|svg|bmp)$/i.test(path);
}

function isMarkdownPath(path: string): boolean {
  return /\.(md|markdown)$/i.test(path);
}

function isTextPreviewablePath(path: string): boolean {
  return /\.(txt|md|markdown|json|jsonl|ya?ml|toml|ini|cfg|conf|env|csv|tsv|xml|html?|css|scss|js|jsx|ts|tsx|mjs|cjs|py|sh|bash|zsh|sql|log|dockerfile|gitignore|rs|go|java|c|cpp|h|hpp|rb|php)$/i.test(
    path,
  ) || /(^|\/)(Dockerfile|Makefile|README|LICENSE)$/i.test(path);
}

const MAX_INLINE_PREVIEW_BYTES = 2 * 1024 * 1024;

function subagentStatusStyle(status: SubagentCardState["status"]): {
  badge: string;
  dot: string;
  label: string;
} {
  switch (status) {
    case "running":
      return {
        badge: "border-indigo-500/40 bg-indigo-500/15 text-indigo-300",
        dot: "bg-indigo-400 animate-pulse",
        label: "running",
      };
    case "completed":
      return {
        badge: "border-emerald-500/35 bg-emerald-500/15 text-emerald-300",
        dot: "bg-emerald-400",
        label: "completed",
      };
    case "timed_out":
      return {
        badge: "border-amber-500/40 bg-amber-500/15 text-amber-300",
        dot: "bg-amber-400",
        label: "timed out",
      };
    case "cancelled":
      return {
        badge: "border-slate-600 bg-slate-800 text-slate-300",
        dot: "bg-slate-400",
        label: "cancelled",
      };
    case "failed":
      return {
        badge: "border-rose-500/40 bg-rose-500/15 text-rose-300",
        dot: "bg-rose-400",
        label: "failed",
      };
    default:
      return {
        badge: "border-slate-700 bg-slate-800/80 text-slate-400",
        dot: "bg-slate-500",
        label: "pending",
      };
  }
}

function logBadgeStyle(item: MiddlewareLogItem): string {
  if (item.kind === "middleware") {
    const lower = `${item.middleware} ${item.action} ${item.detail}`.toLowerCase();
    if (lower.includes("loop") || lower.includes("block") || lower.includes("warn")) {
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    }
    return "border-violet-500/35 bg-violet-500/15 text-violet-300";
  }
  if (item.kind === "tool") {
    return "border-indigo-500/35 bg-indigo-500/15 text-indigo-300";
  }
  if (item.kind === "artifact") {
    return "border-emerald-500/35 bg-emerald-500/15 text-emerald-300";
  }
  if (item.kind === "memory") {
    return "border-sky-500/35 bg-sky-500/15 text-sky-300";
  }
  return "border-slate-700 bg-slate-800/80 text-slate-300";
}

export const ExecutionPanel: React.FC<ExecutionPanelProps> = ({
  threadId,
  activeTab,
  onTabChange,
  plan,
  subagents,
  toolCalls,
  eventLogs,
  artifacts,
  artifactsLoading,
  isUploading,
  onRefreshArtifacts,
  onUploadFile,
  checkpoints,
  checkpointsLoading,
  onRefreshCheckpoints,
  onCloseMobile,
}) => {
  const [logFilter, setLogFilter] = useState<LogFilter>("all");
  const [selectedFile, setSelectedFile] = useState<FileEntry | null>(null);
  const [previewText, setPreviewText] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [copiedPreview, setCopiedPreview] = useState(false);

  const fileUploadRef = useRef<HTMLInputElement | null>(null);
  const previewAbortRef = useRef<AbortController | null>(null);
  const previewSeqRef = useRef(0);
  const copyTimerRef = useRef<number | null>(null);

  // Reset file preview and abort any in-flight fetch when switching threads
  useEffect(() => {
    previewAbortRef.current?.abort();
    previewAbortRef.current = null;
    previewSeqRef.current += 1;
    setSelectedFile(null);
    setPreviewText(null);
    setPreviewError(null);
    setPreviewLoading(false);
  }, [threadId]);

  useEffect(() => {
    return () => {
      previewAbortRef.current?.abort();
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleOpenPreview = async (entry: FileEntry) => {
    if (!threadId || entry.is_dir) return;

    previewAbortRef.current?.abort();
    previewAbortRef.current = null;
    const seq = ++previewSeqRef.current;

    setSelectedFile(entry);
    setPreviewError(null);
    setPreviewText(null);
    setPreviewLoading(false);

    if (isImagePath(entry.virtual_path)) {
      return;
    }

    if (!isTextPreviewablePath(entry.virtual_path)) {
      setPreviewError("Binary or unsupported file type for inline text preview. Use Download.");
      return;
    }

    if (entry.size > MAX_INLINE_PREVIEW_BYTES) {
      setPreviewError(
        `File is too large for inline preview (${formatBytes(entry.size)}). Use Download instead.`,
      );
      return;
    }

    const controller = new AbortController();
    previewAbortRef.current = controller;
    setPreviewLoading(true);
    try {
      const content = await api.fetchArtifactText(
        threadId,
        entry.virtual_path,
        controller.signal,
      );
      if (previewSeqRef.current !== seq || controller.signal.aborted) return;
      setPreviewText(content);
    } catch (err) {
      if (controller.signal.aborted || previewSeqRef.current !== seq) return;
      setPreviewError(err instanceof Error ? err.message : "Failed to load file preview");
    } finally {
      if (previewSeqRef.current === seq) {
        setPreviewLoading(false);
      }
    }
  };

  const handleCopyPreview = async () => {
    if (!previewText) return;
    try {
      await navigator.clipboard.writeText(previewText);
      setCopiedPreview(true);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => setCopiedPreview(false), 1500);
    } catch {
      // clipboard unavailable
    }
  };

  const handleUploadInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      onUploadFile(file);
    }
    e.target.value = "";
  };

  const totalArtifacts =
    artifacts.outputs.length + artifacts.uploads.length + artifacts.workspace.length;
  const runningSubagents = subagents.filter((s) => s.status === "running").length;
  const completedSteps = plan.filter((s) => s.status === "completed").length;
  const planProgressPct =
    plan.length > 0 ? Math.round((completedSteps / plan.length) * 100) : 0;

  const filteredLogs = eventLogs.filter((item) => {
    if (logFilter === "all") return true;
    if (logFilter === "middleware") return item.kind === "middleware";
    if (logFilter === "tool") return item.kind === "tool";
    return item.kind === "system" || item.kind === "artifact" || item.kind === "memory";
  });

  const renderArtifactGroup = (
    title: string,
    mountLabel: string,
    entries: FileEntry[],
    accentClass: string,
  ) => (
    <div className="rounded-xl border border-slate-800/90 bg-slate-900/55">
      <div className="flex items-center justify-between border-b border-slate-800/80 px-3 py-2">
        <div className="flex items-center gap-2">
          <FolderOpen className={`h-3.5 w-3.5 ${accentClass}`} />
          <span className="text-xs font-semibold text-slate-200">{title}</span>
          <span className="font-mono text-[10px] text-slate-500">{mountLabel}</span>
        </div>
        <span className="rounded-full bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
          {entries.length}
        </span>
      </div>
      {entries.length === 0 ? (
        <div className="px-3 py-3 text-[11px] text-slate-500">No files yet</div>
      ) : (
        <div className="divide-y divide-slate-800/60">
          {entries.map((entry) => {
            if (entry.is_dir) {
              return (
                <div
                  key={entry.virtual_path}
                  className="flex items-center justify-between gap-2 px-3 py-2 text-slate-400"
                >
                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <FolderOpen className="h-3.5 w-3.5 shrink-0 text-amber-400/80" />
                    <span className="truncate font-mono text-[11.5px] text-slate-300">
                      {entry.name}/
                    </span>
                  </div>
                  <span className="rounded border border-slate-800 bg-slate-950 px-1.5 py-0.5 font-mono text-[9.5px] text-slate-500">
                    dir
                  </span>
                </div>
              );
            }

            const isSelected = selectedFile?.virtual_path === entry.virtual_path;
            const img = isImagePath(entry.virtual_path);
            const md = isMarkdownPath(entry.virtual_path);
            return (
              <div
                key={entry.virtual_path}
                className={`flex items-center justify-between gap-2 px-3 py-2 transition ${
                  isSelected ? "bg-indigo-500/15" : "hover:bg-slate-800/50"
                }`}
              >
                <button
                  type="button"
                  onClick={() => void handleOpenPreview(entry)}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left"
                >
                  {img ? (
                    <FileImage className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                  ) : md ? (
                    <FileText className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
                  ) : (
                    <FileCode2 className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-mono text-[11.5px] text-slate-200">
                      {entry.name}
                    </div>
                    <div className="text-[10px] text-slate-500">
                      {formatBytes(entry.size)}
                    </div>
                  </div>
                </button>
                {threadId && (
                  <a
                    href={api.artifactContentUrl(threadId, entry.virtual_path)}
                    download={entry.name}
                    title={`Download ${entry.name}`}
                    className="rounded p-1 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
                  >
                    <Download className="h-3.5 w-3.5" />
                  </a>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  return (
    <aside className="flex h-full w-full flex-col border-l border-slate-800/90 bg-slate-950/95">
      {/* Header & Tabs */}
      <div className="shrink-0 border-b border-slate-800/90 bg-slate-900/70 px-3 pt-2.5">
        <div className="mb-2 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-indigo-400" />
            <span className="text-xs font-semibold tracking-wide text-slate-100">
              Runtime Inspector
            </span>
          </div>
          {onCloseMobile && (
            <button
              type="button"
              onClick={onCloseMobile}
              className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 xl:hidden"
              title="Close inspector"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <div className="grid grid-cols-3 gap-1">
          <button
            type="button"
            onClick={() => onTabChange("execution")}
            className={`flex items-center justify-center gap-1.5 border-b-2 pb-2 pt-1 text-xs font-medium transition ${
              activeTab === "execution"
                ? "border-indigo-500 text-indigo-300"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            <span>Execution</span>
            {runningSubagents > 0 && (
              <span className="h-1.5 w-1.5 rounded-full bg-indigo-400 animate-pulse" />
            )}
          </button>

          <button
            type="button"
            onClick={() => onTabChange("artifacts")}
            className={`flex items-center justify-center gap-1.5 border-b-2 pb-2 pt-1 text-xs font-medium transition ${
              activeTab === "artifacts"
                ? "border-indigo-500 text-indigo-300"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <FolderOpen className="h-3.5 w-3.5" />
            <span>Artifacts</span>
            {totalArtifacts > 0 && (
              <span className="rounded bg-slate-800 px-1 font-mono text-[10px] text-slate-300">
                {totalArtifacts}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => onTabChange("checkpoints")}
            className={`flex items-center justify-center gap-1.5 border-b-2 pb-2 pt-1 text-xs font-medium transition ${
              activeTab === "checkpoints"
                ? "border-indigo-500 text-indigo-300"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <History className="h-3.5 w-3.5" />
            <span>States</span>
            {checkpoints.length > 0 && (
              <span className="rounded bg-slate-800 px-1 font-mono text-[10px] text-slate-300">
                {checkpoints.length}
              </span>
            )}
          </button>
        </div>
      </div>

      {/* Tab Body */}
      <div className="flex-1 overflow-y-auto p-3">
        {activeTab === "execution" && (
          <div className="space-y-4">
            {eventLogs.filter(x=>["route","verification","usage"].includes(x.action)).slice(-4).map(x=>
              <details key={x.id} className="rounded-md border-l-2 border-indigo-400 bg-slate-900 p-2 text-xs text-slate-300">
                <summary className="cursor-pointer">{x.action} · {x.detail.split(" · ")[0]}</summary>
                <p className="pt-2 break-words">{x.detail}</p>
              </details>)}
            {/* Section 1: Execution Plan */}
            <section className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
                  <h3 className="text-xs font-semibold text-slate-100">Execution Plan</h3>
                </div>
                {plan.length > 0 && (
                  <span className="font-mono text-[10.5px] text-slate-400">
                    {completedSteps}/{plan.length} ({planProgressPct}%)
                  </span>
                )}
              </div>

              {plan.length > 0 && (
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-emerald-400 transition-all duration-300"
                    style={{ width: `${planProgressPct}%` }}
                  />
                </div>
              )}

              {plan.length === 0 ? (
                <p className="mt-2.5 text-[11.5px] text-slate-500">
                  No structured plan emitted yet. Multi-step tasks automatically populate steps via{" "}
                  <span className="font-mono text-slate-400">plan_update</span>.
                </p>
              ) : (
                <ul className="mt-2.5 space-y-1.5">
                  {plan.map((step, idx) => {
                    const status = step.status.toLowerCase();
                    const isDone = status === "completed" || status === "done";
                    const isActive = status === "in_progress" || status === "running";
                    const isFailed = status === "failed" || status === "error";
                    return (
                      <li
                        key={`${step.id}-${idx}`}
                        className={`flex items-start gap-2 rounded-lg border px-2.5 py-1.5 text-xs ${
                          isActive
                            ? "border-indigo-500/40 bg-indigo-500/10 text-slate-100"
                            : isDone
                              ? "border-emerald-500/20 bg-emerald-950/15 text-slate-300"
                              : isFailed
                                ? "border-rose-500/35 bg-rose-950/20 text-rose-200"
                                : "border-slate-800/70 bg-slate-950/40 text-slate-400"
                        }`}
                      >
                        <span className="mt-0.5 shrink-0">
                          {isDone ? (
                            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                          ) : isActive ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
                          ) : isFailed ? (
                            <XCircle className="h-3.5 w-3.5 text-rose-400" />
                          ) : (
                            <Circle className="h-3.5 w-3.5 text-slate-600" />
                          )}
                        </span>
                        <span className="min-w-0 flex-1 leading-snug">{step.title}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {/* Section 2: Parallel Subagents */}
            <section className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Cpu className="h-3.5 w-3.5 text-violet-400" />
                  <h3 className="text-xs font-semibold text-slate-100">
                    Parallel Subagents
                  </h3>
                </div>
                <span className="rounded-full border border-slate-700/80 bg-slate-950/80 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                  {runningSubagents > 0
                    ? `${runningSubagents} active / ${subagents.length}`
                    : `${subagents.length} total`}
                </span>
              </div>

              {subagents.length === 0 ? (
                <p className="mt-2.5 text-[11.5px] text-slate-500">
                  Dispatched subagents (researcher, analyst, general) will appear here with
                  real-time status cards.
                </p>
              ) : (
                <div className="mt-2.5 space-y-2">
                  {subagents.map((sa) => {
                    const style = subagentStatusStyle(sa.status);
                    return (
                      <div
                        key={sa.subagent_id}
                        className="rounded-lg border border-slate-800 bg-slate-950/75 p-2.5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1.5">
                              <span className={`h-2 w-2 shrink-0 rounded-full ${style.dot}`} />
                              <span className="break-words text-xs font-semibold text-slate-100">
                                {sa.title}
                              </span>
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1.5">
                              <span className="rounded bg-violet-500/15 px-1.5 py-0.5 font-mono text-[10px] text-violet-300 border border-violet-500/25">
                                {sa.profile}
                              </span>
                              <span className="font-mono text-[10px] text-slate-500">
                                #{sa.subagent_id.slice(0, 8)}
                              </span>
                              {typeof sa.duration_ms === "number" && (
                                <span className="inline-flex items-center gap-0.5 font-mono text-[10px] text-slate-400">
                                  <Clock className="h-2.5 w-2.5" />
                                  {(sa.duration_ms / 1000).toFixed(2)}s
                                </span>
                              )}
                            </div>
                          </div>
                          <span
                            className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] ${style.badge}`}
                          >
                            {style.label}
                          </span>
                        </div>

                        {sa.summary && (
                          <p className="mt-2 max-h-36 overflow-auto break-words rounded bg-slate-900/80 px-2 py-1.5 text-[11px] leading-relaxed text-slate-300">
                            {sa.summary}
                          </p>
                        )}
                        {sa.error && (
                          <div className="mt-2 flex items-start gap-1.5 rounded border border-rose-500/30 bg-rose-950/30 px-2 py-1.5 text-[11px] text-rose-200">
                            <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-rose-400" />
                            <span>{sa.error}</span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Section 3: Middleware & Tool Event Log */}
            <section className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
                  <h3 className="text-xs font-semibold text-slate-100">
                    Middleware & Tool Log
                  </h3>
                </div>
                <span className="font-mono text-[10px] text-slate-500">
                  {toolCalls.length} tools · {eventLogs.length} events
                </span>
              </div>

              <div className="mt-2 flex flex-wrap gap-1">
                {(
                  [
                    { id: "all", label: "All" },
                    { id: "middleware", label: "Middleware" },
                    { id: "tool", label: "Tools" },
                    { id: "system", label: "System" },
                  ] as const
                ).map((pill) => (
                  <button
                    key={pill.id}
                    type="button"
                    onClick={() => setLogFilter(pill.id)}
                    className={`rounded-md px-2 py-0.5 text-[10.5px] font-medium transition ${
                      logFilter === pill.id
                        ? "bg-indigo-600/30 text-indigo-200 border border-indigo-500/40"
                        : "bg-slate-950/70 text-slate-400 border border-slate-800 hover:text-slate-200"
                    }`}
                  >
                    {pill.label}
                  </button>
                ))}
              </div>

              {filteredLogs.length === 0 ? (
                <p className="mt-2.5 text-[11.5px] text-slate-500">
                  No events recorded for this filter yet.
                </p>
              ) : (
                <div className="mt-2.5 max-h-72 space-y-1.5 overflow-y-auto pr-0.5">
                  {[...filteredLogs].reverse().map((item) => (
                    <div
                      key={item.id}
                      className="rounded-lg border border-slate-800/80 bg-slate-950/75 px-2.5 py-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span
                            className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[9.5px] font-medium ${logBadgeStyle(
                              item,
                            )}`}
                          >
                            {item.middleware}
                          </span>
                          <span className="truncate font-mono text-[10.5px] text-slate-200">
                            {item.action}
                          </span>
                        </div>
                        <span className="shrink-0 font-mono text-[9.5px] text-slate-500">
                          {formatTimeShort(item.timestamp)}
                        </span>
                      </div>
                      {item.detail && (
                        <p className="mt-1 break-words font-mono text-[10.5px] leading-relaxed text-slate-400">
                          {item.detail}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {toolCalls.length > 0 && (
                <div className="mt-3 border-t border-slate-800/80 pt-2.5">
                  <div className="mb-1.5 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    <Wrench className="h-3 w-3" />
                    <span>Recent Tool Calls</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {toolCalls.slice(-8).map((tc) => (
                      <span
                        key={tc.call_id}
                        className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                          tc.status === "running"
                            ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-300"
                            : tc.status === "error"
                              ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                              : "border-slate-700/80 bg-slate-950 text-slate-300"
                        }`}
                      >
                        <span>{tc.tool}</span>
                        {typeof tc.duration_ms === "number" && (
                          <span className="text-slate-500">{Math.round(tc.duration_ms)}ms</span>
                        )}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>
        )}

        {activeTab === "artifacts" && (
          <div className="space-y-3">
            {/* Toolbar */}
            <div className="flex items-center justify-between gap-2">
              <div className="text-[11px] text-slate-400">
                Sandbox virtual filesystem
              </div>
              <div className="flex items-center gap-1.5">
                <input
                  ref={fileUploadRef}
                  type="file"
                  className="hidden"
                  onChange={handleUploadInputChange}
                />
                <button
                  type="button"
                  disabled={!threadId || isUploading}
                  onClick={() => fileUploadRef.current?.click()}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:opacity-50"
                >
                  {isUploading ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Upload className="h-3 w-3" />
                  )}
                  <span>Upload</span>
                </button>
                <button
                  type="button"
                  disabled={!threadId || artifactsLoading}
                  onClick={onRefreshArtifacts}
                  title="Refresh artifacts"
                  className="rounded-lg border border-slate-800 bg-slate-900 p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${artifactsLoading ? "animate-spin" : ""}`}
                  />
                </button>
              </div>
            </div>

            {!threadId ? (
              <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                Select or start a session to inspect sandbox artifacts.
              </div>
            ) : (
              <>
                {renderArtifactGroup(
                  "Outputs",
                  "/mnt/outputs",
                  artifacts.outputs,
                  "text-emerald-400",
                )}
                {renderArtifactGroup(
                  "Uploads",
                  "/mnt/uploads",
                  artifacts.uploads,
                  "text-indigo-400",
                )}
                {renderArtifactGroup(
                  "Workspace",
                  "/mnt/workspace",
                  artifacts.workspace,
                  "text-amber-400",
                )}

                {/* Inline File Preview */}
                {selectedFile && (
                  <div className="overflow-hidden rounded-xl border border-indigo-500/35 bg-slate-900/90">
                    <div className="flex items-center justify-between gap-2 border-b border-slate-800 bg-slate-900 px-3 py-2">
                      <div className="min-w-0">
                        <div className="truncate font-mono text-xs font-semibold text-slate-100">
                          {selectedFile.name}
                        </div>
                        <div className="truncate font-mono text-[10px] text-slate-500">
                          {selectedFile.virtual_path}
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        {previewText !== null && (
                          <button
                            type="button"
                            onClick={() => void handleCopyPreview()}
                            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
                            title="Copy content"
                          >
                            {copiedPreview ? (
                              <Check className="h-3.5 w-3.5 text-emerald-400" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" />
                            )}
                          </button>
                        )}
                        <a
                          href={api.artifactContentUrl(threadId, selectedFile.virtual_path)}
                          download={selectedFile.name}
                          className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
                          title="Download file"
                        >
                          <Download className="h-3.5 w-3.5" />
                        </a>
                        <button
                          type="button"
                          onClick={() => setSelectedFile(null)}
                          className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
                          title="Close preview"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    <div className="max-h-96 overflow-auto p-3">
                      {isImagePath(selectedFile.virtual_path) ? (
                        <img
                          src={api.artifactContentUrl(threadId, selectedFile.virtual_path)}
                          alt={selectedFile.name}
                          className="max-w-full rounded-lg border border-slate-800"
                        />
                      ) : previewLoading ? (
                        <div className="flex items-center gap-2 py-6 text-xs text-slate-400">
                          <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                          <span>Loading artifact content...</span>
                        </div>
                      ) : previewError ? (
                        <div className="text-xs text-rose-300">{previewError}</div>
                      ) : isMarkdownPath(selectedFile.virtual_path) ? (
                        <MarkdownRenderer content={previewText ?? ""} />
                      ) : (
                        <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-slate-200">
                          {previewText ?? ""}
                        </pre>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {activeTab === "checkpoints" && (
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-[11px] text-slate-400">
                LangGraph persisted checkpoints
              </div>
              <button
                type="button"
                disabled={!threadId || checkpointsLoading}
                onClick={onRefreshCheckpoints}
                title="Refresh checkpoints"
                className="rounded-lg border border-slate-800 bg-slate-900 p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${checkpointsLoading ? "animate-spin" : ""}`}
                />
              </button>
            </div>

            {!threadId ? (
              <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                Select a session to view persisted LangGraph state snapshots.
              </div>
            ) : checkpoints.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center">
                <GitBranch className="mx-auto h-5 w-5 text-slate-600" />
                <p className="mt-2 text-xs text-slate-400">No checkpoints persisted yet</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Graph state snapshots appear after the first execution step.
                </p>
              </div>
            ) : (
              <div className="relative space-y-2 before:absolute before:bottom-3 before:left-3.5 before:top-3 before:w-px before:bg-slate-800">
                {checkpoints.map((cp, index) => (
                  <div
                    key={`${cp.checkpoint_id}-${index}`}
                    className="relative pl-8"
                  >
                    <span
                      className={`absolute left-2 top-3.5 h-3 w-3 rounded-full border-2 border-slate-950 ${
                        index === 0 ? "bg-indigo-400" : "bg-slate-600"
                      }`}
                    />
                    <div className="rounded-xl border border-slate-800/90 bg-slate-900/65 p-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-300 border border-indigo-500/25">
                          step #{cp.step}
                        </span>
                        <span className="font-mono text-[10px] text-slate-500">
                          {formatTimeShort(cp.created_at)}
                        </span>
                      </div>
                      <div
                        title={cp.checkpoint_id}
                        className="mt-1.5 truncate font-mono text-[11px] text-slate-300"
                      >
                        {cp.checkpoint_id}
                      </div>
                      {cp.next && cp.next.length > 0 && (
                        <div className="mt-2 flex flex-wrap items-center gap-1">
                          <span className="text-[10px] text-slate-500">next:</span>
                          {cp.next.map((node) => (
                            <span
                              key={node}
                              className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300"
                            >
                              {node}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
