import { useEffect, useRef } from "react";
import { useSharedChat } from "../chat/useSharedChat";

type Props = { collapsed?: boolean };

export default function Copilot({ collapsed }: Props) {
  const { messages, send } = useSharedChat();

  const inputRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const handleSend = () => {
    const text = inputRef.current?.value ?? "";
    if (send(text)) {
      inputRef.current!.value = "";
    }
  };

  // Auto-scroll on new messages
  useEffect(() => {
    if (collapsed) return;
    if (scrollRef.current) scrollRef.current.style.minHeight = "0";
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, collapsed]);

  return (
    <div style={{ height: "100%", display: "grid", gridTemplateRows: "1fr auto" }}>
      {/* Messages */}
      <div
        ref={scrollRef}
        style={{ overflowY: "auto", padding: "10px", minHeight: 0 }}
      >
        {messages.map((m, i: number) => (
          <div
            key={i}
            style={{
              margin: "6px 0",
              whiteSpace: "pre-wrap", // keeps accents & line breaks
            }}
          >
            <span
              style={{
                color: m.role === "user" ? "var(--accent)" : "var(--text)",
                fontWeight: 600,
              }}
            >
              {m.role === "user" ? "You" : "Agent"}:
            </span>{" "}
            {m.content}
          </div>
        ))}
        <div ref={endRef} />
      </div>

      {/* Input */}
      <div
        style={{
          display: "flex",
          gap: "8px",
          padding: "8px",
          borderTop: "1px solid var(--border)",
        }}
      >
        <input
          ref={inputRef}
          className="input"
          placeholder="Ask the agent…"
          style={{ flex: 1 }}
          onKeyDown={(e) => e.key === "Enter" && handleSend()}
        />
        <button className="btn" onClick={handleSend}>
          Send
        </button>
      </div>
    </div>
  );
}
