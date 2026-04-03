import { useEffect } from "react";

export type ImageCarouselItem = {
  url: string;
  filename: string;
};

interface ImageCarouselModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  items: ImageCarouselItem[];
  activeIndex: number;
  onPrev: () => void;
  onNext: () => void;
  onSetIndex: (index: number) => void;
  loading?: boolean;
  emptyMessage?: string;
}

export default function ImageCarouselModal({
  open,
  onOpenChange,
  title,
  items,
  activeIndex,
  onPrev,
  onNext,
  onSetIndex,
  loading = false,
  emptyMessage = "No images available for this artist.",
}: ImageCarouselModalProps) {
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onOpenChange(false);
        return;
      }
      if (!items.length) return;
      if (event.key === "ArrowLeft") {
        onPrev();
      }
      if (event.key === "ArrowRight") {
        onNext();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, items.length, onNext, onOpenChange, onPrev]);

  if (!open) return null;

  const hasItems = items.length > 0;
  const safeIndex = hasItems ? Math.min(Math.max(activeIndex, 0), items.length - 1) : 0;
  const activeItem = hasItems ? items[safeIndex] : null;

  return (
    <div
      role="presentation"
      onClick={() => onOpenChange(false)}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0, 0, 0, 0.72)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "24px",
        zIndex: 40,
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(event) => event.stopPropagation()}
        style={{
          width: "min(960px, 94vw)",
          background: "var(--panel)",
          border: "1px solid var(--border)",
          borderRadius: "12px",
          padding: "16px",
          display: "grid",
          gap: "12px",
          boxShadow: "0 20px 40px rgba(0, 0, 0, 0.4)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ fontWeight: 600 }}>{title}</div>
          <button className="btn" onClick={() => onOpenChange(false)}>
            Close
          </button>
        </div>

        {loading ? (
          <div style={{ padding: "32px", textAlign: "center", color: "var(--muted)" }}>
            Loading images...
          </div>
        ) : !hasItems ? (
          <div style={{ padding: "32px", textAlign: "center", color: "var(--muted)" }}>
            {emptyMessage}
          </div>
        ) : (
          <div style={{ display: "grid", gap: "12px" }}>
            <div
              style={{
                borderRadius: "10px",
                background: "var(--surface)",
                padding: "12px",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                minHeight: "280px",
              }}
            >
              <img
                src={activeItem?.url}
                alt={activeItem?.filename ?? "Artist image"}
                style={{
                  maxWidth: "100%",
                  maxHeight: "70vh",
                  objectFit: "contain",
                  display: "block",
                }}
              />
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
              {items.length > 1 && (
                <button className="btn" onClick={onPrev} aria-label="Previous image">
                  Prev
                </button>
              )}
              <div style={{ flex: 1, textAlign: "center", color: "var(--muted)" }}>
                {safeIndex + 1} / {items.length}
                {activeItem?.filename ? ` - ${activeItem.filename}` : ""}
              </div>
              {items.length > 1 && (
                <button className="btn" onClick={onNext} aria-label="Next image">
                  Next
                </button>
              )}
            </div>

            {items.length > 1 && (
              <select
                className="input"
                value={safeIndex}
                onChange={(event) => onSetIndex(Number(event.target.value))}
                style={{ width: "100%", padding: "6px 8px" }}
              >
                {items.map((item, index) => (
                  <option key={`${item.filename}-${index}`} value={index}>
                    {index + 1} - {item.filename}
                  </option>
                ))}
              </select>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
