import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import { ChatWorkspace } from "./components/ChatWorkspace";
import { ExecutionPanel } from "./components/ExecutionPanel";
import { PlatformDrawer } from "./components/PlatformDrawer";
import { Workbench, type View } from "./components/Workbench";
import { Sidebar } from "./components/Sidebar";
import { useAgentStream } from "./hooks/useAgentStream";
import type {
  ArtifactsResponse,
  CheckpointInfo,
  CreateMemoryPayload,
  HealthResponse,
  InspectorTab,
  MCPServerInfo,
  MemoryItem,
  ModelProfileInfo,
  PlatformDrawerTab,
  SkillInfo,
  ThreadSummary,
} from "./types";

const EMPTY_ARTIFACTS: ArtifactsResponse = {
  uploads: [],
  outputs: [],
  workspace: [],
};

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  );
}

export const App: React.FC = () => {
  // System & Model state
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [models, setModels] = useState<ModelProfileInfo[]>([]);
  const [selectedModel, setSelectedModel] = useState<string>("mock");

  // Threads
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);

  // Inspector data
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("execution");
  const [artifacts, setArtifacts] = useState<ArtifactsResponse>(EMPTY_ARTIFACTS);
  const [artifactsLoading, setArtifactsLoading] = useState(false);
  const [checkpoints, setCheckpoints] = useState<CheckpointInfo[]>([]);
  const [checkpointsLoading, setCheckpointsLoading] = useState(false);

  // Platform Extensions (Memory / Skills / MCP)
  const [view, setView] = useState<View>();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<PlatformDrawerTab>("memory");
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [memoriesLoading, setMemoriesLoading] = useState(false);
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [skillsLoading, setSkillsLoading] = useState(false);
  const [mcpServers, setMcpServers] = useState<MCPServerInfo[]>([]);
  const [mcpLoading, setMcpLoading] = useState(false);

  // Action states & responsive overlays
  const [isResuming, setIsResuming] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [mobileLeftOpen, setMobileLeftOpen] = useState(false);
  const [mobileRightOpen, setMobileRightOpen] = useState(false);

  // Race-condition guards for rapid thread switching & async loaders
  const threadsRef = useRef<ThreadSummary[]>(threads);
  const activeThreadIdRef = useRef<string | null>(null);
  const detailSeqRef = useRef(0);
  const detailAbortRef = useRef<AbortController | null>(null);
  const artifactsSeqRef = useRef(0);
  const artifactsAbortRef = useRef<AbortController | null>(null);
  const checkpointsSeqRef = useRef(0);
  const checkpointsAbortRef = useRef<AbortController | null>(null);

  // Ref for SSE reconnect reconciliation callback (wired after loadThreadDetail is defined)
  const reconcileThreadRef = useRef<(threadId: string) => void>(() => {});

  const handleStreamReconnect = useCallback((reconnectedThreadId: string) => {
    reconcileThreadRef.current(reconnectedThreadId);
  }, []);

  const stream = useAgentStream(activeThreadId, {
    onReconnect: handleStreamReconnect,
  });
  const {
    hydrateFromThreadDetail,
    resetState: resetStreamState,
    appendOptimisticUserMessage,
    removeMessageById,
    markRunStarting,
    markRunCancelled,
    dismissError,
    setLocalError,
    waitForStreamReady,
    artifactRefreshToken,
    checkpointRefreshToken,
    memoryRefreshToken,
    threadStatusRefreshToken,
  } = stream;

  const setActiveThread = useCallback((nextId: string | null) => {
    activeThreadIdRef.current = nextId;
    setActiveThreadId(nextId);
  }, []);

  useEffect(() => {
    threadsRef.current = threads;
  }, [threads]);

  // Abort pending per-thread fetches on unmount
  useEffect(() => {
    return () => {
      detailAbortRef.current?.abort();
      artifactsAbortRef.current?.abort();
      checkpointsAbortRef.current?.abort();
    };
  }, []);

  // --- Data Loaders ---
  const fetchThreads = useCallback(async (): Promise<ThreadSummary[]> => {
    try {
      const res = await api.listThreads();
      const list = Array.isArray(res.threads) ? res.threads : [];
      setThreads(list);
      return list;
    } catch (err) {
      setLocalError(
        err instanceof Error ? `Failed to load sessions: ${err.message}` : "Failed to load sessions",
      );
      return [];
    }
  }, [setLocalError]);

  const fetchArtifacts = useCallback(
    async (threadId: string) => {
      artifactsAbortRef.current?.abort();
      const controller = new AbortController();
      artifactsAbortRef.current = controller;
      const seq = ++artifactsSeqRef.current;

      setArtifactsLoading(true);
      try {
        const res = await api.listArtifacts(threadId, controller.signal);
        if (
          controller.signal.aborted ||
          artifactsSeqRef.current !== seq ||
          activeThreadIdRef.current !== threadId
        ) {
          return;
        }
        setArtifacts({
          uploads: res.uploads ?? [],
          outputs: res.outputs ?? [],
          workspace: res.workspace ?? [],
        });
      } catch (err) {
        if (
          isAbortError(err) ||
          artifactsSeqRef.current !== seq ||
          activeThreadIdRef.current !== threadId
        ) {
          return;
        }
        setArtifacts(EMPTY_ARTIFACTS);
        setLocalError(
          err instanceof Error ? `Failed to load artifacts: ${err.message}` : "Failed to load artifacts",
        );
      } finally {
        if (artifactsSeqRef.current === seq) {
          setArtifactsLoading(false);
        }
      }
    },
    [setLocalError],
  );

  const fetchCheckpoints = useCallback(
    async (threadId: string) => {
      checkpointsAbortRef.current?.abort();
      const controller = new AbortController();
      checkpointsAbortRef.current = controller;
      const seq = ++checkpointsSeqRef.current;

      setCheckpointsLoading(true);
      try {
        const res = await api.listCheckpoints(threadId, controller.signal);
        if (
          controller.signal.aborted ||
          checkpointsSeqRef.current !== seq ||
          activeThreadIdRef.current !== threadId
        ) {
          return;
        }
        setCheckpoints(res.checkpoints ?? []);
      } catch (err) {
        if (
          isAbortError(err) ||
          checkpointsSeqRef.current !== seq ||
          activeThreadIdRef.current !== threadId
        ) {
          return;
        }
        setCheckpoints([]);
        setLocalError(
          err instanceof Error
            ? `Failed to load checkpoints: ${err.message}`
            : "Failed to load checkpoints",
        );
      } finally {
        if (checkpointsSeqRef.current === seq) {
          setCheckpointsLoading(false);
        }
      }
    },
    [setLocalError],
  );

  const fetchMemories = useCallback(async () => {
    setMemoriesLoading(true);
    try {
      const res = await api.listMemories("default");
      setMemories(res.memories ?? []);
    } catch (err) {
      setLocalError(
        err instanceof Error ? `Failed to load memories: ${err.message}` : "Failed to load memories",
      );
    } finally {
      setMemoriesLoading(false);
    }
  }, [setLocalError]);

  const fetchSkills = useCallback(async () => {
    setSkillsLoading(true);
    try {
      const res = await api.listSkills();
      setSkills(res.skills ?? []);
    } catch (err) {
      setLocalError(
        err instanceof Error ? `Failed to load skills: ${err.message}` : "Failed to load skills",
      );
    } finally {
      setSkillsLoading(false);
    }
  }, [setLocalError]);

  const fetchMcpServers = useCallback(async () => {
    setMcpLoading(true);
    try {
      const res = await api.listMcpServers();
      setMcpServers(res.servers ?? []);
    } catch (err) {
      setLocalError(
        err instanceof Error
          ? `Failed to load MCP servers: ${err.message}`
          : "Failed to load MCP servers",
      );
    } finally {
      setMcpLoading(false);
    }
  }, [setLocalError]);

  const loadThreadDetail = useCallback(
    async (threadId: string) => {
      detailAbortRef.current?.abort();
      const controller = new AbortController();
      detailAbortRef.current = controller;
      const seq = ++detailSeqRef.current;

      try {
        const detail = await api.getThread(threadId, controller.signal);
        if (
          controller.signal.aborted ||
          detailSeqRef.current !== seq ||
          activeThreadIdRef.current !== threadId
        ) {
          return;
        }
        hydrateFromThreadDetail(detail);
      } catch (err) {
        if (
          isAbortError(err) ||
          detailSeqRef.current !== seq ||
          activeThreadIdRef.current !== threadId
        ) {
          return;
        }
        setLocalError(err instanceof Error ? err.message : "Failed to load thread");
      }

      if (activeThreadIdRef.current === threadId) {
        await Promise.all([fetchArtifacts(threadId), fetchCheckpoints(threadId)]);
      }
    },
    [hydrateFromThreadDetail, setLocalError, fetchArtifacts, fetchCheckpoints],
  );

  // Wire reconnect reconciliation ref
  useEffect(() => {
    reconcileThreadRef.current = (threadId: string) => {
      if (activeThreadIdRef.current === threadId) {
        void loadThreadDetail(threadId);
      }
    };
  }, [loadThreadDetail]);

  // Initial bootstrap
  useEffect(() => {
    let cancelled = false;

    const bootstrap = async () => {
      try {
        const [healthRes, modelsRes] = await Promise.all([
          api.getHealth(),
          api.getModels(),
        ]);
        if (cancelled) return;
        setHealth(healthRes);
        setHealthError(false);
        setModels(modelsRes.profiles ?? []);
        setSelectedModel(
          modelsRes.default_profile || healthRes.default_model_profile || "mock",
        );
      } catch {
        if (!cancelled) setHealthError(true);
      }

      const [list] = await Promise.all([
        fetchThreads(),
        fetchMemories(),
        fetchSkills(),
        fetchMcpServers(),
      ]);

      if (!cancelled && list.length > 0 && activeThreadIdRef.current === null) {
        const firstId = list[0].thread_id;
        setActiveThread(firstId);
        await loadThreadDetail(firstId);
      }
    };

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [
    fetchThreads,
    fetchMemories,
    fetchSkills,
    fetchMcpServers,
    loadThreadDetail,
    setActiveThread,
  ]);

  // Reactive sync triggered by live SSE events
  useEffect(() => {
    if (activeThreadId && artifactRefreshToken > 0) {
      void fetchArtifacts(activeThreadId);
    }
  }, [activeThreadId, artifactRefreshToken, fetchArtifacts]);

  useEffect(() => {
    if (activeThreadId && checkpointRefreshToken > 0) {
      void fetchCheckpoints(activeThreadId);
    }
  }, [activeThreadId, checkpointRefreshToken, fetchCheckpoints]);

  useEffect(() => {
    if (memoryRefreshToken > 0) {
      void fetchMemories();
    }
  }, [memoryRefreshToken, fetchMemories]);

  useEffect(() => {
    if (threadStatusRefreshToken > 0) {
      void fetchThreads();
    }
  }, [threadStatusRefreshToken, fetchThreads]);

  // --- Handlers ---
  const handleSelectThread = async (threadId: string) => {
    if (threadId === activeThreadIdRef.current) {
      setMobileLeftOpen(false);
      return;
    }
    detailAbortRef.current?.abort();
    artifactsAbortRef.current?.abort();
    checkpointsAbortRef.current?.abort();

    setActiveThread(threadId);
    resetStreamState();
    setArtifacts(EMPTY_ARTIFACTS);
    setCheckpoints([]);
    setMobileLeftOpen(false);
    await loadThreadDetail(threadId);
  };

  const handleNewSession = async () => {
    try {
      const created = await api.createThread({});
      detailAbortRef.current?.abort();
      artifactsAbortRef.current?.abort();
      checkpointsAbortRef.current?.abort();

      setThreads((prev) => [created, ...prev.filter((t) => t.thread_id !== created.thread_id)]);
      setActiveThread(created.thread_id);
      resetStreamState();
      setArtifacts(EMPTY_ARTIFACTS);
      setCheckpoints([]);
      setMobileLeftOpen(false);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Failed to create session");
    }
  };

  const handleDeleteThread = async (threadId: string) => {
    try {
      await api.deleteThread(threadId);
      const wasActive = activeThreadIdRef.current === threadId;
      const nextThreadId = wasActive
        ? (threadsRef.current.find((t) => t.thread_id !== threadId)?.thread_id ?? null)
        : null;

      setThreads((prev) => prev.filter((t) => t.thread_id !== threadId));

      if (wasActive) {
        detailAbortRef.current?.abort();
        artifactsAbortRef.current?.abort();
        checkpointsAbortRef.current?.abort();
        resetStreamState();
        setArtifacts(EMPTY_ARTIFACTS);
        setCheckpoints([]);

        if (nextThreadId) {
          setActiveThread(nextThreadId);
          await loadThreadDetail(nextThreadId);
        } else {
          setActiveThread(null);
        }
      }
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Failed to delete session");
    }
  };

  const ensureActiveThread = async (): Promise<string> => {
    if (activeThreadIdRef.current) return activeThreadIdRef.current;
    const created = await api.createThread({});
    setThreads((prev) => [created, ...prev.filter((t) => t.thread_id !== created.thread_id)]);
    setActiveThread(created.thread_id);
    // Await EventSource open readiness (with short 400ms fallback) before posting run
    await waitForStreamReady(created.thread_id, 400);
    return created.thread_id;
  };

  const handleSendMessage = async (content: string) => {
    let optimisticId: string | null = null;
    try {
      const threadId = await ensureActiveThread();
      optimisticId = appendOptimisticUserMessage(content);
      const res = await api.startRun(threadId, {
        message: content,
        user_id: "default",
        model_profile: selectedModel,
      });
      markRunStarting(res.run_id);
      void fetchThreads();
    } catch (err) {
      if (optimisticId) {
        removeMessageById(optimisticId);
      }
      setLocalError(err instanceof Error ? err.message : "Failed to start run");
    }
  };

  const handleResumeClarification = async (answer: string) => {
    const threadId = activeThreadIdRef.current;
    if (!threadId) return;
    setIsResuming(true);
    let optimisticId: string | null = null;
    try {
      optimisticId = appendOptimisticUserMessage(answer);
      const res = await api.resumeRun(threadId, {
        answer,
        run_id: stream.pendingClarification?.run_id,
        user_id: "default",
      });
      markRunStarting(res.run_id);
      void fetchThreads();
    } catch (err) {
      if (optimisticId) {
        removeMessageById(optimisticId);
      }
      setLocalError(err instanceof Error ? err.message : "Failed to resume execution");
    } finally {
      setIsResuming(false);
    }
  };

  const handleCancelRun = async () => {
    const threadId = activeThreadIdRef.current;
    if (!threadId) return;
    try {
      await api.cancelRun(threadId);
      markRunCancelled();
      void fetchThreads();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Failed to cancel run");
    }
  };

  const handleUploadFile = async (file: File) => {
    setIsUploading(true);
    try {
      const threadId = await ensureActiveThread();
      await api.uploadFile(threadId, file);
      await fetchArtifacts(threadId);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "File upload failed");
    } finally {
      setIsUploading(false);
    }
  };

  // Platform Drawer Handlers
  const handleOpenDrawer = (tab: PlatformDrawerTab) => {
    setDrawerTab(tab);
    setDrawerOpen(true);
    if (tab === "memory") void fetchMemories();
    if (tab === "skills") void fetchSkills();
    if (tab === "mcp") void fetchMcpServers();
  };

  const handleCreateMemory = async (payload: CreateMemoryPayload) => {
    const created = await api.createMemory(payload);
    setMemories((prev) => [created, ...prev.filter((m) => m.id !== created.id)]);
  };

  const handleDeleteMemory = async (memoryId: string) => {
    await api.deleteMemory(memoryId);
    setMemories((prev) => prev.filter((m) => m.id !== memoryId));
  };

  const handleToggleSkill = async (name: string, enabled: boolean) => {
    const updated = await api.toggleSkill(name, enabled);
    setSkills((prev) => prev.map((s) => (s.name === name ? updated : s)));
  };

  const handleReloadSkills = async (): Promise<number> => {
    const res = await api.reloadSkills();
    setSkills(res.skills ?? []);
    return res.reloaded ?? res.skills?.length ?? 0;
  };

  const handleReloadMcp = async () => {
    const res = await api.reloadMcpServers();
    setMcpServers(res.servers ?? []);
  };

  const activeThread = threads.find((t) => t.thread_id === activeThreadId) ?? null;
  const mcpConnectedCount = mcpServers.filter((s) => s.connected).length;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-950 text-slate-100">
      {/* Desktop Left Sidebar */}
      <div className="hidden h-full w-[268px] shrink-0 lg:block">
        <Sidebar
          onView={(v) => {setMobileLeftOpen(false);setView(v)}}
          threads={threads}
          activeThreadId={activeThreadId}
          health={health}
          healthError={healthError}
          memoryCount={memories.length}
          skillsCount={skills.filter((s) => s.enabled).length}
          mcpConnectedCount={mcpConnectedCount}
          onSelectThread={(id) => void handleSelectThread(id)}
          onNewSession={() => void handleNewSession()}
          onDeleteThread={(id) => void handleDeleteThread(id)}
          onOpenDrawer={handleOpenDrawer}
        />
      </div>

      {/* Mobile Left Sidebar Drawer */}
      {mobileLeftOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/75 backdrop-blur-sm"
            onClick={() => setMobileLeftOpen(false)}
          />
          <div className="relative z-10 h-full w-[280px] max-w-[85vw]">
            <Sidebar
          onView={(v) => {setMobileLeftOpen(false);setView(v)}}
              threads={threads}
              activeThreadId={activeThreadId}
              health={health}
              healthError={healthError}
              memoryCount={memories.length}
              skillsCount={skills.filter((s) => s.enabled).length}
              mcpConnectedCount={mcpConnectedCount}
              onSelectThread={(id) => void handleSelectThread(id)}
              onNewSession={() => void handleNewSession()}
              onDeleteThread={(id) => void handleDeleteThread(id)}
              onOpenDrawer={(tab) => {
                setMobileLeftOpen(false);
                handleOpenDrawer(tab);
              }}
            />
          </div>
        </div>
      )}

      {/* Center Chat Workspace */}
      <ChatWorkspace
        threadTitle={activeThread?.title ?? "AgentFlow Studio"}
        messages={stream.messages}
        models={models}
        selectedModel={selectedModel}
        onSelectModel={setSelectedModel}
        isRunning={stream.isRunning}
        isResuming={isResuming}
        isUploading={isUploading}
        streamConnected={stream.streamConnected}
        errorMessage={stream.errorMessage}
        pendingClarification={stream.pendingClarification}
        uploadedFiles={artifacts.uploads.map((f) => ({
          name: f.name,
          virtual_path: f.virtual_path,
        }))}
        onSendMessage={(content) => void handleSendMessage(content)}
        onResumeClarification={(answer) => void handleResumeClarification(answer)}
        onCancelRun={() => void handleCancelRun()}
        onUploadFile={(file) => void handleUploadFile(file)}
        onDismissError={dismissError}
        onToggleLeftSidebar={() => setMobileLeftOpen((v) => !v)}
        onToggleRightInspector={() => setMobileRightOpen((v) => !v)}
      />

      {/* Desktop Right Inspector Panel */}
      <div className="hidden h-full w-[390px] shrink-0 xl:block 2xl:w-[420px]">
        <ExecutionPanel
          threadId={activeThreadId}
          activeTab={inspectorTab}
          onTabChange={setInspectorTab}
          plan={stream.plan}
          subagents={stream.subagents}
          toolCalls={stream.toolCalls}
          eventLogs={stream.eventLogs}
          artifacts={artifacts}
          artifactsLoading={artifactsLoading}
          isUploading={isUploading}
          onRefreshArtifacts={() => {
            if (activeThreadId) void fetchArtifacts(activeThreadId);
          }}
          onUploadFile={(file) => void handleUploadFile(file)}
          checkpoints={checkpoints}
          checkpointsLoading={checkpointsLoading}
          onRefreshCheckpoints={() => {
            if (activeThreadId) void fetchCheckpoints(activeThreadId);
          }}
        />
      </div>

      {/* Mobile / Tablet Right Inspector Drawer */}
      {mobileRightOpen && (
        <div className="fixed inset-0 z-40 flex justify-end xl:hidden">
          <div
            className="fixed inset-0 bg-slate-950/75 backdrop-blur-sm"
            onClick={() => setMobileRightOpen(false)}
          />
          <div className="relative z-10 h-full w-[390px] max-w-[92vw]">
            <ExecutionPanel
              threadId={activeThreadId}
              activeTab={inspectorTab}
              onTabChange={setInspectorTab}
              plan={stream.plan}
              subagents={stream.subagents}
              toolCalls={stream.toolCalls}
              eventLogs={stream.eventLogs}
              artifacts={artifacts}
              artifactsLoading={artifactsLoading}
              isUploading={isUploading}
              onRefreshArtifacts={() => {
                if (activeThreadId) void fetchArtifacts(activeThreadId);
              }}
              onUploadFile={(file) => void handleUploadFile(file)}
              checkpoints={checkpoints}
              checkpointsLoading={checkpointsLoading}
              onRefreshCheckpoints={() => {
                if (activeThreadId) void fetchCheckpoints(activeThreadId);
              }}
              onCloseMobile={() => setMobileRightOpen(false)}
            />
          </div>
        </div>
      )}

      {/* Platform Extensions Drawer (Memory / Skills / MCP) */}
      {view && <Workbench view={view} close={()=>setView(undefined)} send={(s)=>{setView(undefined);void handleSendMessage(s)}}/>}
      <PlatformDrawer
        open={drawerOpen}
        activeTab={drawerTab}
        onTabChange={setDrawerTab}
        onClose={() => setDrawerOpen(false)}
        memories={memories}
        memoriesLoading={memoriesLoading}
        onRefreshMemories={() => void fetchMemories()}
        onCreateMemory={handleCreateMemory}
        onDeleteMemory={handleDeleteMemory}
        skills={skills}
        skillsLoading={skillsLoading}
        onToggleSkill={handleToggleSkill}
        onReloadSkills={handleReloadSkills}
        mcpServers={mcpServers}
        mcpLoading={mcpLoading}
        onReloadMcp={handleReloadMcp}
      />
    </div>
  );
};

export default App;
