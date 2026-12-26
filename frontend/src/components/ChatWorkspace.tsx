import React, { useEffect, useRef, useState } from "react";
import {
  Bot,
  ChevronDown,
  ChevronRight,
  Cpu,
  FileUp,
  Loader2,
  Paperclip,
  Send,
  Sparkles,
  Square,
  Terminal,
  User,
  Wrench,
  CheckCircle2,
  AlertCircle,
  PanelLeft,
  PanelRight,
  BrainCircuit,
} from "lucide-react";
import type {
  ChatMessage,
  ClarificationRequest,
  ModelProfileInfo,
  ToolCallItem,
} from "../types";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { ClarificationCard } from "./ClarificationCard";

interface DemoPromptChip {
  label: string;
  badge: string;
  description: string;
  prompt: string;
}

const DEMO_PROMPTS: DemoPromptChip[] = [
  {
    label: "深度调研多智能体架构对比",
    badge: "Parallel Subagents",
    description: "并行派发调研与分析子智能体，产出结构化对比报告与产物文件",
    prompt:
      "请深度调研并对比 LangGraph、AutoGen、CrewAI 三种主流多智能体架构在状态持久化、并发调度、人工介入和沙箱隔离方面的优劣，并生成一份 Markdown 调研报告保存到输出目录。",
  },
  {
    label: "方案设计（触发人工澄清）",
    badge: "Human-in-the-Loop",
    description: "需求存在关键歧义时自动触发 LangGraph Interrupt 人工澄清卡片",
    prompt:
      "帮我设计一个高可用企业级智能客服与任务执行平台的技术方案（需要澄清部署规模、合规要求与模型选型后再继续生成详细设计）。",
  },
  {
    label: "死循环检测测试",
    badge: "Loop Detection",
    description: "验证 LoopDetectionMiddleware 重复工具调用告警与硬拦截机制",
    prompt:
      "请执行死循环检测测试：重复尝试同一检索操作以验证 AgentFlow 的 LoopDetectionMiddleware 告警与熔断保护。",
  },
  {
    label: "沙箱代码与数据分析",
    badge: "Sandbox & Artifacts",
    description: "在隔离沙箱运行 Python 脚本，生成统计结果并落盘至 /mnt/outputs",
    prompt:
      "请在沙箱中编写并运行一段 Python 数据分析脚本，模拟对比 3 个模型在不同任务上的延迟与准确率，并将汇总结果保存为 JSON 与 Markdown 报告。",
  },
];

interface ChatWorkspaceProps {
  threadTitle: string;
  messages: ChatMessage[];
  models: ModelProfileInfo[];
  selectedModel: string;
  onSelectModel: (profileName: string) => void;
  isRunning: boolean;
  isResuming: boolean;
  isUploading: boolean;
  streamConnected: boolean;
  errorMessage: string | null;
  pendingClarification: ClarificationRequest | null;
  uploadedFiles: Array<{ name: string; virtual_path: string }>;
  onSendMessage: (content: string) => void;
  onResumeClarification: (answer: string) => void;
  onCancelRun: () => void;
  onUploadFile: (file: File) => void;
  onDismissError: () => void;
  onToggleLeftSidebar?: () => void;
  onToggleRightInspector?: () => void;
}

function formatJsonPreview(val: unknown): string {
  if (val === undefined || val === null) return "";
  if (typeof val === "string") return val;
  try {
    return JSON.stringify(val, null, 2);
  } catch {
    return String(val);
  }
}

const ToolCallPill: React.FC<{ call: ToolCallItem }> = ({ call }) => {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rounded-lg border border-slate-800/90 bg-slate-950/80 text-xs">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left transition hover:bg-slate-900/90"
      >
        <div className="flex min-w-0 items-center gap-2">
          {call.status === "running" ? (
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-400" />
          ) : call.status === "error" ? (
            <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
          )}
          <Wrench className="h-3 w-3 shrink-0 text-slate-500" />
          <span className="truncate font-mono text-[11.5px] font-medium text-slate-200">
            {call.tool}
          </span>
          {call.subagent_id && (
            <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
              sub:{call.subagent_id.slice(0, 6)}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-[10.5px] text-slate-500">
          {typeof call.duration_ms === "number" && (
            <span className="font-mono">{Math.round(call.duration_ms)}ms</span>
          )}
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" />
          )}
        </div>
      </button>

      {expanded && (
        <div className="space-y-2 border-t border-slate-800/80 px-3 py-2.5">
          <div>
            <div className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              <Terminal className="h-3 w-3" />
              <span>Arguments</span>
            </div>
            <pre className="max-h-40 overflow-auto rounded bg-slate-900/90 p-2 font-mono text-[11px] text-slate-300">
              {formatJsonPreview(call.args) || "{}"}
            </pre>
          </div>
          {call.output !== undefined && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Output
              </div>
              <pre className="max-h-52 overflow-auto rounded bg-slate-900/90 p-2 font-mono text-[11px] text-emerald-200/90 whitespace-pre-wrap">
                {formatJsonPreview(call.output)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

const ThinkingCollapsible: React.FC<{ thinking: string; isStreaming?: boolean }> = ({
  thinking,
  isStreaming,
}) => {
  const [open, setOpen] = useState(false);

  return (
    <div className="mb-2.5 rounded-lg border border-violet-500/25 bg-violet-950/20">
      <button
        type="button"
        onClick={() => setOpen((p) => !p)}
        className="flex w-full items-center justify-between px-2.5 py-1.5 text-[11.5px] text-violet-300 transition hover:bg-violet-500/10"
      >
        <span className="flex items-center gap-1.5 font-medium">
          <BrainCircuit className="h-3.5 w-3.5" />
          <span>{isStreaming ? "Reasoning..." : "Thought Process"}</span>
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <div className="border-t border-violet-500/20 px-3 py-2 font-mono text-[11.5px] leading-relaxed text-violet-200/80 whitespace-pre-wrap">
          {thinking}
        </div>
      )}
    </div>
  );
};

export const ChatWorkspace: React.FC<ChatWorkspaceProps> = ({
  threadTitle,
  messages,
  models,
  selectedModel,
  onSelectModel,
  isRunning,
  isResuming,
  isUploading,
  streamConnected,
  errorMessage,
  pendingClarification,
  uploadedFiles,
  onSendMessage,
  onResumeClarification,
  onCancelRun,
  onUploadFile,
  onDismissError,
  onToggleLeftSidebar,
  onToggleRightInspector,
}) => {
  const [input, setInput] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, pendingClarification]);

  const handleTextareaChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    const el = e.target;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  };

  const composerBlocked = isRunning || Boolean(pendingClarification);

  const handleSend = () => {
    const trimmed = input.trim();
    if (!trimmed || composerBlocked) return;
    onSendMessage(trimmed);
    setInput("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      onUploadFile(file);
    }
    e.target.value = "";
  };

  const activeProfileObj = models.find((m) => m.name === selectedModel);

  return (
    <main className="flex h-full min-w-0 flex-1 flex-col bg-slate-950">
      {/* Top Bar */}
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-slate-800/90 bg-slate-900/75 px-4 py-2.5 backdrop-blur">
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          {onToggleLeftSidebar && (
            <button
              type="button"
              onClick={onToggleLeftSidebar}
              className="shrink-0 rounded-lg border border-slate-800 p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:hidden"
              title="Toggle sessions sidebar"
            >
              <PanelLeft className="h-4 w-4" />
            </button>
          )}
          <div className="min-w-0">
            <h1 className="truncate text-sm font-semibold text-slate-100">
              {threadTitle || "New AgentFlow Session"}
            </h1>
            <div className="flex items-center gap-2 text-[11px] text-slate-400">
              <span className="inline-flex min-w-0 items-center gap-1 truncate">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    isRunning
                      ? "bg-indigo-400 animate-pulse"
                      : streamConnected
                        ? "bg-emerald-400"
                        : "bg-slate-600"
                  }`}
                />
                {isRunning
                  ? "Executing graph..."
                  : streamConnected
                    ? "Connected"
                    : "Ready"}
              </span>
            </div>
          </div>
        </div>

        {/* Model Profile Selector + Right Inspector Toggle */}
        <div className="flex shrink-0 items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-950/90 px-2.5 py-1.5">
            <Cpu className="hidden h-3.5 w-3.5 text-indigo-400 sm:block" />
            <label htmlFor="model-profile-select" className="sr-only">
              Model Profile
            </label>
            <select
              id="model-profile-select"
              value={selectedModel}
              onChange={(e) => onSelectModel(e.target.value)}
              disabled={isRunning}
              className="w-20 min-w-0 truncate bg-transparent pr-1 sm:w-44 2xl:w-56 font-mono text-xs font-medium text-slate-200 focus:outline-none disabled:opacity-60"
            >
              {(models.length > 0
                ? models
                : [
                    { name: "mock", provider: "mock", model: "agentflow-demo-v1", available: true },
                    { name: "deepseek", provider: "openai_compatible", model: "deepseek-chat", available: false },
                    { name: "qwen", provider: "openai_compatible", model: "qwen-plus", available: false },
                    { name: "openai", provider: "openai_compatible", model: "gpt-4o-mini", available: false },
                    { name: "ollama", provider: "openai_compatible", model: "qwen2.5:14b", available: true },
                  ]
              ).map((profile) => (
                <option
                  key={profile.name}
                  value={profile.name}
                  className="bg-slate-900 text-slate-100"
                >
                  {profile.name} ({profile.model})
                  {profile.available ? "" : " [no key]"}
                </option>
              ))}
            </select>
            {activeProfileObj && (
              <span
                title={
                  activeProfileObj.available
                    ? `${activeProfileObj.provider}: available`
                    : "API key not configured in environment"
                }
                className={`h-2 w-2 rounded-full ${
                  activeProfileObj.available ? "bg-emerald-400" : "bg-amber-500"
                }`}
              />
            )}
          </div>

          {onToggleRightInspector && (
            <button
              type="button"
              onClick={onToggleRightInspector}
              className="rounded-lg border border-slate-800 p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 xl:hidden"
              title="Toggle execution inspector"
            >
              <PanelRight className="h-4 w-4" />
            </button>
          )}
        </div>
      </header>

      {/* Error Banner */}
      {errorMessage && (
        <div className="flex items-center justify-between gap-2 border-b border-rose-500/30 bg-rose-950/40 px-4 py-2 text-xs text-rose-200">
          <div className="flex items-center gap-2 min-w-0">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
            <span className="truncate">{errorMessage}</span>
          </div>
          <button
            type="button"
            onClick={onDismissError}
            className="shrink-0 rounded px-2 py-0.5 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Chat Timeline */}
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <div className="mx-auto max-w-3xl">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-8 text-center sm:py-12">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-indigo-500/30 bg-gradient-to-br from-indigo-500/20 via-slate-900 to-violet-500/20 shadow-lg shadow-indigo-950/40">
                <Sparkles className="h-7 w-7 text-indigo-400" />
              </div>
              <h2 className="mt-4 text-xl font-bold tracking-tight text-white">
                AgentFlow Collaborative Execution Studio
              </h2>
              <p className="mt-2 max-w-lg text-xs leading-relaxed text-slate-400">
                Powered by LangGraph stateful orchestration, parallel subagents,
                sandboxed artifacts, human-in-the-loop interrupts, and real-time SSE
                observability. Choose a demo scenario or enter any complex task below.
              </p>

              {/* Demo Prompt Chips Grid */}
              <div className="mt-7 grid w-full grid-cols-1 gap-2.5 text-left sm:grid-cols-2">
                {DEMO_PROMPTS.map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    disabled={composerBlocked}
                    onClick={() => onSendMessage(chip.prompt)}
                    className="group flex flex-col justify-between rounded-xl border border-slate-800/90 bg-slate-900/70 p-3.5 transition hover:border-indigo-500/50 hover:bg-slate-900 hover:shadow-md hover:shadow-indigo-950/30 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-100 group-hover:text-indigo-300">
                          {chip.label}
                        </span>
                        <span className="shrink-0 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 font-mono text-[10px] text-indigo-300">
                          {chip.badge}
                        </span>
                      </div>
                      <p className="mt-1.5 text-[11.5px] leading-relaxed text-slate-400">
                        {chip.description}
                      </p>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="space-y-5">
              {messages.map((msg) => {
                const isUser = msg.role === "user";
                return (
                  <div
                    key={msg.id}
                    className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
                  >
                    {!isUser && (
                      <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-indigo-500/30 bg-indigo-500/15 text-indigo-300">
                        <Bot className="h-4 w-4" />
                      </div>
                    )}

                    <div
                      className={`min-w-0 ${
                        isUser
                          ? "max-w-[82%] rounded-2xl rounded-tr-sm border border-indigo-500/35 bg-indigo-600/20 px-4 py-2.5 text-slate-100"
                          : "flex-1 rounded-2xl rounded-tl-sm border border-slate-800/90 bg-slate-900/75 px-4 py-3"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between gap-3">
                        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                          {isUser ? "You" : "AgentFlow"}
                        </span>
                        {msg.timestamp && (
                          <span className="font-mono text-[10px] text-slate-500">
                            {new Date(msg.timestamp).toLocaleTimeString([], {
                              hour: "2-digit",
                              minute: "2-digit",
                              second: "2-digit",
                            })}
                          </span>
                        )}
                      </div>

                      {!isUser && msg.thinking && (
                        <ThinkingCollapsible
                          thinking={msg.thinking}
                          isStreaming={msg.isStreaming && !msg.content}
                        />
                      )}

                      {!isUser && msg.tool_calls && msg.tool_calls.length > 0 && (
                        <div className="mb-3 space-y-1.5">
                          {msg.tool_calls.map((call) => (
                            <ToolCallPill key={call.call_id} call={call} />
                          ))}
                        </div>
                      )}

                      {isUser ? (
                        <p className="text-sm leading-relaxed whitespace-pre-wrap text-slate-100">
                          {msg.content}
                        </p>
                      ) : msg.content ? (
                        <MarkdownRenderer
                          content={msg.content}
                          isStreaming={msg.isStreaming}
                        />
                      ) : msg.isStreaming ? (
                        <div className="flex items-center gap-2 py-1 text-xs text-slate-400">
                          <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
                          <span>Orchestrating agents and tools...</span>
                        </div>
                      ) : null}
                    </div>

                    {isUser && (
                      <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-300">
                        <User className="h-4 w-4" />
                      </div>
                    )}
                  </div>
                );
              })}

              {/* Prominent Human-in-the-Loop Clarification Card */}
              {pendingClarification && (
                <ClarificationCard
                  clarification={pendingClarification}
                  isSubmitting={isResuming}
                  onSubmit={onResumeClarification}
                />
              )}
            </div>
          )}
          <div ref={scrollEndRef} />
        </div>
      </div>

      {/* Bottom Composer */}
      <div className="shrink-0 border-t border-slate-800/90 bg-slate-900/70 px-4 py-3 backdrop-blur sm:px-6">
        <div className="mx-auto max-w-3xl">
          {/* Compact Quick Demo Chips when conversation already started */}
          {messages.length > 0 && !isRunning && !pendingClarification && (
            <div className="mb-2 flex flex-wrap items-center gap-1.5">
              <span className="text-[10.5px] font-medium text-slate-500">Quick demo:</span>
              {DEMO_PROMPTS.slice(0, 3).map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  onClick={() => onSendMessage(chip.prompt)}
                  className="rounded-full border border-slate-800 bg-slate-950/70 px-2.5 py-0.5 text-[11px] text-slate-400 transition hover:border-indigo-500/40 hover:text-indigo-300"
                >
                  {chip.label}
                </button>
              ))}
            </div>
          )}

          {/* Uploaded file pills */}
          {uploadedFiles.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {uploadedFiles.map((f) => (
                <span
                  key={f.virtual_path}
                  className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] text-emerald-300"
                >
                  <FileUp className="h-3 w-3" />
                  <span>{f.virtual_path}</span>
                </span>
              ))}
            </div>
          )}

          <button
            type="button"
            className="mb-2 rounded-md border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:border-indigo-400 disabled:opacity-50"
            disabled={composerBlocked || input.startsWith("/github ")}
            onClick={() => {
              setInput("/github " + (input.trim() || "yemuxi/AgentFlow"));
              requestAnimationFrame(() => {
                const field = textareaRef.current;
                field?.focus();
                if (field && !input.trim()) field.setSelectionRange(8, field.value.length);
              });
            }}
          >
            GitHub snapshot
          </button>
          <button type="button" className="ml-2 mb-2 rounded-md border border-indigo-400/40 bg-indigo-500/10 px-2 py-1 text-xs text-indigo-200 hover:border-indigo-400" disabled={composerBlocked} onClick={()=>{
            setInput("/deep " + (input.trim().replace(/^\/(github|deep)\s+/, "") || "yemuxi/AgentFlow"));
            requestAnimationFrame(()=>textareaRef.current?.focus())
          }}>
            Deep analysis
          </button>
          <div className="flex items-end gap-2 rounded-xl border border-slate-700/90 bg-slate-950/90 p-2 focus-within:border-indigo-500/60 focus-within:ring-1 focus-within:ring-indigo-500/30">
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              onChange={handleFileChange}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isUploading}
              title="Upload file to /mnt/uploads"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-800 bg-slate-900 text-slate-400 transition hover:border-slate-700 hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
            >
              {isUploading ? (
                <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
              ) : (
                <Paperclip className="h-4 w-4" />
              )}
            </button>

            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={handleTextareaChange}
              onKeyDown={handleKeyDown}
              disabled={composerBlocked}
              placeholder={
                pendingClarification
                  ? "Execution paused — answer the clarification card above to resume..."
                  : "Ask AgentFlow"
              }
              className="max-h-44 min-h-[36px] flex-1 resize-none bg-transparent py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            />

            {isRunning ? (
              <button
                type="button"
                onClick={onCancelRun}
                className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 text-xs font-semibold text-white shadow-sm transition hover:bg-rose-500"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleSend}
                disabled={!input.trim() || composerBlocked}
                className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 text-xs font-semibold text-white shadow-sm shadow-indigo-600/30 transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
              >
                <Send className="h-3.5 w-3.5" />
                <span>Send</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </main>
  );
};
