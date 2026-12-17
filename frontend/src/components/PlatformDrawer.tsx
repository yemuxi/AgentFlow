import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Brain,
  CheckCircle2,
  Loader2,
  Plug,
  Plus,
  RefreshCw,
  Tag,
  Trash2,
  Wand2,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import type {
  CreateMemoryPayload,
  MCPServerInfo,
  MemoryItem,
  PlatformDrawerTab,
  SkillInfo,
} from "../types";

interface PlatformDrawerProps {
  open: boolean;
  activeTab: PlatformDrawerTab;
  onTabChange: (tab: PlatformDrawerTab) => void;
  onClose: () => void;

  memories: MemoryItem[];
  memoriesLoading: boolean;
  onRefreshMemories: () => void;
  onCreateMemory: (payload: CreateMemoryPayload) => Promise<void>;
  onDeleteMemory: (memoryId: string) => Promise<void>;

  skills: SkillInfo[];
  skillsLoading: boolean;
  onToggleSkill: (name: string, enabled: boolean) => Promise<void>;
  onReloadSkills: () => Promise<number>;

  mcpServers: MCPServerInfo[];
  mcpLoading: boolean;
  onReloadMcp: () => Promise<void>;
}

const MEMORY_CATEGORIES = ["profile", "preference", "fact"] as const;

function categoryBadgeClass(category: string): string {
  switch (category) {
    case "profile":
      return "border-indigo-500/35 bg-indigo-500/15 text-indigo-300";
    case "preference":
      return "border-violet-500/35 bg-violet-500/15 text-violet-300";
    default:
      return "border-emerald-500/35 bg-emerald-500/15 text-emerald-300";
  }
}

export const PlatformDrawer: React.FC<PlatformDrawerProps> = ({
  open,
  activeTab,
  onTabChange,
  onClose,
  memories,
  memoriesLoading,
  onRefreshMemories,
  onCreateMemory,
  onDeleteMemory,
  skills,
  skillsLoading,
  onToggleSkill,
  onReloadSkills,
  mcpServers,
  mcpLoading,
  onReloadMcp,
}) => {
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [newCategory, setNewCategory] = useState<string>("preference");
  const [newKey, setNewKey] = useState("");
  const [newContent, setNewContent] = useState("");
  const [newConfidence, setNewConfidence] = useState(0.9);
  const [savingMemory, setSavingMemory] = useState(false);
  const [deletingMemoryId, setDeletingMemoryId] = useState<string | null>(null);

  const [togglingSkill, setTogglingSkill] = useState<string | null>(null);
  const [reloadingSkills, setReloadingSkills] = useState(false);
  const [reloadBanner, setReloadBanner] = useState<string | null>(null);
  const reloadBannerTimerRef = useRef<number | null>(null);

  const [reloadingMcp, setReloadingMcp] = useState(false);
  const [drawerError, setDrawerError] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      if (reloadBannerTimerRef.current !== null) {
        window.clearTimeout(reloadBannerTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, onClose]);

  if (!open) return null;

  const filteredMemories =
    categoryFilter === "all"
      ? memories
      : memories.filter((m) => m.category === categoryFilter);

  const handleAddMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newKey.trim() || !newContent.trim()) return;
    setSavingMemory(true);
    setDrawerError(null);
    try {
      await onCreateMemory({
        user_id: "default",
        category: newCategory,
        key: newKey.trim(),
        content: newContent.trim(),
        confidence: newConfidence,
      });
      setNewKey("");
      setNewContent("");
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : "Failed to save memory");
    } finally {
      setSavingMemory(false);
    }
  };

  const handleDeleteMem = async (memoryId: string) => {
    setDeletingMemoryId(memoryId);
    setDrawerError(null);
    try {
      await onDeleteMemory(memoryId);
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : "Failed to delete memory");
    } finally {
      setDeletingMemoryId(null);
    }
  };

  const handleToggle = async (skill: SkillInfo) => {
    setTogglingSkill(skill.name);
    setDrawerError(null);
    try {
      await onToggleSkill(skill.name, !skill.enabled);
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : "Failed to toggle skill");
    } finally {
      setTogglingSkill(null);
    }
  };

  const handleReloadSkillsClick = async () => {
    setReloadingSkills(true);
    setDrawerError(null);
    try {
      const count = await onReloadSkills();
      setReloadBanner(`Reloaded ${count} skill(s) from disk`);
      if (reloadBannerTimerRef.current !== null) {
        window.clearTimeout(reloadBannerTimerRef.current);
      }
      reloadBannerTimerRef.current = window.setTimeout(
        () => setReloadBanner(null),
        2500,
      );
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : "Failed to reload skills");
    } finally {
      setReloadingSkills(false);
    }
  };

  const handleReloadMcpClick = async () => {
    setReloadingMcp(true);
    setDrawerError(null);
    try {
      await onReloadMcp();
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : "Failed to reload MCP servers");
    } finally {
      setReloadingMcp(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-slate-950/70 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden="true"
      />

      {/* Drawer Panel */}
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Platform Extensions"
        className="relative z-10 flex h-full w-full max-w-lg flex-col border-l border-slate-800 bg-slate-950 shadow-2xl"
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/80 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-bold text-white">Platform Extensions</h2>
            <p className="text-[11px] text-slate-400">
              Manage Long-Term Memory, Dynamic Skills & MCP Tool Servers
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-800 p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
            title="Close drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tab Bar */}
        <div className="grid grid-cols-3 border-b border-slate-800 bg-slate-900/50 px-4">
          <button
            type="button"
            onClick={() => onTabChange("memory")}
            className={`flex items-center justify-center gap-1.5 border-b-2 py-2.5 text-xs font-medium transition ${
              activeTab === "memory"
                ? "border-violet-500 text-violet-300"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <Brain className="h-3.5 w-3.5" />
            <span>Memory ({memories.length})</span>
          </button>

          <button
            type="button"
            onClick={() => onTabChange("skills")}
            className={`flex items-center justify-center gap-1.5 border-b-2 py-2.5 text-xs font-medium transition ${
              activeTab === "skills"
                ? "border-emerald-500 text-emerald-300"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <Wand2 className="h-3.5 w-3.5" />
            <span>Skills ({skills.length})</span>
          </button>

          <button
            type="button"
            onClick={() => onTabChange("mcp")}
            className={`flex items-center justify-center gap-1.5 border-b-2 py-2.5 text-xs font-medium transition ${
              activeTab === "mcp"
                ? "border-sky-500 text-sky-300"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <Plug className="h-3.5 w-3.5" />
            <span>MCP ({mcpServers.length})</span>
          </button>
        </div>

        {/* Error / Info Banners */}
        {drawerError && (
          <div className="flex items-center justify-between gap-2 border-b border-rose-500/30 bg-rose-950/40 px-4 py-2 text-xs text-rose-200">
            <div className="flex items-center gap-1.5 min-w-0">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />
              <span className="truncate">{drawerError}</span>
            </div>
            <button
              type="button"
              onClick={() => setDrawerError(null)}
              className="text-[11px] text-rose-300 hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {reloadBanner && (
          <div className="flex items-center gap-1.5 border-b border-emerald-500/30 bg-emerald-950/40 px-4 py-2 text-xs text-emerald-200">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
            <span>{reloadBanner}</span>
          </div>
        )}

        {/* Drawer Body */}
        <div className="flex-1 overflow-y-auto p-4">
          {activeTab === "memory" && (
            <div className="space-y-4">
              {/* Add Memory Form */}
              <form
                onSubmit={(e) => void handleAddMemory(e)}
                className="rounded-xl border border-slate-800 bg-slate-900/65 p-3.5 space-y-2.5"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-100">
                    Add Long-Term Memory
                  </span>
                  <button
                    type="button"
                    onClick={onRefreshMemories}
                    disabled={memoriesLoading}
                    title="Refresh memories"
                    className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${memoriesLoading ? "animate-spin" : ""}`}
                    />
                  </button>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block text-[10.5px] font-medium text-slate-400">
                      Category
                    </label>
                    <select
                      value={newCategory}
                      onChange={(e) => setNewCategory(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-violet-500 focus:outline-none"
                    >
                      {MEMORY_CATEGORIES.map((cat) => (
                        <option key={cat} value={cat}>
                          {cat}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-[10.5px] font-medium text-slate-400">
                      Confidence ({Math.round(newConfidence * 100)}%)
                    </label>
                    <input
                      type="range"
                      min={0.5}
                      max={1}
                      step={0.05}
                      value={newConfidence}
                      onChange={(e) => setNewConfidence(Number(e.target.value))}
                      className="mt-1.5 w-full accent-violet-500"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-[10.5px] font-medium text-slate-400">
                    Key
                  </label>
                  <input
                    type="text"
                    value={newKey}
                    onChange={(e) => setNewKey(e.target.value)}
                    placeholder="e.g. response_language, preferred_stack"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[10.5px] font-medium text-slate-400">
                    Content
                  </label>
                  <textarea
                    rows={2}
                    value={newContent}
                    onChange={(e) => setNewContent(e.target.value)}
                    placeholder="Concise persistent fact or preference injected into future runs..."
                    className="w-full resize-none rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none"
                  />
                </div>

                <button
                  type="submit"
                  disabled={!newKey.trim() || !newContent.trim() || savingMemory}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-violet-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
                >
                  {savingMemory ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Plus className="h-3.5 w-3.5" />
                  )}
                  <span>Save Memory</span>
                </button>
              </form>

              {/* Category Filter */}
              <div className="flex flex-wrap items-center gap-1.5">
                {["all", ...MEMORY_CATEGORIES].map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategoryFilter(cat)}
                    className={`rounded-md border px-2.5 py-1 text-[11px] font-medium capitalize transition ${
                      categoryFilter === cat
                        ? "border-violet-500/40 bg-violet-500/20 text-violet-200"
                        : "border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {cat}
                  </button>
                ))}
              </div>

              {/* Memory Items */}
              {filteredMemories.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                  No memory items found. AgentFlow automatically extracts user facts after runs or
                  you can add them above.
                </div>
              ) : (
                <div className="space-y-2">
                  {filteredMemories.map((mem) => (
                    <div
                      key={mem.id}
                      className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-3"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${categoryBadgeClass(
                              mem.category,
                            )}`}
                          >
                            {mem.category}
                          </span>
                          <span className="font-mono text-xs font-semibold text-slate-100">
                            {mem.key}
                          </span>
                        </div>
                        <button
                          type="button"
                          disabled={deletingMemoryId === mem.id}
                          onClick={() => void handleDeleteMem(mem.id)}
                          title="Delete memory"
                          className="rounded p-1 text-slate-500 transition hover:bg-rose-500/15 hover:text-rose-400 disabled:opacity-50"
                        >
                          {deletingMemoryId === mem.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Trash2 className="h-3.5 w-3.5" />
                          )}
                        </button>
                      </div>
                      <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                        {mem.content}
                      </p>
                      <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-slate-500">
                        <span>confidence: {Math.round((mem.confidence ?? 1) * 100)}%</span>
                        <span>
                          {mem.updated_at ? new Date(mem.updated_at).toLocaleString() : ""}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === "skills" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-400">
                  Markdown skill playbooks injected dynamically by prompt context
                </p>
                <button
                  type="button"
                  disabled={reloadingSkills || skillsLoading}
                  onClick={() => void handleReloadSkillsClick()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-medium text-emerald-200 transition hover:bg-emerald-500/25 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${reloadingSkills ? "animate-spin" : ""}`}
                  />
                  <span>Reload</span>
                </button>
              </div>

              {skills.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                  No skills discovered. Add <span className="font-mono">SKILL.md</span> files to
                  the backend skills directory and click Reload.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {skills.map((skill) => {
                    const busy = togglingSkill === skill.name;
                    return (
                      <div
                        key={skill.name}
                        className={`rounded-xl border p-3.5 transition ${
                          skill.enabled
                            ? "border-emerald-500/30 bg-slate-900/75"
                            : "border-slate-800/80 bg-slate-900/35 opacity-75"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <Wand2
                                className={`h-3.5 w-3.5 shrink-0 ${
                                  skill.enabled ? "text-emerald-400" : "text-slate-500"
                                }`}
                              />
                              <span className="truncate font-mono text-xs font-semibold text-slate-100">
                                {skill.name}
                              </span>
                            </div>
                            <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                              {skill.description || "No description provided"}
                            </p>
                          </div>

                          <button
                            type="button"
                            role="switch"
                            aria-checked={skill.enabled}
                            disabled={busy}
                            onClick={() => void handleToggle(skill)}
                            className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition ${
                              skill.enabled ? "bg-emerald-500" : "bg-slate-700"
                            } disabled:opacity-50`}
                          >
                            <span
                              className="inline-block h-3.5 w-3.5 transform rounded-full bg-white transition"
                              style={{
                                transform: skill.enabled
                                  ? "translateX(18px)"
                                  : "translateX(3px)",
                              }}
                            />
                          </button>
                        </div>

                        {skill.tags && skill.tags.length > 0 && (
                          <div className="mt-2.5 flex flex-wrap gap-1">
                            {skill.tags.map((tag) => (
                              <span
                                key={tag}
                                className="inline-flex items-center gap-1 rounded border border-slate-700/80 bg-slate-950 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                              >
                                <Tag className="h-2.5 w-2.5 text-slate-500" />
                                {tag}
                              </span>
                            ))}
                          </div>
                        )}

                        {skill.path && (
                          <div className="mt-2 truncate font-mono text-[10px] text-slate-500">
                            {skill.path}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {activeTab === "mcp" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-400">
                  Model Context Protocol external tool servers
                </p>
                <button
                  type="button"
                  disabled={reloadingMcp || mcpLoading}
                  onClick={() => void handleReloadMcpClick()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/15 px-2.5 py-1.5 text-xs font-medium text-sky-200 transition hover:bg-sky-500/25 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${reloadingMcp ? "animate-spin" : ""}`}
                  />
                  <span>Reload</span>
                </button>
              </div>

              {mcpServers.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                  No MCP servers configured in{" "}
                  <span className="font-mono">mcp_config.example.json</span> (or{" "}
                  <span className="font-mono">AGENTFLOW_MCP_CONFIG_PATH</span>).
                </div>
              ) : (
                <div className="space-y-2.5">
                  {mcpServers.map((server) => (
                    <div
                      key={server.name}
                      className="rounded-xl border border-slate-800/90 bg-slate-900/65 p-3.5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            {server.connected ? (
                              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                            ) : (
                              <XCircle className="h-4 w-4 shrink-0 text-slate-500" />
                            )}
                            <span className="truncate font-mono text-xs font-semibold text-slate-100">
                              {server.name}
                            </span>
                            <span className="rounded border border-sky-500/30 bg-sky-500/10 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                              {server.transport}
                            </span>
                          </div>
                          {server.description && (
                            <p className="mt-1.5 text-xs text-slate-400">
                              {server.description}
                            </p>
                          )}
                        </div>
                        <span
                          className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                            server.connected
                              ? "border-emerald-500/35 bg-emerald-500/15 text-emerald-300"
                              : server.enabled
                                ? "border-amber-500/35 bg-amber-500/15 text-amber-300"
                                : "border-slate-700 bg-slate-800 text-slate-400"
                          }`}
                        >
                          {server.connected
                            ? "connected"
                            : server.enabled
                              ? "disconnected"
                              : "disabled"}
                        </span>
                      </div>

                      {server.error && (
                        <div className="mt-2 rounded border border-rose-500/30 bg-rose-950/30 px-2.5 py-1.5 font-mono text-[11px] text-rose-200">
                          {server.error}
                        </div>
                      )}

                      {server.tools && server.tools.length > 0 && (
                        <div className="mt-2.5 border-t border-slate-800/80 pt-2">
                          <div className="mb-1.5 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                            <Wrench className="h-3 w-3" />
                            <span>Exposed Tools ({server.tools.length})</span>
                          </div>
                          <div className="flex flex-wrap gap-1">
                            {server.tools.map((tool) => (
                              <span
                                key={tool}
                                className="rounded border border-slate-700/80 bg-slate-950 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                              >
                                {tool}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
