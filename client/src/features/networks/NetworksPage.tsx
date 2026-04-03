import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import {
  fetchArtistDetail,
  fetchArtistImages,
  fetchNetworkGraph,
  searchArtists,
} from "../../api/networksV2";
import ResizableVerticalPanels from "../../components/ResizablePanels";
import { useNetworks } from "../../state/networkStore";
import ImageCarouselModal from "./ImageCarouselModal";
import NetworkGraphViewer from "./NetworkGraphViewer";

const CUSTOM_PRESET = "__custom__";

type Relationship = { relation: string; artist_id: string; label: string };

const formatFactValue = (value: unknown) => {
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return "—";
    }
  }
  return String(value);
};

export default function NetworksPage() {
  const { preset, relKeep, seedN, requireImages } = useNetworks();
  const [selectedArtistId, setSelectedArtistId] = useState<string | null>(null);
  const [isImageModalOpen, setIsImageModalOpen] = useState(false);
  const [activeImageIndex, setActiveImageIndex] = useState(0);
  const [searchInput, setSearchInput] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [detailsCollapsed, setDetailsCollapsed] = useState(false);
  const relKey = useMemo(() => relKeep.slice().sort().join("|"), [relKeep]);
  const effectivePreset = preset && preset !== CUSTOM_PRESET ? preset : null;
  const effectiveRelKeep = effectivePreset ? [] : relKeep;

  const graphQ = useQuery({
    queryKey: ["v2-graph", effectivePreset, seedN, requireImages, relKey],
    queryFn: () =>
      fetchNetworkGraph({
        seed_n: seedN,
        preset: effectivePreset,
        rel_keep: effectiveRelKeep,
        require_images: requireImages,
      }),
  });

  const artistQ = useQuery({
    queryKey: ["artist", selectedArtistId],
    enabled: Boolean(selectedArtistId),
    queryFn: () => fetchArtistDetail(selectedArtistId ?? ""),
  });

  const imagesQ = useQuery({
    queryKey: ["artist", selectedArtistId, "images", 24],
    enabled: Boolean(selectedArtistId),
    queryFn: () => fetchArtistImages(selectedArtistId ?? "", 24),
  });

  useEffect(() => {
    const trimmed = searchInput.trim();
    const handle = window.setTimeout(() => {
      setSearchQuery(trimmed);
    }, 250);
    return () => window.clearTimeout(handle);
  }, [searchInput]);

  const searchQ = useQuery({
    queryKey: ["artist-search", searchQuery],
    enabled: searchQuery.length > 0,
    queryFn: () => searchArtists(searchQuery, 10),
  });

  const modalItems = (imagesQ.data?.items ?? []).map((item) => ({
    url: item.image_url,
    filename: item.title ?? item.artwork_key,
  }));

  useEffect(() => {
    if (!modalItems.length) {
      setActiveImageIndex(0);
      return;
    }
    if (activeImageIndex > modalItems.length - 1) {
      setActiveImageIndex(0);
    }
  }, [activeImageIndex, modalItems.length]);

  const handleSelectArtist = (artistId: string) => {
    setSelectedArtistId(artistId);
    setActiveImageIndex(0);
    setIsImageModalOpen(true);
  };

  const handlePrevImage = () => {
    if (!modalItems.length) return;
    setActiveImageIndex((index) => (index - 1 + modalItems.length) % modalItems.length);
  };

  const handleNextImage = () => {
    if (!modalItems.length) return;
    setActiveImageIndex((index) => (index + 1) % modalItems.length);
  };

  const handleSetIndex = (index: number) => {
    if (!modalItems.length) return;
    const next = Math.max(0, Math.min(index, modalItems.length - 1));
    setActiveImageIndex(next);
  };

  const artist = artistQ.data?.artist;
  const factsEntries = Object.entries(artistQ.data?.facts ?? {});
  const graphNodes = graphQ.data?.nodes ?? [];
  const graphEdges = graphQ.data?.edges ?? [];
  const nodeLabelMap = useMemo(() => {
    const map = new Map<string, string>();
    graphNodes.forEach((node) => {
      map.set(node.id, node.label ?? node.id);
    });
    return map;
  }, [graphNodes]);

  const { incoming, outgoing } = useMemo(() => {
    if (!selectedArtistId) {
      return { incoming: [] as Relationship[], outgoing: [] as Relationship[] };
    }
    const inRels: Relationship[] = [];
    const outRels: Relationship[] = [];
    graphEdges.forEach((edge) => {
      if (edge.source === selectedArtistId) {
        outRels.push({
          relation: edge.relation,
          artist_id: edge.target,
          label: nodeLabelMap.get(edge.target) ?? edge.target,
        });
      }
      if (edge.target === selectedArtistId) {
        inRels.push({
          relation: edge.relation,
          artist_id: edge.source,
          label: nodeLabelMap.get(edge.source) ?? edge.source,
        });
      }
    });
    return { incoming: inRels, outgoing: outRels };
  }, [graphEdges, nodeLabelMap, selectedArtistId]);

  return (
    <>
      <ResizableVerticalPanels
        initialTopRatio={0.7}
        minTopRatio={0.2}
        minBottomRatio={0.2}
        gap={12}
        handleLabel="Resize viewer and details panels"
        bottomCollapsed={detailsCollapsed}
        top={
          <div
            className="panel"
            style={{
              overflow: "hidden",
              display: "grid",
              gridTemplateRows: "36px 1fr",
              height: "100%",
              minHeight: 0,
            }}
          >
            <div
              style={{
                padding: "6px 10px",
                borderBottom: "1px solid var(--border)",
                display: "flex",
                alignItems: "center",
              }}
            >
              <strong>Network Viewer</strong>
            </div>
            <div style={{ minHeight: 0 }}>
              {graphQ.isLoading ? (
                <div style={{ padding: "12px" }}>Loading network...</div>
              ) : graphQ.isError ? (
                <div style={{ padding: "12px", color: "var(--muted)" }}>
                  Unable to load the network graph.
                </div>
              ) : (
                <div style={{ height: "100%", width: "100%" }}>
                  <NetworkGraphViewer
                    nodes={graphQ.data?.nodes ?? []}
                    edges={graphQ.data?.edges ?? []}
                    onNodeClick={handleSelectArtist}
                  />
                </div>
              )}
            </div>
          </div>
        }
        bottom={
          <div
            className="panel"
            style={{
              overflow: "auto",
              padding: "12px",
              height: "100%",
              display: "flex",
              flexDirection: "column",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                borderBottom: detailsCollapsed ? "none" : "1px solid var(--border)",
                paddingBottom: detailsCollapsed ? 0 : "8px",
                marginBottom: detailsCollapsed ? 0 : "12px",
              }}
            >
              <h3 style={{ margin: 0 }}>Artist Search</h3>
              <button className="btn" onClick={() => setDetailsCollapsed((prev) => !prev)}>
                {detailsCollapsed ? "Expand" : "Collapse"}
              </button>
            </div>

            {!detailsCollapsed && (
              <div style={{ display: "grid", gap: "16px" }}>
                <div>
                  <input
                    className="input"
                    placeholder="Search artists..."
                    value={searchInput}
                    onChange={(event) => setSearchInput(event.target.value)}
                    style={{ width: "100%" }}
                  />
                  {searchQ.isFetching && (
                    <div style={{ marginTop: "6px", color: "var(--muted)" }}>
                      Searching...
                    </div>
                  )}
                  {searchQuery.length > 0 && !searchQ.isFetching && (
                    <div style={{ marginTop: "8px", display: "grid", gap: "6px" }}>
                      {searchQ.isError ? (
                        <div style={{ color: "var(--muted)" }}>
                          Unable to search artists right now.
                        </div>
                      ) : (
                        <>
                          {(searchQ.data?.artists ?? []).map((candidate) => (
                            <button
                              key={candidate.id}
                              onClick={() => handleSelectArtist(candidate.id)}
                              style={{
                                textAlign: "left",
                                padding: "6px 8px",
                                borderRadius: "8px",
                                border: "1px solid var(--border)",
                                background: "transparent",
                                color: "var(--text)",
                                cursor: "pointer",
                                display: "flex",
                                justifyContent: "space-between",
                                gap: "8px",
                              }}
                            >
                              <span>{candidate.label}</span>
                              <span style={{ color: "var(--muted)", fontSize: "12px" }}>
                                {candidate.has_images ? "images" : "no images"}
                              </span>
                            </button>
                          ))}
                          {(searchQ.data?.artists?.length ?? 0) === 0 && (
                            <div style={{ color: "var(--muted)" }}>No matches found.</div>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>

                <div>
                  <h3 style={{ marginTop: 0, marginBottom: "8px" }}>Selected Artist</h3>
                  {!selectedArtistId && (
                    <div style={{ color: "var(--muted)" }}>
                      Select an artist from the graph or search results.
                    </div>
                  )}
                  {selectedArtistId && artistQ.isLoading && (
                    <div style={{ color: "var(--muted)" }}>Loading artist details...</div>
                  )}
                  {selectedArtistId && artistQ.isError && (
                    <div style={{ color: "var(--muted)" }}>
                      Unable to load artist details.
                    </div>
                  )}
                  {artist && (
                    <div style={{ display: "grid", gap: "6px" }}>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: "10px",
                          flexWrap: "wrap",
                        }}
                      >
                        <div style={{ fontSize: "18px", fontWeight: 600 }}>
                          {artist.label}
                        </div>
                        <span
                          style={{
                            fontSize: "11px",
                            padding: "2px 8px",
                            borderRadius: "999px",
                            border: "1px solid var(--border)",
                            color: artist.has_images ? "var(--text)" : "var(--muted)",
                          }}
                        >
                          {artist.has_images ? "images" : "no images"}
                        </span>
                      </div>
                      <div style={{ color: "var(--muted)" }}>ID: {artist.id}</div>
                      <div style={{ color: "var(--muted)" }}>QID: {artist.id}</div>
                    </div>
                  )}
                </div>

                <div>
                  <h3 style={{ marginTop: 0, marginBottom: "8px" }}>Facts</h3>
                  {!artist && (
                    <div style={{ color: "var(--muted)" }}>No artist selected.</div>
                  )}
                  {artist && (
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Field</th>
                          <th>Value</th>
                        </tr>
                      </thead>
                      <tbody>
                        {factsEntries.length === 0 && (
                          <tr>
                            <td colSpan={2} style={{ color: "var(--muted)" }}>
                              —
                            </td>
                          </tr>
                        )}
                        {factsEntries.map(([key, value]) => (
                          <tr key={key}>
                            <td>{key}</td>
                            <td>{formatFactValue(value)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>

                <div>
                  <h3 style={{ marginTop: 0, marginBottom: "8px" }}>Relationships</h3>
                  {!artist && (
                    <div style={{ color: "var(--muted)" }}>No artist selected.</div>
                  )}
                  {artist && graphQ.isLoading && (
                    <div style={{ color: "var(--muted)" }}>Loading relationships...</div>
                  )}
                  {artist && graphQ.isError && (
                    <div style={{ color: "var(--muted)" }}>
                      Unable to load relationships.
                    </div>
                  )}
                  {artist && !graphQ.isLoading && !graphQ.isError && (
                    <div style={{ display: "grid", gap: "12px" }}>
                      <div>
                        <div style={{ fontWeight: 600, marginBottom: "6px" }}>Incoming</div>
                        {incoming.length === 0 ? (
                          <div style={{ color: "var(--muted)" }}>
                            No incoming relationships.
                          </div>
                        ) : (
                          <table className="table">
                            <thead>
                              <tr>
                                <th>Relation</th>
                                <th>Artist</th>
                              </tr>
                            </thead>
                            <tbody>
                              {incoming.map((rel, index) => (
                                <tr key={`${rel.artist_id}-${rel.relation}-${index}`}>
                                  <td>{rel.relation}</td>
                                  <td>
                                    <button
                                      onClick={() => handleSelectArtist(rel.artist_id)}
                                      style={{
                                        border: "none",
                                        padding: 0,
                                        background: "transparent",
                                        color: "var(--accent)",
                                        cursor: "pointer",
                                      }}
                                    >
                                      {rel.label || rel.artist_id}
                                    </button>
                                    {rel.label && (
                                      <span style={{ color: "var(--muted)", marginLeft: "6px" }}>
                                        {rel.artist_id}
                                      </span>
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        )}
                      </div>

                      <div>
                        <div style={{ fontWeight: 600, marginBottom: "6px" }}>Outgoing</div>
                        {outgoing.length === 0 ? (
                          <div style={{ color: "var(--muted)" }}>
                            No outgoing relationships.
                          </div>
                        ) : (
                          <table className="table">
                            <thead>
                              <tr>
                                <th>Relation</th>
                                <th>Artist</th>
                              </tr>
                            </thead>
                            <tbody>
                              {outgoing.map((rel, index) => (
                                <tr key={`${rel.artist_id}-${rel.relation}-${index}`}>
                                  <td>{rel.relation}</td>
                                  <td>
                                    <button
                                      onClick={() => handleSelectArtist(rel.artist_id)}
                                      style={{
                                        border: "none",
                                        padding: 0,
                                        background: "transparent",
                                        color: "var(--accent)",
                                        cursor: "pointer",
                                      }}
                                    >
                                      {rel.label || rel.artist_id}
                                    </button>
                                    {rel.label && (
                                      <span
                                        style={{ color: "var(--muted)", marginLeft: "6px" }}
                                      >
                                        {rel.artist_id}
                                      </span>
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        }
      />

      <ImageCarouselModal
        open={isImageModalOpen}
        onOpenChange={setIsImageModalOpen}
        title={artist?.label ?? "Artist images"}
        items={modalItems}
        activeIndex={activeImageIndex}
        onPrev={handlePrevImage}
        onNext={handleNextImage}
        onSetIndex={handleSetIndex}
        loading={imagesQ.isLoading}
        emptyMessage={
          imagesQ.isError ? "Unable to load images for this artist." : "No images available."
        }
      />
    </>
  );
}
