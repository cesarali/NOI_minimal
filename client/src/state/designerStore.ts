import { create } from "zustand";

export interface LatentArtMetadata {
  author: string;
  country: string;
  institution: string;
  dateStart: string;
  dateEnd: string;
}

export interface DesignerStoreState {
  metadata: LatentArtMetadata;
  selectedArtworkKey: string | null;
  selectedLayout: string;
  selectedSpace: LatentSpaceSelection | null;
  selectedClassName: string | null;
  facetsFailed: boolean;
  setMetadata: (metadata: LatentArtMetadata) => void;
  setSelectedArtwork: (artworkKey: string | null, metadata?: LatentArtMetadata) => void;
  setSelectedLayout: (layout: string) => void;
  setSelectedSpace: (space: LatentSpaceSelection | null) => void;
  setSelectedClassName: (className: string | null) => void;
  setFacetsFailed: (failed: boolean) => void;
}

export interface LatentSpaceSelection {
  embedding_model: string;
  embedding_rev: string;
  layout_version: string | null;
}

const EMPTY_METADATA: LatentArtMetadata = {
  author: "",
  country: "",
  institution: "",
  dateStart: "",
  dateEnd: "",
};

export const useDesigner = create<DesignerStoreState>((set) => ({
  metadata: EMPTY_METADATA,
  selectedArtworkKey: null,
  selectedLayout: "tsne_2d",
  selectedSpace: null,
  selectedClassName: null,
  facetsFailed: false,
  setMetadata: (metadata) => set({ metadata }),
  setSelectedArtwork: (selectedArtworkKey, metadata) =>
    set((state) => ({
      selectedArtworkKey,
      metadata: metadata ?? state.metadata,
    })),
  setSelectedLayout: (layout) => set({ selectedLayout: layout }),
  setSelectedSpace: (space) => set({ selectedSpace: space }),
  setSelectedClassName: (className) => set({ selectedClassName: className }),
  setFacetsFailed: (failed) => set({ facetsFailed: failed }),
}));
