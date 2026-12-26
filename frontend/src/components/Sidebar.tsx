import React from "react";
import {
  Brain,
  Cpu,
  MessageSquare,
  Plus,
  Plug,
  Trash2,
  Wand2,
  Activity,
  Server,
  Database,
  Box,
} from "lucide-react";
import type {
  HealthResponse,
  PlatformDrawerTab,
  ThreadSummary,
} from "../types";

interface SidebarProps {
  threads: ThreadSummary[];
  activeThreadId: string | null;
  health: HealthResponse | null;
  healthError: boolean;
  memoryCount: number;
  skillsCount: number;
  mcpConnectedCount: number;
  onSelectThread: (threadId: string) => void;
  onNewSession: () => void;
  onDeleteThread: (threadId: string) => void;
  onView: (view:"knowledge"|"monitor")=>void;
  onOpenDrawer: (tab: PlatformDrawerTab) => void;
}

function formatRelativeTime(iso?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return date.toLocaleDateString();
}

function statusBadgeStyle(status: string): { dot: string; label: string; badge: string } {
  switch (status) {
    case "running":
      return {
        dot: "bg-indigo-400 animate-pulse",
        label: "running",
        badge: "text-indigo-300 bg-indigo-500/15 border-indigo-500/30",
      };
    case "waiting_clarification":
    case "interrupted":
      return {
        dot: "bg-amber-400 animate-pulse",
        label: "waiting",
        badge: "text-amber-300 bg-amber-500/15 border-amber-500/30",
      };
    case "failed":
    case "error":
      return {
        dot: "bg-rose-400",
        label: "error",
        badge: "text-rose-300 bg-rose-500/15 border-rose-500/30",
      };
    case "cancelled":
      return {
        dot: "bg-slate-400",
        label: "cancelled",
        badge: "text-slate-300 bg-slate-700/40 border-slate-600/40",
      };
    default:
      return {
        dot: "bg-emerald-400",
        label: "idle",
        badge: "text-emerald-300 bg-emerald-500/10 border-emerald-500/25",
      };
  }
}

export const Sidebar: React.FC<SidebarProps> = ({
  threads,
  activeThreadId,
  health,
  healthError,
  memoryCount,
  skillsCount,
  mcpConnectedCount,
  onSelectThread,
  onNewSession,
  onDeleteThread,
  onView,
  onOpenDrawer,
}) => {
  return (
    <aside className="flex h-full w-full flex-col border-r border-slate-800/90 bg-slate-950/95">
      {/* Brand Header */}
      <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3.5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 shadow-md shadow-indigo-500/25">
            <Cpu className="h-4 w-4 text-white" />
          </div>
          <div>
            <div className="flex items-center gap-1.5">
              <span className="text-sm font-bold tracking-tight text-white">
                AgentFlow
              </span>
              <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-indigo-300 border border-indigo-500/25">
                v0.1
              </span>
            </div>
            <p className="text-[11px] text-slate-400">Multi-Agent Studio</p>
          </div>
        </div>
      </div>

      <nav className="flex flex-col gap-1 px-3 pt-3 text-sm text-slate-300">
        <button className="flex items-center gap-3 rounded-lg p-2 hover:bg-slate-800" onClick={()=>onView("knowledge")}><Database size={16}/>Knowledge base</button>
        <button className="flex items-center gap-3 rounded-lg p-2 hover:bg-slate-800" onClick={()=>onView("monitor")}><Activity size={16}/>Run monitor</button>
      </nav>
      <div className="p-3">
        <button
          type="button"
          onClick={onNewSession}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white shadow-sm shadow-indigo-600/30 transition hover:bg-indigo-500 active:scale-[0.99]"
        >
          <Plus className="h-4 w-4" />
          <span>New Session</span>
        </button>
      </div>

      {/* Thread History */}
      <div className="flex items-center justify-between px-4 pb-1.5 pt-1">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Sessions ({threads.length})
        </span>
      </div>

      <div className="flex-1 space-y-1 overflow-y-auto px-2.5 pb-3">
        {threads.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-800 px-3 py-6 text-center">
            <MessageSquare className="mx-auto h-5 w-5 text-slate-600" />
            <p className="mt-2 text-xs text-slate-500">No sessions yet</p>
            <p className="mt-0.5 text-[11px] text-slate-600">
              Start a new run or click a demo prompt
            </p>
          </div>
        ) : (
          threads.map((thread) => {
            const isActive = thread.thread_id === activeThreadId;
            const style = statusBadgeStyle(thread.status);
            return (
              <div
                key={thread.thread_id}
                onClick={() => onSelectThread(thread.thread_id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelectThread(thread.thread_id);
                  }
                }}
                className={`group relative flex cursor-pointer flex-col rounded-lg border px-3 py-2.5 transition ${
                  isActive
                    ? "border-indigo-500/45 bg-slate-900 text-slate-100 shadow-sm"
                    : "border-transparent bg-transparent text-slate-300 hover:border-slate-800 hover:bg-slate-900/60"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className={`h-2 w-2 shrink-0 rounded-full ${style.dot}`} />
                    <span className="truncate text-xs font-medium">
                      {thread.title || "Untitled Session"}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteThread(thread.thread_id);
                    }}
                    title="Delete session"
                    className="rounded p-1 text-slate-500 opacity-0 transition hover:bg-rose-500/15 hover:text-rose-400 group-hover:opacity-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className="mt-1.5 flex items-center justify-between text-[10.5px] text-slate-500">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${style.badge}`}
                    >
                      {style.label}
                    </span>
                    <span>{thread.message_count ?? 0} msgs</span>
                  </div>
                  <span>{formatRelativeTime(thread.updated_at || thread.created_at)}</span>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Platform Quick-Open Buttons */}
      <div className="border-t border-slate-800/80 px-3 py-2.5">
        <div className="mb-2 px-1 text-[10.5px] font-semibold uppercase tracking-wider text-slate-500">
          Platform Extensions
        </div>
        <div className="grid grid-cols-3 gap-1.5">
          <button
            type="button"
            onClick={() => onOpenDrawer("memory")}
            className="flex flex-col items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/70 px-2 py-2 text-[11px] font-medium text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-900 hover:text-white"
          >
            <div className="flex items-center gap-1">
              <Brain className="h-3.5 w-3.5 text-violet-400" />
              <span className="font-mono text-[10px] text-slate-400">{memoryCount}</span>
            </div>
            <span>Memory</span>
          </button>

          <button
            type="button"
            onClick={() => onOpenDrawer("skills")}
            className="flex flex-col items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/70 px-2 py-2 text-[11px] font-medium text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-900 hover:text-white"
          >
            <div className="flex items-center gap-1">
              <Wand2 className="h-3.5 w-3.5 text-emerald-400" />
              <span className="font-mono text-[10px] text-slate-400">{skillsCount}</span>
            </div>
            <span>Skills</span>
          </button>

          <button
            type="button"
            onClick={() => onOpenDrawer("mcp")}
            className="flex flex-col items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/70 px-2 py-2 text-[11px] font-medium text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-900 hover:text-white"
          >
            <div className="flex items-center gap-1">
              <Plug className="h-3.5 w-3.5 text-sky-400" />
              <span className="font-mono text-[10px] text-slate-400">
                {mcpConnectedCount}
              </span>
            </div>
            <span>MCP</span>
          </button>
        </div>
      </div>

      {/* System Health Pill */}
      <div className="border-t border-slate-800/80 bg-slate-900/60 px-3 py-2.5">
        <div className="rounded-lg border border-slate-800/90 bg-slate-950/80 px-2.5 py-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-300">
              <Activity
                className={`h-3.5 w-3.5 ${
                  healthError
                    ? "text-rose-400"
                    : health
                      ? "text-emerald-400"
                      : "text-slate-500"
                }`}
              />
              <span>
                {healthError
                  ? "Gateway Offline"
                  : health
                    ? `System ${health.status}`
                    : "Connecting..."}
              </span>
            </div>
            <span
              className={`h-2 w-2 rounded-full ${
                healthError
                  ? "bg-rose-500"
                  : health
                    ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.6)]"
                    : "bg-slate-600 animate-pulse"
              }`}
            />
          </div>

          {health && (
            <div className="mt-2 flex flex-wrap gap-1">
              <span className="inline-flex items-center gap-1 rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-400 border border-slate-800">
                <Server className="h-2.5 w-2.5 text-indigo-400" />
                {health.mode}
              </span>
              <span className="inline-flex items-center gap-1 rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-400 border border-slate-800">
                <Box className="h-2.5 w-2.5 text-emerald-400" />
                {health.sandbox_mode}
              </span>
              <span className="inline-flex items-center gap-1 rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-400 border border-slate-800">
                <Database className="h-2.5 w-2.5 text-amber-400" />
                {health.checkpointer}
              </span>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
};
