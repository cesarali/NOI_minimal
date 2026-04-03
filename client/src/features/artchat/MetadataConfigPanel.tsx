import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { j } from "../../api/base";

export type MetadataConfigPanelProps = {
  agentId: string;
  chatEngineId: string;
  museumId: string;
};

type ConfigTab = "agent" | "chat_engine" | "museum";

export default function MetadataConfigPanel({
  agentId,
  chatEngineId,
  museumId,
}: MetadataConfigPanelProps) {
  const [tab, setTab] = useState<ConfigTab>("agent");
  const [configDraft, setConfigDraft] = useState("{}");
  const [parseError, setParseError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const [editorFontSize, setEditorFontSize] = useState(12);
  const queryClient = useQueryClient();

  const agentConfig = useQuery({
    queryKey: ["artchat", "config-detail", "agent", agentId],
    queryFn: () => j<Record<string, unknown>>(fetch(`/api/configs/agents/${agentId}`)),
    enabled: !!agentId,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const chatEngineConfig = useQuery({
    queryKey: ["artchat", "config-detail", "chat_engine", chatEngineId],
    queryFn: () =>
      j<Record<string, unknown>>(fetch(`/api/configs/chat_engines/${chatEngineId}`)),
    enabled: !!chatEngineId,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const museumConfig = useQuery({
    queryKey: ["artchat", "config-detail", "museum", museumId],
    queryFn: () => j<Record<string, unknown>>(fetch(`/api/configs/museums/${museumId}`)),
    enabled: !!museumId,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const activeQuery =
    tab === "agent" ? agentConfig : tab === "chat_engine" ? chatEngineConfig : museumConfig;
  const activeConfig = activeQuery.data;
  const activeId = tab === "agent" ? agentId : tab === "chat_engine" ? chatEngineId : museumId;
  const activeKind = tab === "agent" ? "agents" : tab === "chat_engine" ? "chat_engines" : "museums";

  useEffect(() => {
    setStatusMessage(null);
    setStatusError(null);
    setCopyStatus(null);
  }, [tab, agentId, chatEngineId, museumId]);

  useEffect(() => {
    const nextConfig =
      activeConfig && typeof activeConfig === "object" && !Array.isArray(activeConfig)
        ? activeConfig
        : {};
    setConfigDraft(JSON.stringify(nextConfig, null, 2));
    setParseError(null);
  }, [activeConfig]);

  const invalidateConfigQueries = async () => {
    await queryClient.invalidateQueries({
      queryKey: ["artchat", "config-detail", tab, activeId],
    });
    await queryClient.invalidateQueries({ queryKey: ["artchat", "configs", "agents"] });
    await queryClient.invalidateQueries({ queryKey: ["artchat", "configs", "chat-engines"] });
    await queryClient.invalidateQueries({ queryKey: ["artchat", "configs", "museums"] });
  };

  const updateMutation = useMutation({
    mutationFn: async (config: Record<string, unknown>) =>
      j<Record<string, unknown>>(
        fetch(`/api/configs/${activeKind}/${activeId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ config }),
        })
      ),
    onSuccess: async () => {
      setStatusError(null);
      setStatusMessage(`Config updated for ${activeId}`);
      await invalidateConfigQueries();
    },
    onError: (err) => {
      setStatusMessage(null);
      setStatusError(err instanceof Error ? err.message : "Update failed.");
    },
  });

  const saveAsNewMutation = useMutation({
    mutationFn: async (config: Record<string, unknown>) =>
      j<{ created_id: string }>(
        fetch(`/api/configs/${activeKind}/${activeId}/save_as_new`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ config }),
        })
      ),
    onSuccess: async (payload) => {
      setStatusError(null);
      setStatusMessage(`Created ${payload.created_id}`);
      await invalidateConfigQueries();
    },
    onError: (err) => {
      setStatusMessage(null);
      setStatusError(err instanceof Error ? err.message : "Save as new failed.");
    },
  });

  const parseConfigDraft = (): Record<string, unknown> | null => {
    try {
      const parsed: unknown = JSON.parse(configDraft);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setParseError("Config must be a JSON object.");
        return null;
      }
      setParseError(null);
      return parsed as Record<string, unknown>;
    } catch {
      setParseError("Invalid JSON.");
      return null;
    }
  };

  const handleUpdate = () => {
    const parsed = parseConfigDraft();
    if (!parsed) return;
    setStatusMessage(null);
    setStatusError(null);
    updateMutation.mutate(parsed);
  };

  const handleSaveAsNew = () => {
    const parsed = parseConfigDraft();
    if (!parsed) return;
    setStatusMessage(null);
    setStatusError(null);
    saveAsNewMutation.mutate(parsed);
  };

  const isMutating = updateMutation.isPending || saveAsNewMutation.isPending;

  const handleCopyDraft = async () => {
    if (!configDraft) return;
    try {
      await navigator.clipboard.writeText(configDraft);
      setCopyStatus("Copied config JSON.");
    } catch {
      setCopyStatus("Copy failed.");
    }
  };

  const tabButtonStyle = (isActive: boolean) =>
    isActive
      ? {
          background: "rgba(255,255,255,0.12)",
          borderColor: "rgba(255,255,255,0.35)",
        }
      : undefined;

  return (
    <div style={{ display: "grid", gap: "8px" }}>
      <div style={{ display: "flex", gap: "8px" }}>
        <button className="btn" onClick={() => setTab("agent")} style={tabButtonStyle(tab === "agent")}>
          Agent
        </button>
        <button
          className="btn"
          onClick={() => setTab("chat_engine")}
          style={tabButtonStyle(tab === "chat_engine")}
        >
          Chat Engine
        </button>
        <button className="btn" onClick={() => setTab("museum")} style={tabButtonStyle(tab === "museum")}>
          Museum
        </button>
      </div>
      <div style={{ fontSize: "12px", color: "var(--muted)" }}>
        Selected: agent={agentId} | chat={chatEngineId} | museum={museumId}
      </div>
      {activeQuery.isFetching && !activeConfig && (
        <div style={{ fontSize: "12px", color: "var(--muted)" }}>Loading config...</div>
      )}
      {activeQuery.isError && (
        <div style={{ fontSize: "12px", color: "var(--muted)" }}>Failed to load config.</div>
      )}
      {!activeQuery.isFetching && !activeQuery.isError && activeConfig && (
        <div style={{ display: "grid", gap: "8px" }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "8px",
            }}
          >
            <div style={{ fontSize: "12px", color: "var(--muted)" }}>Config JSON editor (full config)</div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <label style={{ fontSize: "12px", color: "var(--muted)" }}>Font size</label>
              <input
                type="range"
                min={10}
                max={20}
                step={1}
                value={editorFontSize}
                onChange={(event) => setEditorFontSize(Number(event.target.value))}
              />
              <span style={{ fontSize: "12px", color: "var(--muted)", minWidth: "30px" }}>
                {editorFontSize}px
              </span>
              <button className="btn" onClick={handleCopyDraft}>
                Copy
              </button>
            </div>
          </div>
          <textarea
            className="input"
            rows={18}
            value={configDraft}
            onChange={(event) => setConfigDraft(event.target.value)}
            spellCheck={false}
            style={{
              width: "100%",
              fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
              fontSize: `${editorFontSize}px`,
              resize: "vertical",
            }}
          />
          {copyStatus && <div style={{ fontSize: "12px", color: "var(--muted)" }}>{copyStatus}</div>}
          {parseError && <div style={{ fontSize: "12px", color: "var(--muted)" }}>{parseError}</div>}
          {statusMessage && <div style={{ fontSize: "12px", color: "var(--muted)" }}>{statusMessage}</div>}
          {statusError && <div style={{ fontSize: "12px", color: "var(--muted)" }}>{statusError}</div>}
          <div style={{ display: "flex", gap: "8px" }}>
            <button className="btn" onClick={handleUpdate} disabled={isMutating}>
              Update
            </button>
            <button className="btn" onClick={handleSaveAsNew} disabled={isMutating}>
              Save as new
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
