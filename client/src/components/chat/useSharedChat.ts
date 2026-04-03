import { useCallback, useEffect, useRef, useState } from "react";
import { useCopilot } from "../../state/copilotStore";

const DEFAULT_SYSTEM_PROMPT =
  "You are the NOI copilot. You answer conversationally and remember previous context in this chat.";

let greeterStarted = false;

type StreamOverride = {
  streamOverride?: "free" | "mcp" | "mcp_v2";
};

type ConfigSelection = {
  agentId?: string;
  chatEngineId?: string;
  museumId?: string;
};

type SseHandlers = {
  onData: (data: string) => void;
  onDone: () => void;
  onError: (error: unknown) => void;
};

const streamPathFor = (stream: "free" | "mcp" | "mcp_v2") => {
  if (stream === "mcp") return "/api/chat/stream_mcp";
  if (stream === "mcp_v2") return "/api/chat/stream_mcp_v2";
  return "/api/chat/stream";
};

const parseSseEvent = (rawEvent: string) => {
  const dataLines = rawEvent
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""));
  if (dataLines.length === 0) return null;
  return dataLines.join("\n");
};

const consumeSseStream = async (
  url: string,
  signal: AbortSignal,
  handlers: SseHandlers
) => {
  try {
    const resp = await fetch(url, {
      headers: { Accept: "text/event-stream" },
      signal,
    });
    if (!resp.ok || !resp.body) {
      throw new Error(`SSE request failed: ${resp.status}`);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx = buffer.indexOf("\n\n");
      while (idx !== -1) {
        const rawEvent = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const data = parseSseEvent(rawEvent);
        if (data !== null) {
          if (data === "[DONE]") {
            handlers.onDone();
            return;
          }
          handlers.onData(data);
        }
        idx = buffer.indexOf("\n\n");
      }
    }
  } catch (error) {
    if (signal.aborted) return;
    handlers.onError(error);
  }
};

export type SharedChatOptions = {
  systemPrompt?: string;
  greeterRole?: string;
  stream?: "free" | "mcp" | "mcp_v2";
  configs?: ConfigSelection;
};

export type SharedChatMessage = { role: "user" | "assistant"; content: string };

export function useSharedChat(options: SharedChatOptions = {}) {
  const {
    systemPrompt = DEFAULT_SYSTEM_PROMPT,
    greeterRole = "greeter",
    stream = "free",
    configs,
  } = options;
  const messages = useCopilot((s) => s.messages);
  const append = useCopilot((s) => s.append);
  const clear = useCopilot((s) => s.clear);
  const [isStreaming, setIsStreaming] = useState(false);
  const streamRef = useRef<AbortController | null>(null);
  const streamIdRef = useRef(0);
  const streamPath = streamPathFor(stream);

  const applyConfigParams = useCallback(
    (search: URLSearchParams) => {
      if (configs?.agentId) search.set("agent_id", configs.agentId);
      if (configs?.chatEngineId) search.set("chat_engine_id", configs.chatEngineId);
      if (configs?.museumId) search.set("museum_id", configs.museumId);
    },
    [configs?.agentId, configs?.chatEngineId, configs?.museumId]
  );

  const startGreeter = useCallback(() => {
    const controller = new AbortController();
    const streamId = streamIdRef.current + 1;
    streamIdRef.current = streamId;

    streamRef.current?.abort();
    streamRef.current = controller;
    setIsStreaming(true);

    const search = new URLSearchParams();
    search.set("role", greeterRole);
    applyConfigParams(search);
    const url = `${streamPath}?${search.toString()}`;

    void consumeSseStream(url, controller.signal, {
      onData: (data) => {
        if (streamId !== streamIdRef.current) return;
        append({ role: "assistant", content: data });
      },
      onDone: () => {
        if (streamId !== streamIdRef.current) return;
        setIsStreaming(false);
      },
      onError: () => {
        if (streamId !== streamIdRef.current) return;
        setIsStreaming(false);
      },
    });
  }, [append, applyConfigParams, greeterRole, streamPath]);

  const send = useCallback(
    (rawText: string, options: StreamOverride = {}) => {
      const text = rawText.trim();
      if (!text) return false;

      // Snapshot history before we append the new user message.
      const history = useCopilot.getState().messages;
      const cleanHistory = history.filter(
        (m) => m.role !== "assistant" || (m.content && m.content.trim() !== "")
      );

      append({ role: "user", content: text });

      const payload = {
        messages: [
          { role: "system", content: systemPrompt },
          ...cleanHistory,
          { role: "user", content: text },
        ],
      };

      const targetPath = options.streamOverride
        ? streamPathFor(options.streamOverride)
        : streamPath;
      const controller = new AbortController();
      const streamId = streamIdRef.current + 1;
      streamIdRef.current = streamId;

      streamRef.current?.abort();
      streamRef.current = controller;
      setIsStreaming(true);

      let current: SharedChatMessage = { role: "assistant", content: "" };
      append(current);

      const search = new URLSearchParams();
      search.set("body", JSON.stringify(payload));
      applyConfigParams(search);
      const url = `${targetPath}?${search.toString()}`;
      void consumeSseStream(url, controller.signal, {
        onData: (data) => {
          if (streamId !== streamIdRef.current) return;
          current = { ...current, content: current.content + data };
          useCopilot.setState((s) => {
            const next = [...s.messages];
            next[next.length - 1] = current;
            return { messages: next };
          });
        },
        onDone: () => {
          if (streamId !== streamIdRef.current) return;
          setIsStreaming(false);
          controller.abort();
        },
        onError: () => {
          if (streamId !== streamIdRef.current) return;
          setIsStreaming(false);
        },
      });

      return true;
    },
    [append, applyConfigParams, streamPath, systemPrompt]
  );

  const restart = useCallback(() => {
    streamRef.current?.abort();
    streamIdRef.current += 1;
    setIsStreaming(false);
    clear();
    startGreeter();
  }, [clear, startGreeter]);

  useEffect(() => {
    if (greeterStarted) return;
    greeterStarted = true;

    const existing = useCopilot.getState().messages;
    if (existing.length > 0) return;

    startGreeter();
  }, [startGreeter]);

  useEffect(() => {
    streamRef.current?.abort();
    setIsStreaming(false);
  }, [streamPath]);

  useEffect(() => {
    return () => {
      streamRef.current?.abort();
    };
  }, []);

  return { messages, send, isStreaming, restart };
}
