import { create } from "zustand";

export type ArtChatStream = "free" | "mcp" | "mcp_v2";

type ArtChatState = {
  stream: ArtChatStream;
  agentId: string;
  chatEngineId: string;
  museumId: string;
  setStream: (stream: ArtChatStream) => void;
  setAgentId: (id: string) => void;
  setChatEngineId: (id: string) => void;
  setMuseumId: (id: string) => void;
};

export const useArtChat = create<ArtChatState>((set) => ({
  stream: "free",
  agentId: "openai_default",
  chatEngineId: "chat_default",
  museumId: "noi_default",
  setStream: (stream) => set({ stream }),
  setAgentId: (id) => set({ agentId: id }),
  setChatEngineId: (id) => set({ chatEngineId: id }),
  setMuseumId: (id) => set({ museumId: id }),
}));
