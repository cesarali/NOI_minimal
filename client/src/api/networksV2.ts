import { j } from "./base";

export type NetworkPreset = {
  name: string;
  rel_keep: string[];
  description?: string;
};

export type FacetItem = { value: string; count: number };
export type FacetResponse = {
  items: FacetItem[];
  field?: string;
  query?: string | null;
  limit?: number;
};

export type GraphNode = {
  id: string;
  label: string;
  type: string;
  image_url?: string;
  degree?: number;
};

export type GraphEdge = {
  source: string;
  target: string;
  relation: string;
  weight?: number;
};

export type GraphResponse = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  meta?: any;
};

export type ArtistImageItem = {
  artwork_key: string;
  image_url: string;
  title?: string;
  year?: number;
  author?: string;
};

export type ArtistImagesResponse = {
  items: ArtistImageItem[];
};

export type ArtistDetail = {
  id: string;
  label: string;
  has_images?: boolean;
  image_url?: string;
};

export type ArtistDetailResponse = {
  artist: ArtistDetail;
  facts: Record<string, unknown>;
};

export type ArtistSearchResponse = {
  artists: { id: string; label: string; has_images?: boolean }[];
};

type RawFacetResponse = {
  items: FacetItem[];
  field?: string;
  query?: string | null;
  limit?: number;
};

type RawGraphNode = {
  id: string;
  label?: string;
  type?: string;
  has_images?: boolean;
  image_url?: string;
  meta?: Record<string, unknown>;
};

type RawGraphEdge = {
  src_id: string;
  dst_id: string;
  relation?: string;
  weight?: number;
};

type RawGraphResponse = {
  nodes: RawGraphNode[];
  edges: RawGraphEdge[];
  seed_ids?: string[];
  preset?: string | null;
};

type RawArtistDetailResponse = {
  artist: {
    artist_id: string;
    label?: string;
    has_images?: boolean;
    image_url?: string;
  };
  facts?: Record<string, unknown>;
};

type RawArtistImagesResponse = {
  items: {
    artwork_key: string;
    image_url: string;
    filename?: string;
    meta?: Record<string, unknown>;
  }[];
};

const API_BASE = import.meta.env?.VITE_API_BASE_URL ?? "";

const PRESET_DETAILS: Record<string, { rel_keep: string[]; description?: string }> = {
  artist_social: {
    rel_keep: ["student_of", "students", "influenced_by", "influenced"],
    description: "Artist social (students/influence)",
  },
};

function joinUrl(base: string, path: string) {
  if (!base) return path;
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  const baseTrimmed = base.replace(/\/+$/, "");
  if (!path.startsWith("/")) return `${baseTrimmed}/${path}`;
  return `${baseTrimmed}${path}`;
}

function withApiBase(path: string) {
  if (!API_BASE) return path;
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return joinUrl(API_BASE, path);
}

function normalizeImageUrl(url?: string) {
  if (!url) return url;
  if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("data:")) {
    return url;
  }
  if (url.startsWith("/")) return withApiBase(url);
  return withApiBase(`/${url}`);
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  return j<T>(fetch(withApiBase(path), init));
}

export async function fetchNetworkPresets(): Promise<NetworkPreset[]> {
  const data = await fetchJson<RawFacetResponse>("/api/v2/networks/presets");
  return (data.items ?? []).map((item) => ({
    name: item.value,
    rel_keep: PRESET_DETAILS[item.value]?.rel_keep ?? [],
    description: PRESET_DETAILS[item.value]?.description,
  }));
}

export async function fetchRelationFacets(limit = 50): Promise<FacetResponse> {
  const data = await fetchJson<RawFacetResponse>(
    `/api/v2/networks/facets/relations?limit=${limit}`,
  );
  return { items: data.items ?? [], field: data.field, query: data.query, limit: data.limit };
}

export type GraphQueryParams = {
  seed_n?: number;
  k_hops?: number;
  rel_keep?: string[];
  preset?: string | null;
  require_images?: boolean;
  class_name?: string | null;
  max_edges?: number;
};

export async function fetchNetworkGraph(params: GraphQueryParams): Promise<GraphResponse> {
  const query = new URLSearchParams();
  if (params.seed_n) query.set("seed_n", String(params.seed_n));
  if (params.k_hops !== undefined) query.set("k_hops", String(params.k_hops));
  if (params.preset) query.set("preset", params.preset);
  if (params.require_images !== undefined) {
    query.set("require_images", params.require_images ? "true" : "false");
  }
  if (params.class_name) query.set("class_name", params.class_name);
  if (params.max_edges) query.set("max_edges", String(params.max_edges));
  if (params.rel_keep?.length) {
    params.rel_keep.forEach((rel) => query.append("rel", rel));
  }
  const qs = query.toString();
  const data = await fetchJson<RawGraphResponse>(`/api/v2/networks/graph${qs ? `?${qs}` : ""}`);

  const edges: GraphEdge[] = (data.edges ?? []).map((edge) => ({
    source: edge.src_id,
    target: edge.dst_id,
    relation: edge.relation ?? "related",
    weight: edge.weight,
  }));

  const degrees = new Map<string, number>();
  for (const edge of edges) {
    degrees.set(edge.source, (degrees.get(edge.source) ?? 0) + 1);
    degrees.set(edge.target, (degrees.get(edge.target) ?? 0) + 1);
  }

  const nodes: GraphNode[] = (data.nodes ?? []).map((node) => ({
    id: node.id,
    label: node.label ?? node.id,
    type: node.type ?? "artist",
    image_url: normalizeImageUrl(node.image_url),
    degree: degrees.get(node.id) ?? 0,
  }));

  return {
    nodes,
    edges,
    meta: {
      preset: data.preset ?? null,
      seed_ids: data.seed_ids ?? [],
    },
  };
}

export async function fetchArtistDetail(artistId: string): Promise<ArtistDetailResponse> {
  const data = await fetchJson<RawArtistDetailResponse>(
    `/api/v2/networks/artists/${artistId}`,
  );
  return {
    artist: {
      id: data.artist.artist_id,
      label: data.artist.label ?? data.artist.artist_id,
      has_images: data.artist.has_images,
      image_url: normalizeImageUrl(data.artist.image_url),
    },
    facts: data.facts ?? {},
  };
}

export async function fetchArtistImages(
  artistId: string,
  limit = 24,
): Promise<ArtistImagesResponse> {
  const res = await fetch(withApiBase(`/api/v2/networks/artists/${artistId}/images?limit=${limit}`));
  if (res.status === 404) {
    return { items: [] };
  }
  if (!res.ok) {
    let msg = "";
    try {
      msg = await res.text();
    } catch {}
    throw new Error(msg || res.statusText);
  }
  const data = (await res.json()) as RawArtistImagesResponse;
  const items = (data.items ?? []).map((item) => {
    const meta = item.meta ?? {};
    const title =
      (meta.title as string | undefined) ||
      (meta.label as string | undefined) ||
      item.filename;
    const yearRaw = meta.year as string | number | undefined;
    const year = typeof yearRaw === "string" ? Number(yearRaw) : yearRaw;
    return {
      artwork_key: item.artwork_key,
      image_url: normalizeImageUrl(item.image_url) ?? item.image_url,
      title,
      year: typeof year === "number" && !Number.isNaN(year) ? year : undefined,
      author: meta.artist as string | undefined,
    };
  });
  return { items };
}

export async function searchArtists(query: string, limit = 10): Promise<ArtistSearchResponse> {
  return fetchJson<ArtistSearchResponse>(
    `/api/v2/networks/search?q=${encodeURIComponent(query)}&limit=${limit}`,
  );
}
