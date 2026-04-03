import { useQuery } from "@tanstack/react-query";
import { j } from "../../api/base";

type GalleryImage = {
  image_id: string;
  file_url: string;
  title?: string;
};

export default function GalleryView() {
  const imagesQ = useQuery({
    queryKey: ["gallery", "random-images"],
    queryFn: () =>
      j<GalleryImage[]>(
        fetch("/api/gallery/random-images?limit=12")
      ),
  });

  const images = imagesQ.data ?? [];

  return (
    <div
      className="panel"
      style={{
        padding: "12px",
        height: "100%",
        overflow: "auto",
        display: "grid",
        gridTemplateRows: "auto 1fr",
        gap: "12px",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "10px",
        }}
      >
        <div>
          <strong>Gallery View</strong>
          <div style={{ color: "var(--muted)", fontSize: "12px" }}>
            Random images from the ArtBench-10 dataset
          </div>
        </div>
        <button
          className="btn"
          onClick={() => imagesQ.refetch()}
          disabled={imagesQ.isFetching}
        >
          {imagesQ.isFetching ? "Refreshing..." : "Shuffle"}
        </button>
      </div>
      {imagesQ.isLoading ? (
        <div style={{ color: "var(--muted)" }}>Loading random images...</div>
      ) : imagesQ.isError ? (
        <div style={{ color: "var(--muted)" }}>
          Unable to load images right now.
        </div>
      ) : images.length === 0 ? (
        <div style={{ color: "var(--muted)" }}>
          No impressionism images found.
        </div>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
            gap: "12px",
          }}
        >
          {images.map((img) => (
            <figure
              key={img.image_id}
              style={{ margin: 0, display: "grid", gap: "6px" }}
            >
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: "8px",
                  overflow: "hidden",
                }}
              >
                <img
                  src={img.file_url}
                  alt={img.title || "Impressionism sample"}
                  loading="lazy"
                  style={{
                    width: "100%",
                    height: "140px",
                    objectFit: "cover",
                    display: "block",
                  }}
                />
              </div>
              <figcaption
                style={{
                  fontSize: "12px",
                  color: "var(--muted)",
                  lineHeight: 1.3,
                }}
              >
                {img.title || "Untitled"}
              </figcaption>
            </figure>
          ))}
        </div>
      )}
    </div>
  );
}
