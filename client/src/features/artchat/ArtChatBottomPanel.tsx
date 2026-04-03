import { useState } from "react";
import BenchmarksPanel from "./BenchmarksPanel";
import MetadataConfigPanel from "./MetadataConfigPanel";

type BottomPanelTab = "metadata" | "benchmarks";

type ArtChatBottomPanelProps = {
  collapsed: boolean;
  onToggle: () => void;
  agentId: string;
  chatEngineId: string;
  museumId: string;
};

export default function ArtChatBottomPanel({
  collapsed,
  onToggle,
  agentId,
  chatEngineId,
  museumId,
}: ArtChatBottomPanelProps) {
  const [tab, setTab] = useState<BottomPanelTab>("metadata");

  const tabButtonStyle = (isActive: boolean) =>
    isActive
      ? {
          background: "rgba(255,255,255,0.12)",
          borderColor: "rgba(255,255,255,0.35)",
        }
      : undefined;

  return (
    <div className="panel" style={{ overflow: "auto", padding: "10px", height: "100%" }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          borderBottom: collapsed ? "none" : "1px solid var(--border)",
          paddingBottom: collapsed ? 0 : "8px",
          marginBottom: collapsed ? 0 : "8px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <h3 style={{ margin: 0 }}>Metadata</h3>
          {!collapsed && (
            <div style={{ display: "flex", gap: "8px" }}>
              <button className="btn" onClick={() => setTab("metadata")} style={tabButtonStyle(tab === "metadata")}>
                Metadata
              </button>
              <button className="btn" onClick={() => setTab("benchmarks")} style={tabButtonStyle(tab === "benchmarks")}>
                Benchmarks
              </button>
            </div>
          )}
        </div>
        <button className="btn" onClick={onToggle}>
          {collapsed ? "Expand" : "Collapse"}
        </button>
      </div>

      {!collapsed && (
        <>
          {tab === "metadata" ? (
            <MetadataConfigPanel
              agentId={agentId}
              chatEngineId={chatEngineId}
              museumId={museumId}
            />
          ) : (
            <BenchmarksPanel />
          )}
        </>
      )}
    </div>
  );
}
