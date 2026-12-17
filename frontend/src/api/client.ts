import {
  EVENT_TYPES,
  type AgentEvent,
  type ArtifactsResponse,
  type CheckpointsResponse,
  type CreateMemoryPayload,
  type HealthResponse,
  type MCPServersResponse,
  type MemoriesResponse,
  type MemoryItem,
  type ModelsResponse,
  type RunStartResponse,
  type SkillInfo,
  type SkillsReloadResponse,
  type SkillsResponse,
  type ThreadDetailResponse,
  type ThreadsListResponse,
  type ThreadSummary,
  type UploadResponse,
} from "../types";

const API_BASE = "/api";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(`API ${status}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

interface FastApiErrorPayload {
  detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>;
  message?: string;
}

function formatErrorDetail(payload: FastApiErrorPayload, fallback: string): string {
  if (typeof payload.detail === "string" && payload.detail.trim()) {
    return payload.detail;
  }
  if (Array.isArray(payload.detail) && payload.detail.length > 0) {
    const parts = payload.detail
      .map((item) => {
        if (typeof item === "string") return item;
        const loc =
          Array.isArray(item.loc) && item.loc.length > 0
            ? `${item.loc.join(".")}: `
            : "";
        return item.msg ? `${loc}${item.msg}` : "";
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join("; ");
  }
  if (typeof payload.message === "string" && payload.message.trim()) {
    return payload.message;
  }
  return fallback;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (!(init?.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    let detail = response.statusText || "Request failed";
    try {
      const payload = (await response.json()) as FastApiErrorPayload;
      detail = formatErrorDetail(payload, detail);
    } catch {
      try {
        const text = await response.text();
        if (text) detail = text.slice(0, 300);
      } catch {
        // ignore body parse failure
      }
    }
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

export const api = {
  // Health & Models
  getHealth: () => requestJson<HealthResponse>("/health"),
  getModels: () => requestJson<ModelsResponse>("/models"),

  // Threads
  listThreads: () => requestJson<ThreadsListResponse>("/threads"),

  createThread: (payload?: { title?: string; user_id?: string }) =>
    requestJson<ThreadSummary>("/threads", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),

  getThread: (threadId: string, signal?: AbortSignal) =>
    requestJson<ThreadDetailResponse>(`/threads/${encodeURIComponent(threadId)}`, {
      signal,
    }),

  deleteThread: (threadId: string) =>
    requestJson<{ deleted: boolean }>(`/threads/${encodeURIComponent(threadId)}`, {
      method: "DELETE",
    }),

  // Runs, Resume & Cancel
  startRun: (
    threadId: string,
    payload: { message: string; user_id?: string; model_profile?: string },
  ) =>
    requestJson<RunStartResponse>(`/threads/${encodeURIComponent(threadId)}/runs`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  resumeRun: (
    threadId: string,
    payload: { answer: string; run_id?: string; user_id?: string },
  ) =>
    requestJson<RunStartResponse>(`/threads/${encodeURIComponent(threadId)}/resume`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  cancelRun: (threadId: string) =>
    requestJson<{ cancelled: boolean }>(`/threads/${encodeURIComponent(threadId)}/cancel`, {
      method: "POST",
    }),

  // Checkpoints & Artifacts
  listCheckpoints: (threadId: string, signal?: AbortSignal) =>
    requestJson<CheckpointsResponse>(
      `/threads/${encodeURIComponent(threadId)}/checkpoints`,
      { signal },
    ),

  listArtifacts: (threadId: string, signal?: AbortSignal) =>
    requestJson<ArtifactsResponse>(
      `/threads/${encodeURIComponent(threadId)}/artifacts`,
      { signal },
    ),

  uploadFile: (threadId: string, file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return requestJson<UploadResponse>(
      `/threads/${encodeURIComponent(threadId)}/uploads`,
      {
        method: "POST",
        body: formData,
      },
    );
  },

  artifactContentUrl: (threadId: string, virtualPath: string) =>
    `${API_BASE}/threads/${encodeURIComponent(threadId)}/artifacts/content?path=${encodeURIComponent(virtualPath)}`,

  fetchArtifactText: async (
    threadId: string,
    virtualPath: string,
    signal?: AbortSignal,
  ): Promise<string> => {
    const res = await fetch(
      `${API_BASE}/threads/${encodeURIComponent(threadId)}/artifacts/content?path=${encodeURIComponent(virtualPath)}`,
      { signal },
    );
    if (!res.ok) {
      throw new ApiError(res.status, `Failed to load artifact: ${virtualPath}`);
    }
    return res.text();
  },

  // Long-Term Memory
  listMemories: (userId = "default") =>
    requestJson<MemoriesResponse>(
      `/memories?user_id=${encodeURIComponent(userId)}`,
    ),

  createMemory: (payload: CreateMemoryPayload) =>
    requestJson<MemoryItem>("/memories", {
      method: "POST",
      body: JSON.stringify({ user_id: "default", ...payload }),
    }),

  deleteMemory: (memoryId: string) =>
    requestJson<{ deleted: boolean }>(`/memories/${encodeURIComponent(memoryId)}`, {
      method: "DELETE",
    }),

  // Skills
  listSkills: () => requestJson<SkillsResponse>("/skills"),

  toggleSkill: (name: string, enabled: boolean) =>
    requestJson<SkillInfo>(`/skills/${encodeURIComponent(name)}/toggle`, {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),

  reloadSkills: () =>
    requestJson<SkillsReloadResponse>("/skills/reload", {
      method: "POST",
    }),

  // MCP Servers
  listMcpServers: () => requestJson<MCPServersResponse>("/mcp/servers"),

  reloadMcpServers: () =>
    requestJson<MCPServersResponse>("/mcp/reload", {
      method: "POST",
    }),
};

export interface StreamHandlers {
  onEvent: (event: AgentEvent) => void;
  onOpen?: () => void;
  onError?: (err: Event) => void;
}

export function subscribeThreadStream(
  threadId: string,
  handlers: StreamHandlers,
  replay = false,
): () => void {
  const url = `${API_BASE}/threads/${encodeURIComponent(threadId)}/stream?replay=${replay ? "true" : "false"}`;
  const source = new EventSource(url);

  const handleRawMessage = (rawEvent: MessageEvent<string>) => {
    if (!rawEvent.data) return;
    try {
      const parsed = JSON.parse(rawEvent.data) as AgentEvent;
      if (parsed && typeof parsed.type === "string") {
        handlers.onEvent(parsed);
      }
    } catch {
      // ignore heartbeat / non-JSON comment chunks
    }
  };

  source.onopen = () => {
    handlers.onOpen?.();
  };

  source.onerror = (err) => {
    handlers.onError?.(err);
  };

  // Subscribe to all canonical named SSE event types from backend/agentflow/events.py
  for (const eventType of EVENT_TYPES) {
    source.addEventListener(eventType, handleRawMessage as EventListener);
  }
  // Also listen to default unnamed messages as fallback
  source.onmessage = handleRawMessage;

  return () => {
    for (const eventType of EVENT_TYPES) {
      source.removeEventListener(eventType, handleRawMessage as EventListener);
    }
    source.close();
  };
}
