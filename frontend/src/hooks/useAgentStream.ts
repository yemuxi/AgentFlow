import { useCallback, useEffect, useRef, useState } from "react";
import { subscribeThreadStream } from "../api/client";
import type {
  AgentEvent,
  ChatMessage,
  ClarificationRequest,
  MiddlewareLogItem,
  PlanStep,
  RawBackendMessage,
  SubagentCardState,
  SubagentStatus,
  ThreadDetailResponse,
  ToolCallItem,
} from "../types";

const MAX_SEEN_EVENT_IDS = 2000;

export interface UseAgentStreamOptions {
  onReconnect?: (threadId: string) => void;
}

export interface UseAgentStreamState {
  messages: ChatMessage[];
  plan: PlanStep[];
  subagents: SubagentCardState[];
  toolCalls: ToolCallItem[];
  eventLogs: MiddlewareLogItem[];
  pendingClarification: ClarificationRequest | null;
  isRunning: boolean;
  streamConnected: boolean;
  errorMessage: string | null;
  activeRunId: string | null;
  artifactRefreshToken: number;
  memoryRefreshToken: number;
  checkpointRefreshToken: number;
  threadStatusRefreshToken: number;
}

export interface UseAgentStreamReturn extends UseAgentStreamState {
  hydrateFromThreadDetail: (detail: ThreadDetailResponse) => void;
  resetState: () => void;
  appendOptimisticUserMessage: (content: string) => string;
  removeMessageById: (messageId: string) => void;
  markRunStarting: (runId: string) => void;
  markRunCancelled: () => void;
  dismissError: () => void;
  setLocalError: (message: string) => void;
  waitForStreamReady: (targetThreadId: string, timeoutMs?: number) => Promise<void>;
}

function asString(value: unknown, fallback = ""): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function asNumber(value: unknown): number | undefined {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  return undefined;
}

function asStringArray(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const items = value
    .map((item) => (typeof item === "string" ? item : asString(item)))
    .filter(Boolean);
  return items.length > 0 ? items : undefined;
}

function normalizeSubagentStatus(raw: unknown): SubagentStatus {
  const s = asString(raw, "running").toLowerCase();
  switch (s) {
    case "pending":
    case "queued":
      return "pending";
    case "running":
    case "in_progress":
      return "running";
    case "completed":
    case "done":
    case "succeeded":
      return "completed";
    case "timed_out":
    case "timeout":
      return "timed_out";
    case "cancelled":
    case "canceled":
      return "cancelled";
    case "failed":
    case "error":
      return "failed";
    default:
      return "running";
  }
}

function extractPlanSteps(data: Record<string, unknown>): PlanStep[] | null {
  const candidate = Array.isArray(data.plan)
    ? data.plan
    : Array.isArray(data.steps)
      ? data.steps
      : null;
  if (!candidate) return null;

  return candidate
    .map((raw, idx) => {
      if (typeof raw === "string") {
        return { id: `step-${idx + 1}`, title: raw, status: "pending" };
      }
      if (raw && typeof raw === "object") {
        const obj = raw as Record<string, unknown>;
        return {
          id: asString(obj.id, `step-${idx + 1}`),
          title: asString(obj.title ?? obj.description ?? obj.name, `Step ${idx + 1}`),
          status: asString(obj.status, "pending"),
        };
      }
      return null;
    })
    .filter((item): item is PlanStep => item !== null);
}

function mapRawMessages(rawMessages: RawBackendMessage[]): ChatMessage[] {
  // Index role === "tool" outputs by tool_call_id so historical tool outputs survive reloads
  const toolOutputByCallId = new Map<string, string>();
  for (const raw of rawMessages) {
    if (raw.role === "tool" && raw.tool_call_id) {
      toolOutputByCallId.set(raw.tool_call_id, raw.content ?? "");
    }
  }

  const mapped: ChatMessage[] = [];
  for (let i = 0; i < rawMessages.length; i += 1) {
    const raw = rawMessages[i];
    if (raw.role === "system" || raw.role === "tool") continue;

    const toolCalls: ToolCallItem[] | undefined =
      raw.tool_calls && raw.tool_calls.length > 0
        ? raw.tool_calls.map((tc, idx) => {
            const callId = tc.call_id || tc.id || `${raw.id}-tc-${idx}`;
            const indexedOutput = toolOutputByCallId.get(callId);
            return {
              call_id: callId,
              tool: tc.tool || tc.name || "tool",
              args: tc.args ?? {},
              output: tc.output !== undefined ? tc.output : indexedOutput,
              status: "completed",
              duration_ms: tc.duration_ms,
              timestamp: raw.timestamp || new Date().toISOString(),
            };
          })
        : undefined;

    mapped.push({
      id: raw.id || `msg-${i}`,
      role: raw.role,
      content: raw.content ?? "",
      tool_calls: toolCalls,
      timestamp: raw.timestamp || new Date().toISOString(),
      isStreaming: false,
    });
  }
  return mapped;
}

function compactSummary(data: Record<string, unknown>): string {
  if(data.action==="route")return [data.route_type,data.complexity_level,data.reason_summary].join(" · ");
  if(data.action==="verification")return [data.passed?"Passed":"Incomplete",String(data.retry_count)+" retries",data.issues].join(" · ");
  if(data.action==="usage")return [data.model,(data.input_tokens??"?")+" in",(data.output_tokens??"?")+" out"].join(" · ");
  const direct =
    data.detail ?? data.message ?? data.reason ?? data.summary ?? data.description;
  if (typeof direct === "string" && direct.trim()) return direct;
  try {
    const serialized = JSON.stringify(data);
    return serialized.length > 220 ? `${serialized.slice(0, 220)}...` : serialized;
  } catch {
    return "";
  }
}

function recordSeenEventId(seen: Set<string>, id: string): void {
  seen.add(id);
  while (seen.size > MAX_SEEN_EVENT_IDS) {
    const oldest = seen.values().next().value;
    if (oldest !== undefined) {
      seen.delete(oldest);
    } else {
      break;
    }
  }
}

export function useAgentStream(
  threadId: string | null,
  options?: UseAgentStreamOptions,
): UseAgentStreamReturn {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [plan, setPlan] = useState<PlanStep[]>([]);
  const [subagents, setSubagents] = useState<SubagentCardState[]>([]);
  const [toolCalls, setToolCalls] = useState<ToolCallItem[]>([]);
  const [eventLogs, setEventLogs] = useState<MiddlewareLogItem[]>([]);
  const [pendingClarification, setPendingClarification] =
    useState<ClarificationRequest | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [streamConnected, setStreamConnected] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);

  const [artifactRefreshToken, setArtifactRefreshToken] = useState(0);
  const [memoryRefreshToken, setMemoryRefreshToken] = useState(0);
  const [checkpointRefreshToken, setCheckpointRefreshToken] = useState(0);
  const [threadStatusRefreshToken, setThreadStatusRefreshToken] = useState(0);

  const finishedRuns = useRef<Set<string>>(new Set());
  const seenEventIdsRef = useRef<Set<string>>(new Set());
  const activeThreadIdRef = useRef<string | null>(threadId);
  const connectedThreadIdRef = useRef<string | null>(null);
  const streamReadyWaitersRef = useRef<
    Array<{ threadId: string; resolve: () => void }>
  >([]);
  const onReconnectRef = useRef<((id: string) => void) | undefined>(
    options?.onReconnect,
  );

  useEffect(() => {
    activeThreadIdRef.current = threadId;
  }, [threadId]);

  useEffect(() => {
    onReconnectRef.current = options?.onReconnect;
  }, [options?.onReconnect]);

  const flushStreamWaiters = useCallback((readyThreadId: string) => {
    const remaining: Array<{ threadId: string; resolve: () => void }> = [];
    for (const waiter of streamReadyWaitersRef.current) {
      if (waiter.threadId === readyThreadId) {
        waiter.resolve();
      } else {
        remaining.push(waiter);
      }
    }
    streamReadyWaitersRef.current = remaining;
  }, []);

  const waitForStreamReady = useCallback(
    (targetThreadId: string, timeoutMs = 400): Promise<void> => {
      if (connectedThreadIdRef.current === targetThreadId) {
        return Promise.resolve();
      }
      return new Promise((resolve) => {
        let settled = false;
        const finish = () => {
          if (settled) return;
          settled = true;
          window.clearTimeout(timer);
          resolve();
        };
        const timer = window.setTimeout(finish, timeoutMs);
        streamReadyWaitersRef.current.push({
          threadId: targetThreadId,
          resolve: finish,
        });
      });
    },
    [],
  );

  const resetState = useCallback(() => {
    seenEventIdsRef.current.clear();
    setMessages([]);
    setPlan([]);
    setSubagents([]);
    setToolCalls([]);
    setEventLogs([]);
    setPendingClarification(null);
    setIsRunning(false);
    setErrorMessage(null);
    setActiveRunId(null);
  }, []);

  const applyInspectorEvent = useCallback(
    (
      event: AgentEvent,
      mutators: {
        updatePlan: (steps: PlanStep[]) => void;
        upsertSubagent: (card: SubagentCardState) => void;
        upsertToolCall: (updater: (prev: ToolCallItem[]) => ToolCallItem[]) => void;
        appendLog: (item: MiddlewareLogItem) => void;
      },
    ) => {
      const data = event.data ?? {};
      const ts = event.timestamp || new Date().toISOString();

      switch (event.type) {
        case "run_started": {
          const model = asString(data.model_profile ?? data.model);
          mutators.appendLog({
            id: event.id,
            middleware: "ExecutionEngine",
            action: "run_started",
            detail: model
              ? `Run ${event.run_id.slice(0, 8)} started (${model})`
              : `Run ${event.run_id.slice(0, 8)} started`,
            timestamp: ts,
            kind: "system",
          });
          break;
        }

        case "plan_update": {
          const steps = extractPlanSteps(data);
          if (steps) {
            mutators.updatePlan(steps);
            const completed = steps.filter((s) => s.status === "completed").length;
            mutators.appendLog({
              id: event.id,
              middleware: "PlanningMiddleware",
              action: "plan_update",
              detail: `Updated execution plan (${completed}/${steps.length} completed)`,
              timestamp: ts,
              kind: "middleware",
            });
          }
          break;
        }

        case "tool_start": {
          const callId = asString(
            data.tool_call_id ?? data.call_id ?? data.id,
            event.id,
          );
          const toolName = asString(
            data.tool_name ?? data.tool ?? data.name,
            "unknown_tool",
          );
          const args = data.tool_args ?? data.args ?? data.input ?? data.arguments ?? {};
          const subagentId = asString(data.subagent_id) || undefined;
          const item: ToolCallItem = {
            call_id: callId,
            tool: toolName,
            args,
            status: "running",
            subagent_id: subagentId,
            timestamp: ts,
          };

          mutators.upsertToolCall((prev) => {
            const exists = prev.some((c) => c.call_id === callId);
            if (exists) {
              return prev.map((c) => (c.call_id === callId ? { ...c, ...item } : c));
            }
            return [...prev, item];
          });

          mutators.appendLog({
            id: event.id,
            middleware: subagentId ? `Subagent:${subagentId.slice(0, 6)}` : "ToolExecutor",
            action: `call ${toolName}`,
            detail:
              typeof args === "string"
                ? args.slice(0, 160)
                : JSON.stringify(args).slice(0, 160),
            timestamp: ts,
            kind: "tool",
          });
          break;
        }

        case "tool_end": {
          const callId = asString(data.tool_call_id ?? data.call_id ?? data.id);
          const toolName = asString(data.tool_name ?? data.tool ?? data.name, "tool");
          const isErr =
            Boolean(data.error) || asString(data.status).toLowerCase() === "error";
          const output =
            data.output_preview ?? data.output ?? data.result ?? data.error ?? "";
          const durationMs = asNumber(data.duration_ms);
          const subagentId = asString(data.subagent_id) || undefined;

          mutators.upsertToolCall((prev) => {
            let matched = false;
            const next = prev.map((c) => {
              if (
                (callId && c.call_id === callId) ||
                (!callId && !matched && c.tool === toolName && c.status === "running")
              ) {
                matched = true;
                return {
                  ...c,
                  status: isErr ? ("error" as const) : ("completed" as const),
                  output,
                  duration_ms: durationMs ?? c.duration_ms,
                };
              }
              return c;
            });
            if (!matched) {
              next.push({
                call_id: callId || event.id,
                tool: toolName,
                args: data.tool_args ?? data.args ?? {},
                output,
                status: isErr ? "error" : "completed",
                duration_ms: durationMs,
                subagent_id: subagentId,
                timestamp: ts,
              });
            }
            return next;
          });

          mutators.appendLog({
            id: event.id,
            middleware: subagentId ? `Subagent:${subagentId.slice(0, 6)}` : "ToolExecutor",
            action: `${toolName} ${isErr ? "failed" : "completed"}`,
            detail:
              durationMs !== undefined
                ? `Finished in ${Math.round(durationMs)}ms`
                : asString(output).slice(0, 140),
            timestamp: ts,
            kind: "tool",
          });
          break;
        }

        case "subagent_update": {
          const subId = asString(data.subagent_id ?? data.id, event.id);
          const card: SubagentCardState = {
            subagent_id: subId,
            profile: asString(data.profile ?? data.role, "general"),
            title: asString(
              data.title ?? data.task ?? data.name,
              `Subagent ${subId.slice(0, 6)}`,
            ),
            status: normalizeSubagentStatus(data.status),
            duration_ms: asNumber(data.duration_ms),
            summary: asString(data.summary ?? data.result ?? data.output) || undefined,
            error: asString(data.error) || undefined,
            updated_at: ts,
          };
          mutators.upsertSubagent(card);
          mutators.appendLog({
            id: event.id,
            middleware: "SubagentOrchestrator",
            action: `${card.profile} → ${card.status}`,
            detail: card.summary || card.error || card.title,
            timestamp: ts,
            kind: "system",
          });
          break;
        }

        case "middleware_event": {
          const mw = asString(data.middleware ?? data.name, "Middleware");
          const action = asString(data.action ?? data.event ?? data.status, "triggered");
          const detail = compactSummary(data);
          mutators.appendLog({
            id: event.id,
            middleware: mw,
            action,
            detail,
            timestamp: ts,
            kind: "middleware",
          });
          break;
        }

        case "clarification_required": {
          const question = asString(data.question ?? data.prompt, "Clarification required");
          mutators.appendLog({
            id: event.id,
            middleware: "ClarificationMiddleware",
            action: "interrupt",
            detail: question.slice(0, 180),
            timestamp: ts,
            kind: "middleware",
          });
          break;
        }

        case "artifact_created": {
          const path = asString(data.virtual_path ?? data.path ?? data.name, "artifact");
          mutators.appendLog({
            id: event.id,
            middleware: "SandboxFS",
            action: "artifact_created",
            detail: path,
            timestamp: ts,
            kind: "artifact",
          });
          break;
        }

        case "memory_updated": {
          const count = asNumber(data.count);
          const key = asString(data.key ?? data.summary);
          mutators.appendLog({
            id: event.id,
            middleware: "LongTermMemory",
            action: "memory_updated",
            detail:
              key ||
              (count !== undefined
                ? `Updated ${count} memory item(s)`
                : "Persisted user memory"),
            timestamp: ts,
            kind: "memory",
          });
          break;
        }

        case "done": {
          const doneStatus = asString(data.status, "completed");
          mutators.appendLog({
            id: event.id,
            middleware: "ExecutionEngine",
            action: `done (${doneStatus})`,
            detail: `Run ${event.run_id.slice(0, 8)} ${doneStatus}`,
            timestamp: ts,
            kind: "system",
          });
          break;
        }

        case "error": {
          const errText = asString(data.error ?? data.message, "Unknown execution error");
          mutators.appendLog({
            id: event.id,
            middleware: "ExecutionEngine",
            action: "error",
            detail: errText,
            timestamp: ts,
            kind: "system",
          });
          break;
        }

        default:
          break;
      }
    },
    [],
  );

  const handleLiveEvent = useCallback(
    (event: AgentEvent) => {
      if (event.thread_id && event.thread_id !== activeThreadIdRef.current) {
        return;
      }
      if (event.id && seenEventIdsRef.current.has(event.id)) {
        return;
      }
      if (event.id) {
        recordSeenEventId(seenEventIdsRef.current, event.id);
      }

      const data = event.data ?? {};
      const ts = event.timestamp || new Date().toISOString();

      if (event.type === "done" || event.type === "error") recordSeenEventId(finishedRuns.current, event.run_id);
      if (event.type === "run_started") {
        setSubagents([]);
        setToolCalls([]);
        setEventLogs([]);
        if (data.command_type !== "resume_run") setPlan([]);
      }
      applyInspectorEvent(event, {
        updatePlan: (steps) => setPlan(steps),
        upsertSubagent: (card) =>
          setSubagents((prev) => {
            const idx = prev.findIndex((s) => s.subagent_id === card.subagent_id);
            if (idx === -1) return [...prev, card];
            const next = [...prev];
            next[idx] = {
              ...next[idx],
              ...card,
              summary: card.summary ?? next[idx].summary,
              error: card.error ?? next[idx].error,
              duration_ms: card.duration_ms ?? next[idx].duration_ms,
            };
            return next;
          }),
        upsertToolCall: (updater) => setToolCalls(updater),
        appendLog: (item) =>
          setEventLogs((prev) => {
            const next = [...prev, item];
            return next.length > 250 ? next.slice(next.length - 250) : next;
          }),
      });

      switch (event.type) {
        case "run_started": {
          setIsRunning(true);
          setErrorMessage(null);
          setPendingClarification(null);
          setActiveRunId(event.run_id);
          setThreadStatusRefreshToken((n) => n + 1);
          setMessages((prev) => {
            const last = prev[prev.length - 1];
            if (last && last.role === "assistant" && last.isStreaming) {
              return prev;
            }
            return [
              ...prev,
              {
                id: `assistant-${event.run_id}-${Date.now()}`,
                role: "assistant",
                content: "",
                thinking: "",
                tool_calls: [],
                timestamp: ts,
                isStreaming: true,
              },
            ];
          });
          break;
        }

        case "thinking": {
          const delta = asString(data.delta ?? data.content ?? data.thinking ?? data.text);
          if (!delta) break;
          setMessages((prev) => {
            const next = [...prev];
            let last = next[next.length - 1];
            if (!last || last.role !== "assistant" || !last.isStreaming) {
              last = {
                id: `assistant-${event.run_id}-${Date.now()}`,
                role: "assistant",
                content: "",
                thinking: delta,
                tool_calls: [],
                timestamp: ts,
                isStreaming: true,
              };
              next.push(last);
            } else {
              next[next.length - 1] = {
                ...last,
                thinking: `${last.thinking ?? ""}${delta}`,
              };
            }
            return next;
          });
          break;
        }

        case "token": {
          const delta = asString(data.delta ?? data.token ?? data.content ?? data.text);
          if (!delta) break;
          setIsRunning(true);
          setMessages((prev) => {
            const next = [...prev];
            let last = next[next.length - 1];
            if (!last || last.role !== "assistant" || !last.isStreaming) {
              last = {
                id: `assistant-${event.run_id}-${Date.now()}`,
                role: "assistant",
                content: delta,
                thinking: "",
                tool_calls: [],
                timestamp: ts,
                isStreaming: true,
              };
              next.push(last);
            } else {
              next[next.length - 1] = {
                ...last,
                content: `${last.content}${delta}`,
              };
            }
            return next;
          });
          break;
        }

        case "tool_start": {
          const callId = asString(
            data.tool_call_id ?? data.call_id ?? data.id,
            event.id,
          );
          const toolName = asString(
            data.tool_name ?? data.tool ?? data.name,
            "unknown_tool",
          );
          const newCall: ToolCallItem = {
            call_id: callId,
            tool: toolName,
            args: data.tool_args ?? data.args ?? data.input ?? data.arguments ?? {},
            status: "running",
            subagent_id: asString(data.subagent_id) || undefined,
            timestamp: ts,
          };

          setMessages((prev) => {
            const next = [...prev];
            let last = next[next.length - 1];
            if (!last || last.role !== "assistant" || !last.isStreaming) {
              last = {
                id: `assistant-${event.run_id}-${Date.now()}`,
                role: "assistant",
                content: "",
                thinking: "",
                tool_calls: [newCall],
                timestamp: ts,
                isStreaming: true,
              };
              next.push(last);
            } else {
              const existing = last.tool_calls ?? [];
              const updatedCalls = existing.some((c) => c.call_id === callId)
                ? existing.map((c) => (c.call_id === callId ? { ...c, ...newCall } : c))
                : [...existing, newCall];
              next[next.length - 1] = { ...last, tool_calls: updatedCalls };
            }
            return next;
          });
          break;
        }

        case "tool_end": {
          const callId = asString(data.tool_call_id ?? data.call_id ?? data.id);
          const toolName = asString(data.tool_name ?? data.tool ?? data.name, "tool");
          const isErr =
            Boolean(data.error) || asString(data.status).toLowerCase() === "error";
          const output =
            data.output_preview ?? data.output ?? data.result ?? data.error ?? "";
          const durationMs = asNumber(data.duration_ms);

          setCheckpointRefreshToken((n) => n + 1);
          setMessages((prev) => {
            const next = [...prev];
            const lastIdx = next.length - 1;
            const last = next[lastIdx];
            if (!last || last.role !== "assistant") return prev;

            const existing = last.tool_calls ?? [];
            let matched = false;
            const updatedCalls = existing.map((c) => {
              if (
                (callId && c.call_id === callId) ||
                (!callId && !matched && c.tool === toolName && c.status === "running")
              ) {
                matched = true;
                return {
                  ...c,
                  status: isErr ? ("error" as const) : ("completed" as const),
                  output,
                  duration_ms: durationMs ?? c.duration_ms,
                };
              }
              return c;
            });

            if (!matched) {
              updatedCalls.push({
                call_id: callId || event.id,
                tool: toolName,
                args: data.tool_args ?? data.args ?? {},
                output,
                status: isErr ? "error" : "completed",
                duration_ms: durationMs,
                subagent_id: asString(data.subagent_id) || undefined,
                timestamp: ts,
              });
            }

            next[lastIdx] = { ...last, tool_calls: updatedCalls };
            return next;
          });
          break;
        }

        case "plan_update": {
          setCheckpointRefreshToken((n) => n + 1);
          break;
        }

        case "clarification_required": {
          const question = asString(
            data.question ?? data.prompt,
            "Please clarify your requirements before I continue.",
          );
          const options = asStringArray(data.options ?? data.choices);
          setPendingClarification({
            question,
            options,
            run_id: asString(data.run_id, event.run_id) || undefined,
          });
          setIsRunning(false);
          setCheckpointRefreshToken((n) => n + 1);
          setThreadStatusRefreshToken((n) => n + 1);
          setMessages((prev) =>
            prev.map((m, idx) =>
              idx === prev.length - 1 && m.role === "assistant" && m.isStreaming
                ? { ...m, isStreaming: false }
                : m,
            ),
          );
          break;
        }

        case "artifact_created": {
          setArtifactRefreshToken((n) => n + 1);
          break;
        }

        case "memory_updated": {
          setMemoryRefreshToken((n) => n + 1);
          break;
        }

        case "done": {
          const doneStatus = asString(data.status, "completed");
          const finalAnswer = asString(
            data.final_answer ?? data.content ?? data.response ?? data.answer,
          );
          setIsRunning(false);
          setActiveRunId(null);
          if (doneStatus === "completed") {
            // If an LLM forgot a final update_plan call, settle any leftover in_progress steps cleanly.
            setPlan((prev) =>
              prev.some((step) => step.status === "in_progress")
                ? prev.map((step) =>
                    step.status === "in_progress" ? { ...step, status: "done" } : step,
                  )
                : prev,
            );
          } else if (doneStatus === "partial") {
            setErrorMessage("Partial result · Review the verification details in Execution.");
          } else if (doneStatus === "failed" || doneStatus === "error") {
            const errMsg = asString(data.error ?? data.message);
            if (errMsg) setErrorMessage(errMsg);
          }
          setArtifactRefreshToken((n) => n + 1);
          setCheckpointRefreshToken((n) => n + 1);
          setThreadStatusRefreshToken((n) => n + 1);
          setMessages((prev) => {
            if (prev.length === 0) {
              return finalAnswer
                ? [
                    {
                      id: `assistant-${event.run_id}-done`,
                      role: "assistant",
                      content: finalAnswer,
                      timestamp: ts,
                      isStreaming: false,
                    },
                  ]
                : prev;
            }
            const next = [...prev];
            const last = next[next.length - 1];
            if (last.role === "assistant") {
              next[next.length - 1] = {
                ...last,
                content: last.content || finalAnswer,
                isStreaming: false,
              };
            } else if (finalAnswer) {
              next.push({
                id: `assistant-${event.run_id}-done`,
                role: "assistant",
                content: finalAnswer,
                timestamp: ts,
                isStreaming: false,
              });
            }
            return next;
          });
          break;
        }

        case "error": {
          const errText = asString(data.error ?? data.message, "Agent execution failed.");
          setErrorMessage(errText);
          setIsRunning(false);
          setActiveRunId(null);
          setThreadStatusRefreshToken((n) => n + 1);
          setMessages((prev) =>
            prev.map((m, idx) =>
              idx === prev.length - 1 && m.role === "assistant" && m.isStreaming
                ? { ...m, isStreaming: false }
                : m,
            ),
          );
          break;
        }

        default:
          break;
      }
    },
    [applyInspectorEvent],
  );

  useEffect(() => {
    if (!threadId) {
      connectedThreadIdRef.current = null;
      setStreamConnected(false);
      return;
    }

    let hadError = false;
    const unsubscribe = subscribeThreadStream(
      threadId,
      {
        onEvent: handleLiveEvent,
        onOpen: () => {
          connectedThreadIdRef.current = threadId;
          setStreamConnected(true);
          flushStreamWaiters(threadId);
          if (hadError) {
            hadError = false;
            onReconnectRef.current?.(threadId);
          }
        },
        onError: () => {
          hadError = true;
          if (connectedThreadIdRef.current === threadId) {
            connectedThreadIdRef.current = null;
          }
          setStreamConnected(false);
        },
      },
      false,
    );

    return () => {
      unsubscribe();
      if (connectedThreadIdRef.current === threadId) {
        connectedThreadIdRef.current = null;
      }
      setStreamConnected(false);
    };
  }, [threadId, handleLiveEvent, flushStreamWaiters]);

  const hydrateFromThreadDetail = useCallback(
    (detail: ThreadDetailResponse) => {
      seenEventIdsRef.current.clear();

      let nextPlan: PlanStep[] = Array.isArray(detail.plan) ? [...detail.plan] : [];
      const subagentMap = new Map<string, SubagentCardState>();
      let nextToolCalls: ToolCallItem[] = [];
      const nextLogs: MiddlewareLogItem[] = [];

      const recentEvents = Array.isArray(detail.recent_events) ? detail.recent_events : [];
      for (const ev of recentEvents) {
        if (ev.id) recordSeenEventId(seenEventIdsRef.current, ev.id);
        if (ev.type === "run_started") {
          subagentMap.clear();
          nextToolCalls = [];
          nextLogs.length = 0;
        }
        applyInspectorEvent(ev, {
          updatePlan: (steps) => {
            nextPlan = steps;
          },
          upsertSubagent: (card) => {
            const existing = subagentMap.get(card.subagent_id);
            subagentMap.set(card.subagent_id, existing ? { ...existing, ...card } : card);
          },
          upsertToolCall: (updater) => {
            nextToolCalls = updater(nextToolCalls);
          },
          appendLog: (item) => {
            nextLogs.push(item);
          },
        });
      }

      setMessages(mapRawMessages(detail.messages ?? []));
      setPlan(nextPlan);
      setSubagents(Array.from(subagentMap.values()));
      setToolCalls(nextToolCalls);
      setEventLogs(nextLogs.slice(-250));
      setPendingClarification(detail.pending_clarification ?? null);
      setIsRunning(detail.thread?.status === "running");
      setErrorMessage(null);
      setActiveRunId(null);
    },
    [applyInspectorEvent],
  );

  const appendOptimisticUserMessage = useCallback((content: string): string => {
    const id = `user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const now = new Date().toISOString();
    setMessages((prev) => [
      ...prev,
      {
        id,
        role: "user",
        content,
        timestamp: now,
      },
    ]);
    return id;
  }, []);

  const removeMessageById = useCallback((messageId: string) => {
    setMessages((prev) => prev.filter((m) => m.id !== messageId));
  }, []);

  const markRunStarting = useCallback((runId: string) => {
    // A fast command can finish over SSE before the HTTP 202 reaches the browser.
    if (finishedRuns.current.has(runId)) return;
    const now = new Date().toISOString();
    setIsRunning(true);
    setErrorMessage(null);
    setPendingClarification(null);
    setActiveRunId(runId);
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last && last.role === "assistant" && last.isStreaming) return prev;
      return [
        ...prev,
        {
          id: `assistant-${runId}`,
          role: "assistant",
          content: "",
          thinking: "",
          tool_calls: [],
          timestamp: now,
          isStreaming: true,
        },
      ];
    });
  }, []);

  const markRunCancelled = useCallback(() => {
    setIsRunning(false);
    setActiveRunId(null);
    setMessages((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m)),
    );
  }, []);

  const dismissError = useCallback(() => setErrorMessage(null), []);
  const setLocalError = useCallback((message: string) => setErrorMessage(message), []);

  return {
    messages,
    plan,
    subagents,
    toolCalls,
    eventLogs,
    pendingClarification,
    isRunning,
    streamConnected,
    errorMessage,
    activeRunId,
    artifactRefreshToken,
    memoryRefreshToken,
    checkpointRefreshToken,
    threadStatusRefreshToken,
    hydrateFromThreadDetail,
    resetState,
    appendOptimisticUserMessage,
    removeMessageById,
    markRunStarting,
    markRunCancelled,
    dismissError,
    setLocalError,
    waitForStreamReady,
  };
}
