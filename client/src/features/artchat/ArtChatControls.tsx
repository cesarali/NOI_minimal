import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { j } from "../../api/base";
import useDebouncedValue from "../latentartspaces/useDebouncedValue";
import { useArtChat } from "../../state/artChatStore";

type PaginationInfo = {
  Total: number;
  "Total Pages": number;
  "Current Page": number;
};

type ResultsResponse<T> = {
  Results: T[];
  "Pagination Info": PaginationInfo;
};

type ArtistHit = {
  Title: string;
  "Artist ID": string;
  Score: number;
};

type ArtworkHit = {
  Title: string;
  "Artwork QID": string;
  Description?: string;
  Score: number;
  artwork_key?: string;
  "Material Labels"?: string[];
};

type ArtworkDetail = {
  "Artwork QID": string;
  Title: string;
  Description: string;
  Inception: string[];
  "Creator Labels": string[];
  "Material Labels": string[];
  "Collection Labels": string[];
  "Location Labels": string[];
  "Country Labels": string[];
  artwork_key: string;
};

type ConfigListItem = {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  version: string;
};

type ConfigListResponse = {
  items: ConfigListItem[];
};

const DEFAULT_LIMIT = 8;

const buildUrl = (path: string, params: Record<string, string | number | undefined>) => {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === "") return;
    search.set(key, String(value));
  });
  const qs = search.toString();
  return `/api/art/wikidata/${path}${qs ? `?${qs}` : ""}`;
};

export default function ArtChatControls() {
  const stream = useArtChat((s) => s.stream);
  const setStream = useArtChat((s) => s.setStream);
  const agentId = useArtChat((s) => s.agentId);
  const chatEngineId = useArtChat((s) => s.chatEngineId);
  const museumId = useArtChat((s) => s.museumId);
  const setAgentId = useArtChat((s) => s.setAgentId);
  const setChatEngineId = useArtChat((s) => s.setChatEngineId);
  const setMuseumId = useArtChat((s) => s.setMuseumId);
  const [artistQuery, setArtistQuery] = useState("");
  const [selectedArtist, setSelectedArtist] = useState<ArtistHit | null>(null);
  const [artworkQuery, setArtworkQuery] = useState("");
  const [selectedArtwork, setSelectedArtwork] = useState<ArtworkHit | null>(null);
  const [mediumQuery, setMediumQuery] = useState("");
  const [useArtistFilter, setUseArtistFilter] = useState(false);
  const [chatConfigsCollapsed, setChatConfigsCollapsed] = useState(false);
  const [artConfigsCollapsed, setArtConfigsCollapsed] = useState(false);

  const debouncedArtistQuery = useDebouncedValue(artistQuery, 250);
  const debouncedArtworkQuery = useDebouncedValue(artworkQuery, 250);
  const debouncedMediumQuery = useDebouncedValue(mediumQuery, 250);

  const agentsQuery = useQuery({
    queryKey: ["artchat", "configs", "agents"],
    queryFn: () => j<ConfigListResponse>(fetch("/api/configs/agents")),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const chatEnginesQuery = useQuery({
    queryKey: ["artchat", "configs", "chat-engines"],
    queryFn: () => j<ConfigListResponse>(fetch("/api/configs/chat_engines")),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const museumsQuery = useQuery({
    queryKey: ["artchat", "configs", "museums"],
    queryFn: () => j<ConfigListResponse>(fetch("/api/configs/museums")),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const artistSearch = useQuery({
    queryKey: ["artchat", "wikidata", "artist-search", debouncedArtistQuery],
    queryFn: () =>
      j<ResultsResponse<ArtistHit>>(
        fetch(
          buildUrl("search-for-artist", {
            name: debouncedArtistQuery.trim(),
            limit: DEFAULT_LIMIT,
            page: 1,
          })
        )
      ),
    enabled: debouncedArtistQuery.trim().length > 0,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const artworkSearch = useQuery({
    queryKey: ["artchat", "wikidata", "artwork-search", debouncedArtworkQuery],
    queryFn: () =>
      j<ResultsResponse<ArtworkHit>>(
        fetch(
          buildUrl("full-text-search", {
            query: debouncedArtworkQuery.trim(),
            limit: DEFAULT_LIMIT,
            page: 1,
          })
        )
      ),
    enabled: debouncedArtworkQuery.trim().length > 0,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const artistArtworks = useQuery({
    queryKey: [
      "artchat",
      "wikidata",
      "artist-artworks",
      selectedArtist?.["Artist ID"] ?? "",
      useArtistFilter,
    ],
    queryFn: () =>
      j<ResultsResponse<ArtworkHit>>(
        fetch(
          buildUrl("get-artwork-by-artist", {
            artist_qid: selectedArtist?.["Artist ID"],
            limit: DEFAULT_LIMIT,
            page: 1,
          })
        )
      ),
    enabled: Boolean(useArtistFilter && selectedArtist),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const mediumSearch = useQuery({
    queryKey: ["artchat", "wikidata", "medium-search", debouncedMediumQuery],
    queryFn: () =>
      j<ResultsResponse<ArtworkHit>>(
        fetch(
          buildUrl("search-by-medium", {
            medium: debouncedMediumQuery.trim(),
            limit: DEFAULT_LIMIT,
            page: 1,
          })
        )
      ),
    enabled: debouncedMediumQuery.trim().length > 0,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const artworkDetail = useQuery({
    queryKey: [
      "artchat",
      "wikidata",
      "artwork-detail",
      selectedArtwork?.["Artwork QID"] ?? "",
    ],
    queryFn: () =>
      j<ArtworkDetail>(
        fetch(
          buildUrl("get-artwork-by-id", {
            id: selectedArtwork?.["Artwork QID"],
          })
        )
      ),
    enabled: Boolean(selectedArtwork?.["Artwork QID"]),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const artistResults = artistSearch.data?.Results ?? [];
  const artworkResults = artworkSearch.data?.Results ?? [];
  const artistArtworkResults = artistArtworks.data?.Results ?? [];
  const mediumResults = mediumSearch.data?.Results ?? [];
  const agents = agentsQuery.data?.items ?? [];
  const chatEngines = chatEnginesQuery.data?.items ?? [];
  const museums = museumsQuery.data?.items ?? [];

  const detail = selectedArtwork ? artworkDetail.data : undefined;

  const renderStatus = (message: string) => (
    <div style={{ fontSize: "12px", color: "var(--muted)" }}>{message}</div>
  );

  const titleFromArtwork = (hit: ArtworkHit) => hit.Title || hit["Artwork QID"];

  const selectedArtistLabel = selectedArtist?.Title ?? "";
  const selectedArtworkLabel = selectedArtwork?.Title ?? "";

  const detailLines = useMemo(() => {
    if (!detail) return [];
    return [
      detail["Artwork QID"],
      detail.Title,
      detail.Description,
      detail["Creator Labels"]?.join(", ") || "",
      detail["Material Labels"]?.join(", ") || "",
    ].filter((value) => value && value.trim().length > 0);
  }, [detail]);

  return (
    <div style={{ display: "grid", gap: "18px" }}>
      <section className="panel" style={{ display: "grid", gap: "10px", padding: "10px" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ fontWeight: 600 }}>Chat Configs</div>
          <button className="btn" onClick={() => setChatConfigsCollapsed((prev) => !prev)}>
            {chatConfigsCollapsed ? "Expand" : "Collapse"}
          </button>
        </div>
        {!chatConfigsCollapsed && (
          <>
            <section style={{ display: "grid", gap: "8px" }}>
              <div style={{ fontWeight: 600 }}>Chat stream</div>
              <select
                className="input"
                value={stream}
                onChange={(event) =>
                  setStream(event.target.value as "free" | "mcp" | "mcp_v2")
                }
              >
                <option value="free">Free</option>
                <option value="mcp">MCP (tools)</option>
                <option value="mcp_v2">MCP v2 (tools)</option>
              </select>
              <div style={{ fontSize: "12px", color: "var(--muted)" }}>
                Switch between the standard stream and tool-enabled MCP streams.
              </div>
            </section>

            <section style={{ display: "grid", gap: "8px" }}>
              <div style={{ fontWeight: 600 }}>Configs</div>
              <label style={{ fontSize: "12px", color: "var(--muted)" }}>Agent</label>
              <select
                className="input"
                value={agentId}
                onChange={(event) => setAgentId(event.target.value)}
              >
                {agents.map((cfg) => (
                  <option key={cfg.id} value={cfg.id}>
                    {cfg.name}
                  </option>
                ))}
              </select>

              <label style={{ fontSize: "12px", color: "var(--muted)" }}>Chat Engine</label>
              <select
                className="input"
                value={chatEngineId}
                onChange={(event) => setChatEngineId(event.target.value)}
              >
                {chatEngines.map((cfg) => (
                  <option key={cfg.id} value={cfg.id}>
                    {cfg.name}
                  </option>
                ))}
              </select>

              <label style={{ fontSize: "12px", color: "var(--muted)" }}>Museum</label>
              <select
                className="input"
                value={museumId}
                onChange={(event) => setMuseumId(event.target.value)}
              >
                {museums.map((cfg) => (
                  <option key={cfg.id} value={cfg.id}>
                    {cfg.name}
                  </option>
                ))}
              </select>

              {(agentsQuery.isError || chatEnginesQuery.isError || museumsQuery.isError) &&
                renderStatus("Config list failed to load.")}
            </section>
          </>
        )}
      </section>

      <section className="panel" style={{ display: "grid", gap: "10px", padding: "10px" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ fontWeight: 600 }}>Art Configs</div>
          <button className="btn" onClick={() => setArtConfigsCollapsed((prev) => !prev)}>
            {artConfigsCollapsed ? "Expand" : "Collapse"}
          </button>
        </div>
        {!artConfigsCollapsed && (
          <>
            <section style={{ display: "grid", gap: "8px" }}>
              <div style={{ fontWeight: 600 }}>Artist</div>
              <input
                className="input"
                placeholder="Search artists..."
                value={artistQuery}
                onChange={(event) => setArtistQuery(event.target.value)}
              />
              {artistSearch.isFetching && renderStatus("Searching artists...")}
              {artistSearch.isError && renderStatus("Artist search failed.")}
              {artistResults.length > 0 && (
                <div style={{ display: "grid", gap: "6px" }}>
                  {artistResults.map((hit) => (
                    <button
                      key={hit["Artist ID"]}
                      type="button"
                      className="btn"
                      onClick={() => {
                        setSelectedArtist(hit);
                        setArtistQuery(hit.Title);
                      }}
                      style={{
                        textAlign: "left",
                        display: "flex",
                        flexDirection: "column",
                        gap: "2px",
                      }}
                    >
                      <span>{hit.Title}</span>
                      <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                        {hit["Artist ID"]}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {!artistSearch.isFetching &&
                debouncedArtistQuery.trim().length > 0 &&
                artistResults.length === 0 &&
                renderStatus("No artist results.")}
              {selectedArtist && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "8px",
                    fontSize: "12px",
                  }}
                >
                  <span style={{ color: "var(--muted)" }}>
                    Selected: {selectedArtistLabel} ({selectedArtist["Artist ID"]})
                  </span>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setSelectedArtist(null);
                      setUseArtistFilter(false);
                    }}
                  >
                    Clear
                  </button>
                </div>
              )}
            </section>

            <section style={{ display: "grid", gap: "8px" }}>
              <div style={{ fontWeight: 600 }}>Artwork</div>
              <input
                className="input"
                placeholder="Search artworks by title or description..."
                value={artworkQuery}
                onChange={(event) => setArtworkQuery(event.target.value)}
              />
              {artworkSearch.isFetching && renderStatus("Searching artworks...")}
              {artworkSearch.isError && renderStatus("Artwork search failed.")}
              {artworkResults.length > 0 && (
                <div style={{ display: "grid", gap: "6px" }}>
                  {artworkResults.map((hit) => (
                    <button
                      key={hit["Artwork QID"]}
                      type="button"
                      className="btn"
                      onClick={() => setSelectedArtwork(hit)}
                      style={{
                        textAlign: "left",
                        display: "flex",
                        flexDirection: "column",
                        gap: "2px",
                      }}
                    >
                      <span>{titleFromArtwork(hit)}</span>
                      <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                        {hit["Artwork QID"]}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {!artworkSearch.isFetching &&
                debouncedArtworkQuery.trim().length > 0 &&
                artworkResults.length === 0 &&
                renderStatus("No artwork results.")}
              {selectedArtwork && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "8px",
                    fontSize: "12px",
                  }}
                >
                  <span style={{ color: "var(--muted)" }}>
                    Selected: {selectedArtworkLabel} ({selectedArtwork["Artwork QID"]})
                  </span>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setSelectedArtwork(null)}
                  >
                    Clear
                  </button>
                </div>
              )}
            </section>

            <section style={{ display: "grid", gap: "10px" }}>
              <div style={{ fontWeight: 600 }}>Optional filters</div>
              <label style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <input
                  type="checkbox"
                  checked={useArtistFilter}
                  onChange={(event) => setUseArtistFilter(event.target.checked)}
                  disabled={!selectedArtist}
                />
                <span style={{ fontSize: "13px" }}>
                  Artworks by selected artist
                </span>
              </label>
              {useArtistFilter && !selectedArtist && renderStatus("Select an artist first.")}
              {useArtistFilter && selectedArtist && (
                <div style={{ display: "grid", gap: "6px" }}>
                  {artistArtworks.isFetching && renderStatus("Loading artist artworks...")}
                  {artistArtworks.isError && renderStatus("Artist artwork lookup failed.")}
                  {artistArtworkResults.length > 0 &&
                    artistArtworkResults.map((hit) => (
                      <button
                        key={hit["Artwork QID"]}
                        type="button"
                        className="btn"
                        onClick={() => setSelectedArtwork(hit)}
                        style={{
                          textAlign: "left",
                          display: "flex",
                          flexDirection: "column",
                          gap: "2px",
                        }}
                      >
                        <span>{titleFromArtwork(hit)}</span>
                        <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                          {hit["Artwork QID"]}
                        </span>
                      </button>
                    ))}
                  {!artistArtworks.isFetching &&
                    artistArtworkResults.length === 0 &&
                    renderStatus("No artworks for this artist.")}
                </div>
              )}
              <div style={{ display: "grid", gap: "6px" }}>
                <label style={{ fontSize: "13px" }}>Medium / material</label>
                <input
                  className="input"
                  placeholder="e.g. oil, marble..."
                  value={mediumQuery}
                  onChange={(event) => setMediumQuery(event.target.value)}
                />
                {mediumSearch.isFetching && renderStatus("Searching by medium...")}
                {mediumSearch.isError && renderStatus("Medium search failed.")}
                {mediumResults.length > 0 && (
                  <div style={{ display: "grid", gap: "6px" }}>
                    {mediumResults.map((hit) => (
                      <button
                        key={hit["Artwork QID"]}
                        type="button"
                        className="btn"
                        onClick={() => setSelectedArtwork(hit)}
                        style={{
                          textAlign: "left",
                          display: "flex",
                          flexDirection: "column",
                          gap: "2px",
                        }}
                      >
                        <span>{titleFromArtwork(hit)}</span>
                        <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                          {(hit["Material Labels"] || []).join(", ") ||
                            hit["Artwork QID"]}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
                {!mediumSearch.isFetching &&
                  debouncedMediumQuery.trim().length > 0 &&
                  mediumResults.length === 0 &&
                  renderStatus("No medium results.")}
              </div>
            </section>

            <section style={{ display: "grid", gap: "8px" }}>
              <div style={{ fontWeight: 600 }}>Artwork detail</div>
              {artworkDetail.isFetching && renderStatus("Loading artwork detail...")}
              {artworkDetail.isError && renderStatus("Artwork detail lookup failed.")}
              {detailLines.length === 0 && !artworkDetail.isFetching
                ? renderStatus("Select an artwork to see details.")
                : detailLines.map((line) => (
                    <div key={line} style={{ fontSize: "12px", color: "var(--muted)" }}>
                      {line}
                    </div>
                  ))}
            </section>
          </>
        )}
      </section>
    </div>
  );
}
