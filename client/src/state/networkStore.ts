import { create } from "zustand";

export interface NetworkStoreState {
  template: string | null;
  porogen: string | null;
  monomer: string | null;
  workers: string[];
  lastRun: any;
  preset: string | null;
  relKeep: string[];
  seedN: number;
  requireImages: boolean;
  setTemplate: (value: string | null) => void;
  setPorogen: (value: string | null) => void;
  setMonomer: (value: string | null) => void;
  setWorkers: (value: string[]) => void;
  setLastRun: (value: any) => void;
  setPreset: (value: string | null) => void;
  setRelKeep: (value: string[]) => void;
  setSeedN: (value: number) => void;
  setRequireImages: (value: boolean) => void;
}

export const useNetworks = create<NetworkStoreState>((set) => ({
  template: null,
  porogen: null,
  monomer: null,
  workers: ["graph.seed@v1", "graph.link_predict@v1"],
  lastRun: null,
  preset: null,
  relKeep: [],
  seedN: 100,
  requireImages: true,
  setTemplate: (value) => set({ template: value }),
  setPorogen: (value) => set({ porogen: value }),
  setMonomer: (value) => set({ monomer: value }),
  setWorkers: (value) => set({ workers: value }),
  setLastRun: (value) => set({ lastRun: value }),
  setPreset: (value) => set({ preset: value }),
  setRelKeep: (value) => set({ relKeep: value }),
  setSeedN: (value) => set({ seedN: value }),
  setRequireImages: (value) => set({ requireImages: value }),
}));
