// Canonical AgentFlow API & SSE Types — strictly aligned with backend/agentflow/events.py

export const EVENT_TYPES = [
  "run_started",
  "token",
  "thinking",
  "plan_update",
  "tool_start",
  "tool_end",
  "subagent_update",
  "middleware_event",
  "clarification_required",
  "artifact_created",
  "memory_updated",
  "done",
  "error",
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

export interface AgentEvent {
  id: string;
  thread_id: string;
  run_id: string;
  type: EventType;
  data: Record<string, unknown>;
  timestamp: string;
}

// --- Event payload helpers ---

export interface PlanStep {
  id: string;
  title: string;
  status: "pending" | "in_progress" | "running" | "completed" | "failed" | string;
}

export type SubagentStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "timed_out"
  | "cancelled";

export interface SubagentCardState {
  subagent_id: string;
  profile: string;
  title: string;
  status: SubagentStatus;
  duration_ms?: number;
  summary?: string;
  error?: string;
  updated_at?: string;
}

export interface ToolCallItem {
  call_id: string;
  tool: string;
  args: unknown;
  output?: unknown;
  status: "running" | "completed" | "error";
  duration_ms?: number;
  subagent_id?: string;
  timestamp: string;
}

export interface MiddlewareLogItem {
  id: string;
  middleware: string;
  action: string;
  detail: string;
  timestamp: string;
  kind?: "middleware" | "tool" | "artifact" | "memory" | "system";
}

export interface ClarificationRequest {
  question: string;
  options?: string[];
  run_id?: string;
}

// --- REST API Types ---

export interface HealthResponse {
  status: string;
  mode: string;
  sandbox_mode: string;
  checkpointer: string;
  default_model_profile: string;
}

export interface ModelProfileInfo {
  name: string;
  provider: string;
  model: string;
  available: boolean;
}

export interface ModelsResponse {
  default_profile: string;
  profiles: ModelProfileInfo[];
}

export interface ThreadSummary {
  thread_id: string;
  title: string;
  status: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ThreadsListResponse {
  threads: ThreadSummary[];
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system" | "tool" | string;
  content: string;
  thinking?: string;
  tool_calls?: ToolCallItem[];
  timestamp: string;
  isStreaming?: boolean;
}

export interface RawBackendMessage {
  id: string;
  role: string;
  content: string;
  tool_call_id?: string;
  tool_calls?: Array<{
    id?: string;
    call_id?: string;
    name?: string;
    tool?: string;
    args?: unknown;
    output?: unknown;
    duration_ms?: number;
  }>;
  timestamp?: string;
}

export interface ThreadDetailResponse {
  thread: ThreadSummary;
  messages: RawBackendMessage[];
  plan: PlanStep[];
  pending_clarification: ClarificationRequest | null;
  recent_events: AgentEvent[];
}

export interface RunStartResponse {
  run_id: string;
  thread_id: string;
  status: string;
}

export interface CheckpointInfo {
  checkpoint_id: string;
  step: number;
  created_at: string;
  next: string[];
}

export interface CheckpointsResponse {
  checkpoints: CheckpointInfo[];
}

export interface FileEntry {
  name: string;
  virtual_path: string;
  size: number;
  modified_at?: string;
  updated_at?: string;
  is_dir?: boolean;
}

export interface ArtifactsResponse {
  uploads: FileEntry[];
  outputs: FileEntry[];
  workspace: FileEntry[];
}

export interface UploadResponse {
  name: string;
  virtual_path: string;
  size: number;
}

export interface MemoryItem {
  id: string;
  user_id: string;
  category: "profile" | "preference" | "fact" | string;
  key: string;
  content: string;
  confidence: number;
  updated_at: string;
}

export interface MemoriesResponse {
  memories: MemoryItem[];
}

export interface CreateMemoryPayload {
  user_id?: string;
  category: string;
  key: string;
  content: string;
  confidence?: number;
}

export interface SkillInfo {
  name: string;
  description: string;
  tags: string[];
  enabled: boolean;
  path: string;
}

export interface SkillsResponse {
  skills: SkillInfo[];
}

export interface SkillsReloadResponse {
  reloaded: number;
  skills: SkillInfo[];
}

export interface MCPServerInfo {
  name: string;
  transport: string;
  enabled: boolean;
  connected: boolean;
  tools: string[];
  description: string;
  error?: string | null;
}

export interface MCPServersResponse {
  servers: MCPServerInfo[];
}

export type PlatformDrawerTab = "memory" | "skills" | "mcp";
export type InspectorTab = "execution" | "artifacts" | "checkpoints";
