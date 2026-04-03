import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent, PointerEvent, WheelEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { j } from "../../api/base";
import { useDesigner } from "../../state/designerStore";
import type { LatentArtMetadata } from "../../state/designerStore";
import useDebouncedValue from "./useDebouncedValue";

type LatentPoint = {
  artwork_key: string;
  x: number;
  y: number;
  artist: string;
  filename: string;
  class_name: string;
};

type LatentPointsResponse = {
  layout: string;
  version: string;
  points: LatentPoint[];
};

type ArtworkResponse = {
  artwork_key: string;
  meta?: { artist?: string };
};

type ScreenPoint = {
  x: number;
  y: number;
  point: LatentPoint;
};

const EMPTY_METADATA: LatentArtMetadata = {
  author: "",
  country: "",
  institution: "",
  dateStart: "",
  dateEnd: "",
};

const ZOOM_MIN = 0.6;
const ZOOM_MAX = 6;
const ZOOM_SENSITIVITY = 0.0015;
const HOVER_RADIUS = 8;
const CLICK_RADIUS = 6;

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

const getPointLabel = (point: LatentPoint) => {
  const artist = point.artist?.trim();
  if (artist) return artist;
  const filename = point.filename?.trim();
  if (filename) return filename;
  return point.artwork_key;
};

export default function LatentSpaceTSNECloud() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const screenPointsRef = useRef<ScreenPoint[]>([]);
  const pendingSelectionRef = useRef<string | null>(null);
  const [viewport, setViewport] = useState({ width: 0, height: 0 });
  const [view, setView] = useState({ zoom: 1, panX: 0, panY: 0 });
  const viewRef = useRef(view);
  const [hoveredPoint, setHoveredPoint] = useState<{
    key: string;
    label: string;
    x: number;
    y: number;
  } | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const dragStateRef = useRef<{
    x: number;
    y: number;
    panX: number;
    panY: number;
  } | null>(null);
  const didDragRef = useRef(false);

  const {
    setSelectedArtwork,
    selectedLayout,
    selectedSpace,
    selectedClassName,
    facetsFailed,
  } = useDesigner();

  const debouncedLayout = useDebouncedValue(selectedLayout, 200);
  const debouncedSpace = useDebouncedValue(selectedSpace, 200);
  const debouncedClassName = useDebouncedValue(selectedClassName, 200);

  const pointsQ = useQuery({
    queryKey: [
      "latent-art-spaces",
      "points",
      debouncedLayout,
      facetsFailed ? "fallback" : "filtered",
      debouncedSpace?.embedding_model ?? "",
      debouncedSpace?.embedding_rev ?? "",
      debouncedSpace?.layout_version ?? "",
      debouncedClassName ?? "",
    ],
    queryFn: () => {
      const params = new URLSearchParams({ layout: debouncedLayout });
      if (!facetsFailed && debouncedSpace) {
        params.set("embedding_model", debouncedSpace.embedding_model);
        params.set("embedding_rev", debouncedSpace.embedding_rev);
        if (debouncedSpace.layout_version) {
          params.set("layout_version", debouncedSpace.layout_version);
        }
      }
      if (!facetsFailed && debouncedClassName) {
        params.set("class_name", debouncedClassName);
      }
      return j<LatentPointsResponse>(
        fetch(`/api/latent-art-spaces/points?${params.toString()}`)
      );
    },
    enabled: Boolean(debouncedLayout),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });

  const points = pointsQ.data?.points ?? [];

  const bounds = useMemo(() => {
    if (points.length === 0) {
      return null;
    }
    let minX = points[0].x;
    let maxX = points[0].x;
    let minY = points[0].y;
    let maxY = points[0].y;
    for (const point of points) {
      if (point.x < minX) minX = point.x;
      if (point.x > maxX) maxX = point.x;
      if (point.y < minY) minY = point.y;
      if (point.y > maxY) maxY = point.y;
    }
    return { minX, maxX, minY, maxY };
  }, [points]);

  useEffect(() => {
    viewRef.current = view;
  }, [view]);

  useEffect(() => {
    const node = containerRef.current;
    if (!node) return;

    const handleResize = () => {
      const rect = node.getBoundingClientRect();
      setViewport({ width: rect.width, height: rect.height });
    };

    handleResize();

    const observer = new ResizeObserver(handleResize);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !bounds || viewport.width === 0 || viewport.height === 0) {
      screenPointsRef.current = [];
      return;
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(viewport.width * dpr);
    canvas.height = Math.floor(viewport.height * dpr);
    canvas.style.width = `${viewport.width}px`;
    canvas.style.height = `${viewport.height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, viewport.width, viewport.height);

    const padding = 18;
    const usableWidth = Math.max(viewport.width - padding * 2, 1);
    const usableHeight = Math.max(viewport.height - padding * 2, 1);
    const rangeX = Math.max(bounds.maxX - bounds.minX, 1e-6);
    const rangeY = Math.max(bounds.maxY - bounds.minY, 1e-6);
    const scale = Math.min(usableWidth / rangeX, usableHeight / rangeY);
    const widthUsed = rangeX * scale;
    const heightUsed = rangeY * scale;
    const offsetX = (viewport.width - widthUsed) / 2;
    const offsetY = (viewport.height - heightUsed) / 2;

    const { zoom, panX, panY } = view;
    const screenPoints = points.map((point) => {
      const baseX = offsetX + (point.x - bounds.minX) * scale;
      const baseY = offsetY + (bounds.maxY - point.y) * scale;
      const x = baseX * zoom + panX;
      const y = baseY * zoom + panY;
      return { x, y, point };
    });
    screenPointsRef.current = screenPoints;

    const radius = 2;
    ctx.fillStyle = "rgba(255, 255, 255, 0.65)";
    ctx.beginPath();
    for (const point of screenPoints) {
      ctx.moveTo(point.x + radius, point.y);
      ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
    }
    ctx.fill();

    if (hoveredPoint) {
      ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
      ctx.beginPath();
      ctx.arc(hoveredPoint.x, hoveredPoint.y, radius + 2, 0, Math.PI * 2);
      ctx.fill();
    }
  }, [bounds, hoveredPoint, points, view, viewport]);

  const updateHover = useCallback((clientX: number, clientY: number) => {
    const canvas = canvasRef.current;
    const screenPoints = screenPointsRef.current;
    if (!canvas || screenPoints.length === 0) {
      setHoveredPoint((current) => (current ? null : current));
      return;
    }

    const rect = canvas.getBoundingClientRect();
    const hoverX = clientX - rect.left;
    const hoverY = clientY - rect.top;
    const hitRadiusSq = HOVER_RADIUS * HOVER_RADIUS;

    let closest: ScreenPoint | null = null;
    let closestDist = hitRadiusSq;

    for (const point of screenPoints) {
      const dx = point.x - hoverX;
      const dy = point.y - hoverY;
      const dist = dx * dx + dy * dy;
      if (dist <= closestDist) {
        closest = point;
        closestDist = dist;
      }
    }

    setHoveredPoint((current) => {
      if (!closest) {
        return current ? null : current;
      }
      const nextKey = closest.point.artwork_key;
      if (
        current &&
        current.key === nextKey &&
        Math.abs(current.x - closest.x) < 0.1 &&
        Math.abs(current.y - closest.y) < 0.1
      ) {
        return current;
      }
      return {
        key: nextKey,
        label: getPointLabel(closest.point),
        x: closest.x,
        y: closest.y,
      };
    });
  }, []);

  const handleCanvasClick = useCallback(
    async (event: MouseEvent<HTMLCanvasElement>) => {
      if (didDragRef.current) {
        didDragRef.current = false;
        return;
      }
      const screenPoints = screenPointsRef.current;
      if (screenPoints.length === 0) return;

      const rect = event.currentTarget.getBoundingClientRect();
      const clickX = event.clientX - rect.left;
      const clickY = event.clientY - rect.top;
      const hitRadiusSq = CLICK_RADIUS * CLICK_RADIUS;

      let closest: ScreenPoint | null = null;
      let closestDist = hitRadiusSq;

      for (const point of screenPoints) {
        const dx = point.x - clickX;
        const dy = point.y - clickY;
        const dist = dx * dx + dy * dy;
        if (dist <= closestDist) {
          closest = point;
          closestDist = dist;
        }
      }

      if (!closest) return;

      const artworkKey = closest.point.artwork_key;
      pendingSelectionRef.current = artworkKey;
      setSelectedArtwork(artworkKey, EMPTY_METADATA);

      try {
        const artwork = await j<ArtworkResponse>(
          fetch(
            `/api/latent-art-spaces/artworks/${encodeURIComponent(artworkKey)}`
          )
        );
        if (pendingSelectionRef.current !== artworkKey) return;

        const author = artwork.meta?.artist ?? closest.point.artist ?? "";
        setSelectedArtwork(artworkKey, {
          author,
          country: "",
          institution: "",
          dateStart: "",
          dateEnd: "",
        });
      } catch (error) {
        console.error("Failed to load artwork metadata", error);
      }
    },
    [setSelectedArtwork]
  );

  const handlePointerDown = useCallback((event: PointerEvent<HTMLCanvasElement>) => {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    dragStateRef.current = {
      x: event.clientX,
      y: event.clientY,
      panX: viewRef.current.panX,
      panY: viewRef.current.panY,
    };
    didDragRef.current = false;
    setIsDragging(true);
    setHoveredPoint(null);
  }, []);

  const handlePointerMove = useCallback(
    (event: PointerEvent<HTMLCanvasElement>) => {
      if (dragStateRef.current) {
        const dx = event.clientX - dragStateRef.current.x;
        const dy = event.clientY - dragStateRef.current.y;
        if (!didDragRef.current && (Math.abs(dx) > 2 || Math.abs(dy) > 2)) {
          didDragRef.current = true;
        }
        setView((prev) => ({
          ...prev,
          panX: dragStateRef.current!.panX + dx,
          panY: dragStateRef.current!.panY + dy,
        }));
        return;
      }
      updateHover(event.clientX, event.clientY);
    },
    [updateHover]
  );

  const handlePointerUp = useCallback(
    (event: PointerEvent<HTMLCanvasElement>) => {
      if (dragStateRef.current) {
        dragStateRef.current = null;
        setIsDragging(false);
      }
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
      updateHover(event.clientX, event.clientY);
    },
    [updateHover]
  );

  const handlePointerLeave = useCallback(
    (event?: PointerEvent<HTMLCanvasElement>) => {
      if (event && event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
      dragStateRef.current = null;
      setIsDragging(false);
      setHoveredPoint(null);
    },
    []
  );

  const handleWheel = useCallback(
    (event: WheelEvent<HTMLCanvasElement>) => {
      if (points.length === 0) return;
      event.preventDefault();

      const rect = event.currentTarget.getBoundingClientRect();
      const zoomCenterX = event.clientX - rect.left;
      const zoomCenterY = event.clientY - rect.top;
      const zoomFactor = Math.exp(-event.deltaY * ZOOM_SENSITIVITY);

      setView((prev) => {
        const nextZoom = clamp(prev.zoom * zoomFactor, ZOOM_MIN, ZOOM_MAX);
        if (nextZoom === prev.zoom) return prev;
        const scale = nextZoom / prev.zoom;
        return {
          zoom: nextZoom,
          panX: zoomCenterX - (zoomCenterX - prev.panX) * scale,
          panY: zoomCenterY - (zoomCenterY - prev.panY) * scale,
        };
      });

      updateHover(event.clientX, event.clientY);
    },
    [points.length, updateHover]
  );

  const cursor = isDragging ? "grabbing" : hoveredPoint ? "pointer" : "grab";

  return (
    <div
      style={{
        display: "grid",
        gap: "12px",
        gridTemplateRows: "auto 1fr auto",
        height: "100%",
        minHeight: 0,
      }}
    >
      <div
        style={{ fontSize: "12px", textTransform: "uppercase", color: "var(--muted)" }}
      >
        Particle cloud
      </div>
      <div
        ref={containerRef}
        style={{
          position: "relative",
          border: "1px solid var(--border)",
          borderRadius: "10px",
          background:
            "radial-gradient(60% 60% at 20% 20%, rgba(255,255,255,0.08), transparent 70%), radial-gradient(70% 70% at 80% 70%, rgba(255,255,255,0.06), transparent 72%), var(--surface)",
          overflow: "hidden",
          minHeight: 0,
          flex: "1 1 auto",
        }}
      >
        <canvas
          ref={canvasRef}
          onClick={handleCanvasClick}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerLeave}
          onPointerLeave={handlePointerLeave}
          onWheel={handleWheel}
          style={{
            width: "100%",
            height: "100%",
            display: "block",
            cursor,
            touchAction: "none",
          }}
          aria-label={`Latent art space ${selectedLayout} projection`}
        />
        {hoveredPoint && (
          <div
            style={{
              position: "absolute",
              left: hoveredPoint.x,
              top: hoveredPoint.y,
              transform: "translate(10px, -12px)",
              padding: "6px 8px",
              borderRadius: "6px",
              background: "rgba(15, 15, 15, 0.85)",
              color: "#fff",
              fontSize: "12px",
              pointerEvents: "none",
              whiteSpace: "nowrap",
              boxShadow: "0 6px 16px rgba(0, 0, 0, 0.25)",
            }}
          >
            {hoveredPoint.label}
          </div>
        )}
        {pointsQ.isLoading && (
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--muted)",
              fontSize: "12px",
              textTransform: "uppercase",
              letterSpacing: "0.8px",
              pointerEvents: "none",
            }}
          >
            Loading {selectedLayout} cloud
          </div>
        )}
        {pointsQ.isError && (
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--muted)",
              fontSize: "12px",
              textTransform: "uppercase",
              letterSpacing: "0.8px",
              pointerEvents: "none",
            }}
          >
            Failed to load cloud
          </div>
        )}
      </div>
      <div style={{ color: "var(--muted)", fontSize: "12px" }}>
        {pointsQ.data
          ? `${points.length} points - ${pointsQ.data.layout} (${pointsQ.data.version})`
          : `Fetching ${selectedLayout} layout`}
      </div>
    </div>
  );
}
