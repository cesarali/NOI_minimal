import { useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

type Node = {
  id: string;
  label?: string;
  has_images?: boolean;
  x?: number;
  y?: number;
};

type Edge = {
  src_id: string;
  dst_id: string;
  weight?: number;
};

const VIEWBOX_WIDTH = 800;
const VIEWBOX_HEIGHT = 520;
const PADDING = 28;
const MAX_FORCE_NODES = 1200;

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

const hashToUnit = (input: string) => {
  let hash = 2166136261;
  for (let i = 0; i < input.length; i++) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) / 2 ** 32;
};

const getInitialPosition = (id: string) => {
  const width = VIEWBOX_WIDTH - PADDING * 2;
  const height = VIEWBOX_HEIGHT - PADDING * 2;
  return {
    x: PADDING + hashToUnit(id) * width,
    y: PADDING + hashToUnit(`${id}:y`) * height,
  };
};

// Simple force-directed layout to approximate a spring layout.
const applyForceLayout = (nodes: Node[], edges: Edge[]) => {
  const nodeCount = nodes.length;
  if (!nodeCount) return [];

  const hasAllPositions = nodes.every((node) => node.x != null && node.y != null);
  if (hasAllPositions) {
    return nodes.map((node) => ({ ...node, x: node.x ?? 0, y: node.y ?? 0 }));
  }

  const nodeIndex = new Map<string, number>();
  nodes.forEach((node, index) => nodeIndex.set(node.id, index));

  const posX = new Array<number>(nodeCount);
  const posY = new Array<number>(nodeCount);
  for (let i = 0; i < nodeCount; i++) {
    const node = nodes[i];
    if (node.x != null && node.y != null) {
      posX[i] = node.x;
      posY[i] = node.y;
      continue;
    }
    const initial = getInitialPosition(node.id);
    posX[i] = initial.x;
    posY[i] = initial.y;
  }

  const edgePairs: Array<[number, number]> = [];
  for (const edge of edges) {
    const src = nodeIndex.get(edge.src_id);
    const dst = nodeIndex.get(edge.dst_id);
    if (src == null || dst == null || src === dst) continue;
    edgePairs.push([src, dst]);
  }

  if (!edgePairs.length || nodeCount > MAX_FORCE_NODES) {
    return nodes.map((node, index) => ({ ...node, x: posX[index], y: posY[index] }));
  }

  const dispX = new Array<number>(nodeCount);
  const dispY = new Array<number>(nodeCount);
  const area = (VIEWBOX_WIDTH - PADDING * 2) * (VIEWBOX_HEIGHT - PADDING * 2);
  const k = Math.sqrt(area / nodeCount) * 1.2;
  const iterations =
    nodeCount < 150
      ? 120
      : nodeCount < 300
        ? 90
        : nodeCount < 600
          ? 60
          : nodeCount < 1000
            ? 40
            : 30;
  let temperature = Math.min(VIEWBOX_WIDTH, VIEWBOX_HEIGHT) / 3;

  for (let iter = 0; iter < iterations; iter++) {
    dispX.fill(0);
    dispY.fill(0);

    for (let v = 0; v < nodeCount; v++) {
      for (let u = v + 1; u < nodeCount; u++) {
        const dx = posX[v] - posX[u];
        const dy = posY[v] - posY[u];
        const dist2 = dx * dx + dy * dy + 0.01;
        const dist = Math.sqrt(dist2);
        const force = (k * k) / dist;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        dispX[v] += fx;
        dispY[v] += fy;
        dispX[u] -= fx;
        dispY[u] -= fy;
      }
    }

    for (const [src, dst] of edgePairs) {
      const dx = posX[src] - posX[dst];
      const dy = posY[src] - posY[dst];
      const dist2 = dx * dx + dy * dy + 0.01;
      const dist = Math.sqrt(dist2);
      const force = (dist * dist) / k;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      dispX[src] -= fx;
      dispY[src] -= fy;
      dispX[dst] += fx;
      dispY[dst] += fy;
    }

    for (let i = 0; i < nodeCount; i++) {
      const dx = dispX[i];
      const dy = dispY[i];
      const disp = Math.sqrt(dx * dx + dy * dy) || 1;
      const limited = Math.min(disp, temperature);
      posX[i] = clamp(
        posX[i] + (dx / disp) * limited,
        PADDING,
        VIEWBOX_WIDTH - PADDING,
      );
      posY[i] = clamp(
        posY[i] + (dy / disp) * limited,
        PADDING,
        VIEWBOX_HEIGHT - PADDING,
      );
    }

    temperature *= 0.92;
  }

  return nodes.map((node, index) => ({ ...node, x: posX[index], y: posY[index] }));
};

export default function NetworkGraphViewer({
  nodes,
  edges,
  onNodeClick,
}: {
  nodes: Node[];
  edges: Edge[];
  onNodeClick?: (nodeId: string) => void;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const draggingRef = useRef<{
    id: string;
    offsetX: number;
    offsetY: number;
  } | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [positions, setPositions] = useState<Record<string, { x: number; y: number }>>(
    {},
  );

  const { layoutNodes, layoutEdges } = useMemo(() => {
    if (!nodes.length) {
      return { layoutNodes: [], layoutEdges: [] };
    }
    const nodeIdSet = new Set(nodes.map((node) => node.id));
    const filteredEdges = edges.filter(
      (edge) => nodeIdSet.has(edge.src_id) && nodeIdSet.has(edge.dst_id),
    );
    return { layoutNodes: applyForceLayout(nodes, filteredEdges), layoutEdges: filteredEdges };
  }, [nodes, edges]);

  useEffect(() => {
    setPositions((prev) => {
      const next: Record<string, { x: number; y: number }> = {};
      for (const node of layoutNodes) {
        if (prev[node.id]) {
          next[node.id] = prev[node.id];
        } else if (node.x != null && node.y != null) {
          next[node.id] = { x: node.x, y: node.y };
        }
      }
      return next;
    });
  }, [layoutNodes]);

  const adjacency = useMemo(() => {
    const map = new Map<string, Set<string>>();
    for (const edge of layoutEdges) {
      if (!map.has(edge.src_id)) map.set(edge.src_id, new Set());
      if (!map.has(edge.dst_id)) map.set(edge.dst_id, new Set());
      map.get(edge.src_id)?.add(edge.dst_id);
      map.get(edge.dst_id)?.add(edge.src_id);
    }
    return map;
  }, [layoutEdges]);

  const renderNodes = useMemo(() => {
    return layoutNodes.map((node) => {
      const stored = positions[node.id];
      return {
        ...node,
        x: stored?.x ?? node.x ?? 0,
        y: stored?.y ?? node.y ?? 0,
      };
    });
  }, [layoutNodes, positions]);

  const getSvgPoint = (event: { clientX: number; clientY: number }) => {
    const svg = svgRef.current;
    if (!svg) return { x: 0, y: 0 };
    const rect = svg.getBoundingClientRect();
    const scaleX = VIEWBOX_WIDTH / rect.width;
    const scaleY = VIEWBOX_HEIGHT / rect.height;
    return {
      x: (event.clientX - rect.left) * scaleX,
      y: (event.clientY - rect.top) * scaleY,
    };
  };

  const handlePointerDown = (
    event: ReactPointerEvent<SVGGElement>,
    nodeId: string,
  ) => {
    const node = renderNodes.find((n) => n.id === nodeId);
    if (!node) return;
    event.stopPropagation();
    const point = getSvgPoint(event);
    draggingRef.current = {
      id: nodeId,
      offsetX: point.x - (node.x ?? 0),
      offsetY: point.y - (node.y ?? 0),
    };
    setDraggingId(nodeId);
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handlePointerMove = (event: ReactPointerEvent<SVGGElement>) => {
    if (!draggingRef.current) return;
    const { id, offsetX, offsetY } = draggingRef.current;
    const point = getSvgPoint(event);
    setPositions((prev) => ({
      ...prev,
      [id]: { x: point.x - offsetX, y: point.y - offsetY },
    }));
  };

  const handlePointerUp = (event: ReactPointerEvent<SVGGElement>) => {
    if (!draggingRef.current) return;
    draggingRef.current = null;
    setDraggingId(null);
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // Ignore release errors if capture was lost.
    }
  };

  if (!nodes.length) {
    return (
      <div style={{ padding: "12px", color: "var(--muted)" }}>
        No network data yet.
      </div>
    );
  }

  return (
    <svg
      ref={svgRef}
      width="100%"
      height="100%"
      viewBox={`0 0 ${VIEWBOX_WIDTH} ${VIEWBOX_HEIGHT}`}
      role="img"
      aria-label="Network graph"
      style={{ display: "block", touchAction: "none" }}
    >
      <g>
        {layoutEdges.map((edge, idx) => {
          const source = renderNodes.find((n) => n.id === edge.src_id);
          const target = renderNodes.find((n) => n.id === edge.dst_id);
          if (!source || !target) return null;
          const weight = edge.weight ?? 0.5;
          const isHovered =
            hoveredId != null &&
            (edge.src_id === hoveredId || edge.dst_id === hoveredId);
          const isDimmed = hoveredId != null && !isHovered;
          return (
            <line
              key={`${edge.src_id}-${edge.dst_id}-${idx}`}
              x1={source.x}
              y1={source.y}
              x2={target.x}
              y2={target.y}
              stroke={isHovered ? "var(--text)" : "var(--muted)"}
              strokeWidth={0.8 + weight * 1.6}
              opacity={isDimmed ? 0.2 : 0.7}
            />
          );
        })}
      </g>
      <g>
        {renderNodes.map((node) => {
          const isHovered = hoveredId === node.id;
          const isDragging = draggingId === node.id;
          const isConnected =
            hoveredId != null && adjacency.get(hoveredId)?.has(node.id);
          const isDimmed =
            hoveredId != null && !isHovered && !isConnected && !isDragging;
          const hasImages = Boolean(node.has_images);
          const fill = hasImages ? "var(--accent)" : "var(--surface-muted)";
          const stroke = hasImages ? "var(--text)" : "var(--muted)";
          const activeStroke = isHovered || isDragging ? "var(--text)" : stroke;
          return (
            <g
            key={node.id}
            onPointerDown={(event) => handlePointerDown(event, node.id)}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerCancel={handlePointerUp}
            onClick={() => onNodeClick?.(node.id)}
            onPointerEnter={() => setHoveredId(node.id)}
            onPointerLeave={() => {
              if (draggingRef.current?.id === node.id) return;
              setHoveredId((current) => (current === node.id ? null : current));
            }}
            style={{ cursor: isDragging ? "grabbing" : "grab" }}
          >
            <circle
              cx={node.x}
              cy={node.y}
              r={isHovered || isDragging ? 19 : 16}
              fill={fill}
              stroke={activeStroke}
              strokeWidth={isHovered || isDragging ? 2 : 1}
              opacity={isDimmed ? 0.35 : 1}
            />
            <title>{node.label ?? node.id}</title>
            <text
              x={node.x}
              y={node.y + 30}
              textAnchor="middle"
              fontSize="12"
              fill="var(--text)"
              opacity={isDimmed ? 0.35 : 1}
              fontWeight={isHovered ? 600 : 400}
            >
              {node.label ?? node.id}
            </text>
          </g>
        );
        })}
      </g>
    </svg>
  );
}
