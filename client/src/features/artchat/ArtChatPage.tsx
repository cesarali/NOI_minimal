import { useEffect, useMemo, useRef, useState } from "react";
import ResizableVerticalPanels from "../../components/ResizablePanels";
import { useSharedChat } from "../../components/chat/useSharedChat";
import { useUI } from "../../state/uiStore";
import { useArtChat } from "../../state/artChatStore";
import ArtChatBottomPanel from "./ArtChatBottomPanel";

function ArtChatControlsPlaceholder({
  onRefresh,
}: {
  onRefresh: () => void;
}) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
      <span style={{ color: "var(--muted)", fontSize: "12px" }}>
        Controls are in the sidebar
      </span>
      <button className="btn" onClick={onRefresh}>
        Refresh chat
      </button>
    </div>
  );
}

export default function ArtChatPage() {
  const { setCopilotCollapsed } = useUI();
  const stream = useArtChat((s) => s.stream);
  const agentId = useArtChat((s) => s.agentId);
  const chatEngineId = useArtChat((s) => s.chatEngineId);
  const museumId = useArtChat((s) => s.museumId);
  const setStream = useArtChat((s) => s.setStream);
  const { messages, send, isStreaming, restart } = useSharedChat({
    stream,
    configs: { agentId, chatEngineId, museumId },
  });
  const isDev = import.meta.env?.DEV ?? false;
  const [metadataCollapsed, setMetadataCollapsed] = useState(false);
  const [draft, setDraft] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setCopilotCollapsed(true);
  }, [setCopilotCollapsed]);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.style.minHeight = "0";
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, isStreaming]);

  const handleSend = () => {
    if (send(draft)) {
      setDraft("");
    }
  };

  const handleTestMcp = () => {
    setStream("mcp");
    send("Find 5 artworks by Claude Monet and include image URLs.", {
      streamOverride: "mcp",
    });
  };

  const handleRefreshChat = () => {
    setDraft("");
    restart();
  };

  const messageRows = useMemo(() => {
    return messages.map((m, index) => {
      const isUser = m.role === "user";
      const isEmptyAssistant = !isUser && m.content.trim() === "";
      const displayText = isEmptyAssistant && isStreaming ? "…" : m.content;

      return (
        <div
          key={`${m.role}-${index}`}
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: isUser ? "flex-end" : "flex-start",
            gap: "6px",
          }}
        >
          <div
            style={{
              fontSize: "12px",
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
            }}
          >
            {isUser ? "You" : "Assistant"}
          </div>
          <div
            style={{
              padding: "10px 12px",
              borderRadius: "14px",
              border: "1px solid var(--border)",
              background: isUser ? "var(--surface)" : "var(--surface-muted)",
              maxWidth: "72%",
              whiteSpace: "pre-wrap",
              lineHeight: 1.5,
            }}
          >
            {displayText}
          </div>
        </div>
      );
    });
  }, [messages, isStreaming]);

  return (
    <ResizableVerticalPanels
      initialTopRatio={0.7}
      minTopRatio={0.25}
      minBottomRatio={0.2}
      gap={12}
      handleLabel="Resize chat and metadata panels"
      bottomCollapsed={metadataCollapsed}
      top={
        <div
          className="panel"
          style={{
            overflow: "hidden",
            display: "grid",
            gridTemplateRows: "48px 1fr auto",
            minHeight: 0,
            height: "100%",
          }}
        >
          <div
            style={{
              padding: "6px 12px",
              borderBottom: "1px solid var(--border)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <strong>ArtChat</strong>
            <ArtChatControlsPlaceholder
              onRefresh={handleRefreshChat}
            />
          </div>
          <div
            ref={scrollRef}
            style={{
              overflowY: "auto",
              padding: "18px 16px",
              minHeight: 0,
            }}
          >
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "16px",
                maxWidth: "860px",
                margin: "0 auto",
              }}
            >
              {messageRows.length > 0 ? (
                messageRows
              ) : (
                <div
                  style={{
                    color: "var(--muted)",
                    textAlign: "center",
                    padding: "24px 12px",
                  }}
                >
                  Start a conversation with ArtChat.
                </div>
              )}
              <div ref={endRef} />
            </div>
          </div>
          <div
            style={{
              borderTop: "1px solid var(--border)",
              padding: "12px",
              display: "grid",
              gridTemplateColumns: "1fr auto",
              gap: "12px",
              alignItems: "end",
            }}
          >
            <textarea
              className="input"
              rows={2}
              placeholder="Message ArtChat..."
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  handleSend();
                }
              }}
              style={{ resize: "none" }}
            />
            <div style={{ display: "flex", gap: "8px" }}>
              {isDev && (
                <button className="btn" onClick={handleTestMcp}>
                  Test MCP chat
                </button>
              )}
              <button className="btn" onClick={handleSend}>
                Send
              </button>
            </div>
          </div>
        </div>
      }
      bottom={
        <ArtChatBottomPanel
          collapsed={metadataCollapsed}
          onToggle={() => setMetadataCollapsed((prev) => !prev)}
          agentId={agentId}
          chatEngineId={chatEngineId}
          museumId={museumId}
        />
      }
    />
  );
}
