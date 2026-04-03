import { useState } from "react";
import ResizableVerticalPanels from "../../components/ResizablePanels";
import { useDesigner } from "../../state/designerStore";
import type { LatentArtMetadata } from "../../state/designerStore";
import LatentSpaceTSNECloud from "./LatentSpaceTSNECloud";

const METADATA_FIELDS: Array<{ key: keyof LatentArtMetadata; label: string }> = [
  { key: "author", label: "Author" },
  { key: "country", label: "Country" },
  { key: "institution", label: "Institution" },
  { key: "dateStart", label: "Date start" },
  { key: "dateEnd", label: "Date end" },
];

type MetadataPanelProps = {
  collapsed: boolean;
  onToggle: () => void;
};

function MetadataPanel({ collapsed, onToggle }: MetadataPanelProps) {
  const { metadata, selectedArtworkKey } = useDesigner();
  const hasValues = Object.values(metadata).some((value) => value.trim() !== "");
  const showMetadata = hasValues || Boolean(selectedArtworkKey);
  const imageSrc = selectedArtworkKey
    ? `/api/latent-art-spaces/images/${encodeURIComponent(selectedArtworkKey)}`
    : null;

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
        <h3 style={{ margin: 0 }}>Metadata</h3>
        <button className="btn" onClick={onToggle}>
          {collapsed ? "Expand" : "Collapse"}
        </button>
      </div>
      {!collapsed && (
        <>
          {imageSrc && (
            <div style={{ marginBottom: "12px" }}>
              <img
                src={imageSrc}
                alt="Selected artwork"
                style={{
                  width: "100%",
                  maxHeight: "240px",
                  objectFit: "contain",
                  borderRadius: "8px",
                  border: "1px solid var(--border)",
                  background: "var(--surface-muted)",
                }}
                loading="lazy"
              />
            </div>
          )}
          {showMetadata ? (
            <div style={{ display: "grid", gap: "8px" }}>
              {METADATA_FIELDS.map(({ key, label }) => {
                const value = metadata[key];
                return (
                  <div
                    key={key}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "140px 1fr",
                      gap: "12px",
                      padding: "6px 0",
                      borderBottom: "1px solid var(--border)",
                    }}
                  >
                    <div
                      style={{
                        color: "var(--muted)",
                        fontSize: "12px",
                        textTransform: "uppercase",
                      }}
                    >
                      {label}
                    </div>
                    <div>{value || "—"}</div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div style={{ color: "var(--muted)" }}>
              Add metadata in Controls to annotate the latent space.
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function LatentArtSpacesPage() {
  const [metadataCollapsed, setMetadataCollapsed] = useState(false);

  return (
    <ResizableVerticalPanels
      initialTopRatio={0.65}
      minTopRatio={0.2}
      minBottomRatio={0.2}
      gap={12}
      handleLabel="Resize latent space and metadata panels"
      bottomCollapsed={metadataCollapsed}
      top={
        <div
          className="panel"
          style={{
            overflow: "hidden",
            display: "grid",
            gridTemplateRows: "40px 1fr",
            minHeight: 0,
            height: "100%",
          }}
        >
          <div
            style={{
              padding: "6px 10px",
              borderBottom: "1px solid var(--border)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <strong>LatentArtSpaces</strong>
          </div>
          <div
            style={{
              padding: "12px",
              display: "grid",
              gridTemplateColumns: "minmax(0, 1fr)",
              minHeight: 0,
              height: "100%",
            }}
          >
            <div
              style={{
                border: "1px solid var(--border)",
                borderRadius: "8px",
                padding: "12px",
                background: "var(--surface)",
                minHeight: 0,
                display: "flex",
                flexDirection: "column",
                height: "100%",
                overflow: "hidden",
              }}
            >
              <LatentSpaceTSNECloud />
            </div>
          </div>
        </div>
      }
      bottom={
        <MetadataPanel
          collapsed={metadataCollapsed}
          onToggle={() => setMetadataCollapsed((prev) => !prev)}
        />
      }
    />
  );
}
