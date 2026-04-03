import { useEffect, useMemo, useRef, useState } from "react";
import Graph from "graphology";
import Sigma from "sigma";
import forceAtlas2 from "graphology-layout-forceatlas2";

type Node = {
  id: string;
  label?: string;
  has_images?: boolean;
  image_url?: string;
  x?: number;
  y?: number;
};

type Edge = {
  source: string;
  target: string;
  weight?: number;
};

function cssVar(name: string, fallback: string) {
  if (typeof document === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

const COLORS = {
  accent: cssVar("--accent", "#3b82f6"),
  surfaceMuted: cssVar("--surface-muted", "#9ca3af"),
  muted: cssVar("--muted", "#9ca3af"),
  text: cssVar("--text", "#111827"),
};

export default function NetworkGraphViewerSigma({
  nodes,
  edges,
  onNodeClick,
}: {
  nodes: Node[];
  edges: Edge[];
  onNodeClick?: (nodeId: string) => void;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<Sigma | null>(null);

  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [neighbors, setNeighbors] = useState<Set<string>>(new Set());

  // 1) Build Graphology graph from props
  const graph = useMemo(() => {
    const g = new Graph({ type: "directed", multi: true });

    // Nodes
    for (const n of nodes) {
      // Sigma expects x/y; if absent, give random-ish initial positions
      const x = n.x ?? (Math.random() - 0.5) * 10;
      const y = n.y ?? (Math.random() - 0.5) * 10;
      const hasImages = Boolean(n.image_url ?? n.has_images);

      g.addNode(n.id, {
        label: n.label ?? n.id,
        x,
        y,
        size: hasImages ? 8 : 6,
        has_images: hasImages,
      });
    }

    // Edges (filter to existing nodes)
    for (const e of edges) {
      if (!g.hasNode(e.source) || !g.hasNode(e.target) || e.source === e.target) continue;
      const w = e.weight ?? 1;
      g.addEdge(e.source, e.target, {
        weight: w,
        size: Math.min(6, 0.6 + 0.9 * w),
      });
    }

    // 2) Layout: if many nodes, do fewer iterations
    const nCount = g.order;
    const settings = forceAtlas2.inferSettings(g);
    const iterations = nCount < 200 ? 250 : nCount < 800 ? 140 : 60;

    // If you later have server-side coords, skip layout when all nodes have x/y.
    forceAtlas2.assign(g, {
      settings: {
        ...settings,
        // these matter most for “hairball” readability:
        gravity: 1,
        scalingRatio: 6,
        strongGravityMode: true,
        slowDown: 2,
        linLogMode: true,
      },
      iterations,
    });

    return g;
  }, [nodes, edges]);

  // 2) Create / destroy Sigma renderer when graph changes
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    // Cleanup old renderer
    if (rendererRef.current) {
      rendererRef.current.kill();
      rendererRef.current = null;
    }

    const renderer = new Sigma(graph, container, {
      // you can tune these later
      renderLabels: true,
      labelRenderedSizeThreshold: 10,
      zIndex: true,
    });

    // --- Interactions ---
    renderer.on("enterNode", ({ node }) => {
      setHoveredNode(node);
      const ns = new Set<string>();
      graph.forEachNeighbor(node, (nbr) => ns.add(nbr));
      setNeighbors(ns);
    });

    renderer.on("leaveNode", () => {
      setHoveredNode(null);
      setNeighbors(new Set());
    });

    renderer.on("clickNode", ({ node }) => {
      onNodeClick?.(node);
    });

    rendererRef.current = renderer;
    return () => {
      renderer.kill();
      rendererRef.current = null;
    };
  }, [graph, onNodeClick]);

  useEffect(() => {
    const renderer = rendererRef.current;
    if (!renderer) return;

    // --- Styling reducer for hover highlighting ---
    renderer.setSetting("nodeReducer", (node, data) => {
      const res: any = { ...data };

      const hasImages = !!data.has_images;
      res.color = hasImages ? COLORS.accent : COLORS.surfaceMuted;
      res.borderColor = COLORS.text;
      res.labelColor = COLORS.text;

      if (hoveredNode) {
        const isHovered = node === hoveredNode;
        const isNeighbor = neighbors.has(node);
        if (!isHovered && !isNeighbor) {
          res.color = COLORS.muted;
          res.opacity = 0.25;
          res.label = ""; // hide labels for non-focus nodes
        } else {
          res.opacity = 1;
          res.size = isHovered ? (data.size ?? 6) * 1.35 : data.size ?? 6;
        }
      }
      return res;
    });

    renderer.setSetting("edgeReducer", (edge, data) => {
      const res: any = { ...data };
      res.color = COLORS.muted;
      res.opacity = 0.6;

      if (hoveredNode) {
        const s = graph.source(edge);
        const t = graph.target(edge);
        const touchesHovered = s === hoveredNode || t === hoveredNode;
        if (!touchesHovered) {
          res.opacity = 0.12;
        } else {
          res.color = COLORS.text;
          res.opacity = 0.9;
        }
      }
      return res;
    });

    renderer.refresh();
  }, [graph, hoveredNode, neighbors]);

  if (!nodes.length) {
    return <div style={{ padding: 12, color: "var(--muted)" }}>No network data yet.</div>;
  }

  return (
    <div
      ref={containerRef}
      style={{
        width: "100%",
        height: "100%",
        borderRadius: 12,
        background: "var(--surface)",
        overflow: "hidden",
      }}
    />
  );
}
