/**
 * VisualDiagramCard — rendu natif et interactif des schémas émis par `render_diagram`.
 *
 * Supporte 3 formats pédagogiques dans le thème Beige/Orange + Night Mode :
 * 1. `flow`       : graphe React Flow + auto-layout Dagre (zoom, pan, clic détail, plein écran)
 * 2. `steps`      : pipeline numéroté cliquable
 * 3. `comparison` : cartes comparatives côte à côte
 * + Export PNG en 1 clic (`html-to-image`).
 */

import { useMemo, useRef, useState } from "react";
import dagre from "@dagrejs/dagre";
import { toPng } from "html-to-image";
import {
  Background,
  BackgroundVariant,
  BaseEdge,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  getNodesBounds,
  getSmoothStepPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ArrowLeftRight,
  ArrowRight,
  ArrowUpDown,
  Check,
  ChevronRight,
  Columns3,
  Download,
  GitBranch,
  Info,
  LayoutGrid,
  ListOrdered,
  Loader2,
  Maximize2,
  X,
} from "lucide-react";
import type {
  DiagramNodeSpec,
  DiagramSpec,
  DiagramTone,
} from "../types/prism";

interface VisualDiagramCardProps {
  diagram: DiagramSpec;
}

const NODE_WIDTH = 224;
const NODE_HEIGHT = 86;

const TONE_STYLES: Record<
  DiagramTone,
  { card: string; badge: string; dot: string }
> = {
  neutral: {
    card: "bg-white dark:bg-[#24201B] border-[#D3C5B0] dark:border-[#493F36] text-[var(--text-primary)]",
    badge:
      "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-subtle)]",
    dot: "bg-[var(--text-muted)]",
  },
  accent: {
    card: "bg-[#FCECE1] dark:bg-[#3A2418] border-[#D96826] dark:border-[#EA7A36] text-[var(--text-primary)]",
    badge:
      "bg-[var(--accent-soft)] text-[var(--accent-text)] border-[var(--accent-border)]",
    dot: "bg-[var(--accent)]",
  },
  info: {
    card: "bg-[#EEF7FC] dark:bg-[#172834] border-[#38BDF8] dark:border-[#38BDF8]/70 text-[var(--text-primary)]",
    badge:
      "bg-sky-500/12 text-sky-800 dark:text-sky-300 border-sky-500/30",
    dot: "bg-sky-500",
  },
  success: {
    card: "bg-[#ECF8F2] dark:bg-[#152B23] border-[#10B981] dark:border-[#34D399]/70 text-[var(--text-primary)]",
    badge:
      "bg-emerald-600/12 text-emerald-800 dark:text-emerald-300 border-emerald-600/30",
    dot: "bg-emerald-500",
  },
  warning: {
    card: "bg-[#FEF7E6] dark:bg-[#312512] border-[#F59E0B] dark:border-[#FBBF24]/70 text-[var(--text-primary)]",
    badge:
      "bg-amber-500/12 text-amber-800 dark:text-amber-300 border-amber-500/30",
    dot: "bg-amber-500",
  },
};

type FlowLayoutMode = "compact" | "LR" | "TB";

type PrismNodeData = {
  label: string;
  subtitle?: string;
  detail?: string;
  tone: DiagramTone;
  selected?: boolean;
};

type PrismFlowNodeType = Node<PrismNodeData, "prismNode">;

function PrismFlowNode({ data }: NodeProps<PrismFlowNodeType>) {
  const toneStyle = TONE_STYLES[data.tone] ?? TONE_STYLES.neutral;
  const handleClass = "!w-2 !h-2 !bg-[var(--accent)] !border-[var(--bg-surface)] !opacity-85";

  return (
    <div
      className={`w-[224px] rounded-xl border-2 px-3.5 py-2.5 shadow-sm transition cursor-pointer ${
        toneStyle.card
      } ${data.selected ? "ring-2 ring-[var(--accent)] ring-offset-2 ring-offset-[var(--bg-app)]" : "hover:brightness-98"}`}
    >
      {/* 4 côtés (source + target) pour router proprement les virages en serpentin et les boucles */}
      <Handle id="t-top" type="target" position={Position.Top} className={handleClass} />
      <Handle id="s-top" type="source" position={Position.Top} className={handleClass} />
      <Handle id="t-right" type="target" position={Position.Right} className={handleClass} />
      <Handle id="s-right" type="source" position={Position.Right} className={handleClass} />
      <Handle id="t-bottom" type="target" position={Position.Bottom} className={handleClass} />
      <Handle id="s-bottom" type="source" position={Position.Bottom} className={handleClass} />
      <Handle id="t-left" type="target" position={Position.Left} className={handleClass} />
      <Handle id="s-left" type="source" position={Position.Left} className={handleClass} />

      <div className="flex items-start justify-between gap-1.5">
        <div className="min-w-0">
          <div className="text-xs font-semibold leading-snug text-[var(--text-primary)]">
            {data.label}
          </div>
          {data.subtitle && (
            <div className="text-[10px] text-[var(--text-secondary)] mt-0.5 leading-snug">
              {data.subtitle}
            </div>
          )}
        </div>
        {data.detail && (
          <Info className="w-3.5 h-3.5 text-[var(--accent)] shrink-0 mt-0.5 opacity-80" />
        )}
      </div>
    </div>
  );
}

function PrismFlowEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  label,
  style,
  markerEnd,
}: EdgeProps) {
  const [edgePath, labelX, labelY] = getSmoothStepPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
    borderRadius: 12,
    offset: 28,
  });

  return (
    <>
      <BaseEdge id={id} path={edgePath} style={style} markerEnd={markerEnd} />
      {label && (
        <EdgeLabelRenderer>
          <div
            style={{
              position: "absolute",
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              pointerEvents: "none",
              zIndex: 20,
            }}
            className="max-w-[136px] rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 text-[10px] font-medium leading-tight text-center text-[var(--text-primary)] shadow-xs whitespace-normal break-words"
          >
            {String(label)}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const NODE_TYPES = { prismNode: PrismFlowNode };
const EDGE_TYPES = { prismEdge: PrismFlowEdge };

function pickBestHandles(
  src: { x: number; y: number },
  tgt: { x: number; y: number },
  forcedMode?: "LR" | "TB"
): { sourceHandle: string; targetHandle: string } {
  if (forcedMode === "LR") {
    return src.x <= tgt.x
      ? { sourceHandle: "s-right", targetHandle: "t-left" }
      : { sourceHandle: "s-top", targetHandle: "t-top" };
  }
  if (forcedMode === "TB") {
    return src.y <= tgt.y
      ? { sourceHandle: "s-bottom", targetHandle: "t-top" }
      : { sourceHandle: "s-right", targetHandle: "t-right" };
  }

  const dx = tgt.x - src.x;
  const dy = tgt.y - src.y;

  // Même ligne horizontale
  if (Math.abs(dy) < 40) {
    return dx >= 0
      ? { sourceHandle: "s-right", targetHandle: "t-left" }
      : { sourceHandle: "s-left", targetHandle: "t-right" };
  }
  // Même colonne verticale
  if (Math.abs(dx) < 60) {
    return dy >= 0
      ? { sourceHandle: "s-bottom", targetHandle: "t-top" }
      : { sourceHandle: "s-top", targetHandle: "t-bottom" };
  }
  // Diagonale / retour de boucle
  if (dy > 0) {
    return { sourceHandle: "s-bottom", targetHandle: "t-top" };
  }
  // Remontée (boucle de retour vers un nœud plus haut)
  return dx >= 0
    ? { sourceHandle: "s-right", targetHandle: "t-bottom" }
    : { sourceHandle: "s-left", targetHandle: "t-bottom" };
}

function topologicalOrder(
  rawNodes: DiagramNodeSpec[],
  rawEdges: Array<{ source: string; target: string }>
): DiagramNodeSpec[] {
  const byId = new Map(rawNodes.map((n) => [n.id, n]));
  const inDegree = new Map<string, number>(rawNodes.map((n) => [n.id, 0]));
  const adj = new Map<string, string[]>(rawNodes.map((n) => [n.id, []]));

  // Construire le graphe en ignorant les arêtes arrière évidentes (source après target dans l'ordre déclaré)
  const declIndex = new Map(rawNodes.map((n, i) => [n.id, i]));
  for (const e of rawEdges) {
    if (!byId.has(e.source) || !byId.has(e.target) || e.source === e.target) continue;
    if ((declIndex.get(e.source) ?? 0) < (declIndex.get(e.target) ?? 0)) {
      adj.get(e.source)?.push(e.target);
      inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
    }
  }

  const queue: string[] = rawNodes
    .filter((n) => (inDegree.get(n.id) ?? 0) === 0)
    .map((n) => n.id);
  const ordered: DiagramNodeSpec[] = [];
  const visited = new Set<string>();

  while (queue.length > 0) {
    const id = queue.shift()!;
    if (visited.has(id)) continue;
    visited.add(id);
    const spec = byId.get(id);
    if (spec) ordered.push(spec);
    for (const next of adj.get(id) ?? []) {
      const deg = (inDegree.get(next) ?? 1) - 1;
      inDegree.set(next, deg);
      if (deg <= 0) queue.push(next);
    }
  }

  for (const n of rawNodes) {
    if (!visited.has(n.id)) ordered.push(n);
  }
  return ordered;
}

function buildFlowLayout(
  diagram: DiagramSpec,
  selectedNodeId: string | null,
  mode: FlowLayoutMode
): { nodes: PrismFlowNodeType[]; edges: Edge[] } {
  const rawNodes = diagram.nodes ?? [];
  const rawEdges = diagram.edges ?? [];
  const positions = new Map<string, { x: number; y: number }>();

  if (mode === "compact") {
    // Disposition en serpentin / boucle compacte (3 colonnes par ligne en S)
    const ordered = topologicalOrder(rawNodes, rawEdges);
    const cols = ordered.length <= 4 ? 2 : 3;
    const colPitch = NODE_WIDTH + 165;
    const rowPitch = NODE_HEIGHT + 112;

    ordered.forEach((node, index) => {
      const row = Math.floor(index / cols);
      const posInRow = index % cols;
      // Lignes paires : gauche -> droite ; lignes impaires : droite -> gauche (serpentin)
      const col = row % 2 === 0 ? posInRow : cols - 1 - posInRow;
      positions.set(node.id, {
        x: col * colPitch,
        y: row * rowPitch,
      });
    });
  } else {
    const g = new dagre.graphlib.Graph();
    g.setDefaultEdgeLabel(() => ({}));
    g.setGraph({
      rankdir: mode,
      nodesep: mode === "LR" ? 64 : 72,
      ranksep: mode === "LR" ? 176 : 112,
      marginx: 36,
      marginy: 36,
    });

    for (const n of rawNodes) {
      g.setNode(n.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
    }
    for (const e of rawEdges) {
      g.setEdge(e.source, e.target);
    }
    dagre.layout(g);

    for (const n of rawNodes) {
      const pos = g.node(n.id);
      positions.set(n.id, {
        x: (pos?.x ?? 0) - NODE_WIDTH / 2,
        y: (pos?.y ?? 0) - NODE_HEIGHT / 2,
      });
    }
  }

  const nodes: PrismFlowNodeType[] = rawNodes.map((n) => ({
    id: n.id,
    type: "prismNode",
    position: positions.get(n.id) ?? { x: 0, y: 0 },
    data: {
      label: n.label,
      subtitle: n.subtitle,
      detail: n.detail,
      tone: n.tone ?? "neutral",
      selected: n.id === selectedNodeId,
    },
  }));

  const forcedDir = mode === "compact" ? undefined : mode;
  const edges: Edge[] = rawEdges.map((e, idx) => {
    const srcPos = positions.get(e.source) ?? { x: 0, y: 0 };
    const tgtPos = positions.get(e.target) ?? { x: 0, y: 0 };
    const { sourceHandle, targetHandle } = pickBestHandles(srcPos, tgtPos, forcedDir);

    return {
      id: `e_${e.source}_${e.target}_${idx}`,
      source: e.source,
      target: e.target,
      sourceHandle,
      targetHandle,
      label: e.label || undefined,
      type: "prismEdge",
      animated: Boolean(e.animated),
      style: {
        stroke: "var(--accent)",
        strokeWidth: 1.85,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: "var(--accent)",
        width: 16,
        height: 16,
      },
    };
  });

  return { nodes, edges };
}

export function VisualDiagramCard({ diagram }: VisualDiagramCardProps) {
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportedOk, setExportedOk] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [expandedStepIdx, setExpandedStepIdx] = useState<number | null>(0);
  const [layoutMode, setLayoutMode] = useState<FlowLayoutMode>(() =>
    (diagram.nodes?.length ?? 0) >= 5 ? "compact" : diagram.direction === "TB" ? "TB" : "LR"
  );
  const exportRef = useRef<HTMLDivElement | null>(null);

  const cycleLayoutMode = () => {
    setLayoutMode((m) => (m === "compact" ? "LR" : m === "LR" ? "TB" : "compact"));
  };

  const typeMeta =
    diagram.diagram_type === "flow"
      ? { label: "Schéma interactif", icon: GitBranch }
      : diagram.diagram_type === "steps"
        ? { label: "Pipeline", icon: ListOrdered }
        : { label: "Comparatif", icon: Columns3 };

  const TypeIcon = typeMeta.icon;

  const selectedNodeSpec: DiagramNodeSpec | null = useMemo(() => {
    if (!selectedNodeId || !diagram.nodes) return null;
    return diagram.nodes.find((n) => n.id === selectedNodeId) ?? null;
  }, [diagram.nodes, selectedNodeId]);

  const flowLayout = useMemo(() => {
    if (diagram.diagram_type !== "flow") return { nodes: [], edges: [] };
    return buildFlowLayout(diagram, selectedNodeId, layoutMode);
  }, [diagram, selectedNodeId, layoutMode]);

  const handleExportPng = async () => {
    if (!exportRef.current || exporting) return;
    setExporting(true);
    try {
      const bg =
        getComputedStyle(document.documentElement)
          .getPropertyValue("--bg-app")
          .trim() || "#f8f4ec";

      let dataUrl: string;

      if (diagram.diagram_type === "flow" && flowLayout.nodes.length > 0) {
        const viewportEl = exportRef.current.querySelector(
          ".react-flow__viewport"
        ) as HTMLElement | null;
        if (!viewportEl) {
          throw new Error("Viewport React Flow introuvable.");
        }

        // Export à taille réelle 1:1 (x2 Retina) pour une lisibilité parfaite
        const nodesWithMeasured = flowLayout.nodes.map((n) => ({
          ...n,
          measured: { width: NODE_WIDTH, height: NODE_HEIGHT },
        }));
        const bounds = getNodesBounds(nodesWithMeasured);
        const padding = 80;
        const imageWidth = Math.ceil(bounds.width + padding * 2);
        const imageHeight = Math.ceil(bounds.height + padding * 2);
        const offsetX = -bounds.x + padding;
        const offsetY = -bounds.y + padding;

        dataUrl = await toPng(viewportEl, {
          backgroundColor: bg,
          width: imageWidth,
          height: imageHeight,
          pixelRatio: 2,
          skipFonts: true,
          cacheBust: true,
          style: {
            width: `${imageWidth}px`,
            height: `${imageHeight}px`,
            transform: `translate(${offsetX}px, ${offsetY}px) scale(1)`,
          },
        });
      } else {
        dataUrl = await toPng(exportRef.current, {
          cacheBust: true,
          pixelRatio: 2,
          skipFonts: true,
          backgroundColor: bg,
          filter: (node) => {
            if (node instanceof HTMLElement && node.dataset.exportIgnore === "true") {
              return false;
            }
            return true;
          },
        });
      }

      const slug = diagram.title
        .toLowerCase()
        .replace(/[^a-z0-9]+/gi, "-")
        .replace(/^-|-$/g, "")
        .slice(0, 48);
      const link = document.createElement("a");
      link.download = `${slug || "prism-schema"}.png`;
      link.href = dataUrl;
      link.click();
      setExportedOk(true);
      window.setTimeout(() => setExportedOk(false), 1800);
    } catch {
      // ignore export error cleanly
    } finally {
      setExporting(false);
    }
  };

  const renderBody = (isModal: boolean) => {
    if (diagram.diagram_type === "flow") {
      return (
        <div className="space-y-2.5">
          <div
            className={`w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] overflow-hidden ${
              isModal ? "h-[72vh]" : layoutMode === "LR" ? "h-[360px]" : "h-[460px]"
            }`}
          >
            <ReactFlow
              key={`${layoutMode}_${isModal ? "modal" : "inline"}`}
              nodes={flowLayout.nodes}
              edges={flowLayout.edges}
              nodeTypes={NODE_TYPES}
              edgeTypes={EDGE_TYPES}
              fitView
              fitViewOptions={{ padding: 0.14, minZoom: 0.4, maxZoom: 1.05 }}
              minZoom={0.25}
              maxZoom={1.8}
              style={{ background: "var(--bg-app)" }}
              proOptions={{ hideAttribution: true }}
              onNodeClick={(_evt, node) =>
                setSelectedNodeId((cur) => (cur === node.id ? null : node.id))
              }
              onPaneClick={() => setSelectedNodeId(null)}
            >
              <Background
                variant={BackgroundVariant.Dots}
                gap={20}
                size={1.2}
                bgColor="var(--bg-app)"
                color="var(--border-strong)"
              />
            </ReactFlow>
          </div>

          {selectedNodeSpec ? (
            <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/60 px-3.5 py-2.5 text-xs flex items-start justify-between gap-3 animate-tab-in">
              <div className="space-y-1 min-w-0">
                <div className="font-semibold text-[var(--accent-text)] flex items-center gap-1.5">
                  <Info className="w-3.5 h-3.5 shrink-0" />
                  <span>{selectedNodeSpec.label}</span>
                  {selectedNodeSpec.subtitle && (
                    <span className="font-normal text-[var(--text-secondary)]">
                      — {selectedNodeSpec.subtitle}
                    </span>
                  )}
                </div>
                <p className="text-[var(--text-primary)] leading-relaxed">
                  {selectedNodeSpec.detail ||
                    "Aucun détail supplémentaire pour ce bloc."}
                </p>
              </div>
              <button
                onClick={() => setSelectedNodeId(null)}
                className="p-1 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                title="Fermer le détail"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          ) : (
            <p
              data-export-ignore="true"
              className="text-[11px] text-[var(--text-muted)]"
            >
              Astuce : clique sur un bloc pour lire son explication détaillée, ou zoome /
              déplace le schéma.
            </p>
          )}
        </div>
      );
    }

    if (diagram.diagram_type === "steps") {
      const steps = diagram.steps ?? [];
      return (
        <div className="space-y-2">
          {steps.map((step, idx) => {
            const toneStyle = TONE_STYLES[step.tone ?? "neutral"] ?? TONE_STYLES.neutral;
            const isOpen = expandedStepIdx === idx;
            return (
              <div key={`${step.title}-${idx}`} className="relative">
                <div
                  className={`rounded-xl border transition overflow-hidden ${toneStyle.card}`}
                >
                  <button
                    onClick={() => setExpandedStepIdx(isOpen ? null : idx)}
                    className="w-full px-3.5 py-2.5 flex items-start justify-between gap-3 text-left"
                  >
                    <div className="flex items-start gap-2.5 min-w-0">
                      <span className="mt-0.5 h-5 w-5 rounded-full bg-[var(--accent)] text-white text-[11px] font-semibold flex items-center justify-center shrink-0">
                        {idx + 1}
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-semibold text-[var(--text-primary)]">
                            {step.title}
                          </span>
                          {step.badge && (
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium border ${toneStyle.badge}`}
                            >
                              {step.badge}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-[var(--text-secondary)] mt-0.5 leading-snug">
                          {step.summary}
                        </p>
                      </div>
                    </div>
                    {step.detail && (
                      <ChevronRight
                        className={`w-4 h-4 text-[var(--text-muted)] shrink-0 mt-1 transition-transform duration-200 ${
                          isOpen ? "rotate-90" : "rotate-0"
                        }`}
                      />
                    )}
                  </button>

                  {step.detail && (
                    <div
                      className={`grid transition-[grid-template-rows,opacity] duration-200 ease-out ${
                        isOpen
                          ? "grid-rows-[1fr] opacity-100"
                          : "grid-rows-[0fr] opacity-0"
                      }`}
                    >
                      <div className="overflow-hidden">
                        <div className="px-4 pb-3 pt-2 border-t border-[var(--border-subtle)] text-xs text-[var(--text-primary)] leading-relaxed bg-[var(--bg-app)]/60">
                          {step.detail}
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                {idx < steps.length - 1 && (
                  <div className="flex justify-center py-0.5 text-[var(--accent)]/70">
                    <ArrowRight className="w-3.5 h-3.5 rotate-90" />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      );
    }

    // Mode `comparison`
    const columns = diagram.columns ?? [];
    return (
      <div
        className={`grid gap-3 ${
          columns.length === 2
            ? "grid-cols-1 md:grid-cols-2"
            : columns.length === 3
              ? "grid-cols-1 md:grid-cols-3"
              : "grid-cols-1 md:grid-cols-2 xl:grid-cols-4"
        }`}
      >
        {columns.map((col, idx) => {
          const toneStyle = TONE_STYLES[col.tone ?? "neutral"] ?? TONE_STYLES.neutral;
          return (
            <div
              key={`${col.title}-${idx}`}
              className={`rounded-xl border p-3.5 flex flex-col justify-between gap-3 ${toneStyle.card}`}
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <h4 className="text-xs font-semibold text-[var(--text-primary)] leading-snug">
                    {col.title}
                  </h4>
                  {col.badge && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium border shrink-0 ${toneStyle.badge}`}
                    >
                      {col.badge}
                    </span>
                  )}
                </div>

                <ul className="space-y-1.5 text-xs text-[var(--text-secondary)]">
                  {col.points.map((pt, pIdx) => (
                    <li key={pIdx} className="flex items-start gap-2 leading-snug">
                      <span
                        className={`mt-1.5 h-1.5 w-1.5 rounded-full shrink-0 ${toneStyle.dot}`}
                      />
                      <span>{pt}</span>
                    </li>
                  ))}
                </ul>
              </div>

              {col.footer && (
                <div className="pt-2 border-t border-[var(--border-subtle)] text-[11px] font-medium text-[var(--text-primary)]">
                  {col.footer}
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  const cardShell = (isModal: boolean) => (
    <div
      ref={isModal ? undefined : exportRef}
      className={`rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-4 space-y-3 ${
        isModal ? "w-full max-w-6xl shadow-2xl" : "my-3"
      }`}
    >
      {/* En-tête */}
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-0.5 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] px-2 py-0.5 text-[10px] font-semibold text-[var(--accent-text)]">
              <TypeIcon className="w-3 h-3" />
              {typeMeta.label}
            </span>
            <h3 className="text-sm font-semibold text-[var(--text-primary)] truncate">
              {diagram.title}
            </h3>
          </div>
          {diagram.subtitle && (
            <p className="text-xs text-[var(--text-secondary)]">{diagram.subtitle}</p>
          )}
        </div>

        <div
          data-export-ignore="true"
          className="flex items-center gap-1.5 shrink-0"
        >
          {diagram.diagram_type === "flow" && (
            <button
              onClick={cycleLayoutMode}
              title="Changer la disposition (Compact / Horizontal / Vertical)"
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] px-2 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition"
            >
              {layoutMode === "compact" ? (
                <LayoutGrid className="w-3 h-3 text-[var(--accent)]" />
              ) : layoutMode === "LR" ? (
                <ArrowLeftRight className="w-3 h-3" />
              ) : (
                <ArrowUpDown className="w-3 h-3" />
              )}
              <span>
                {layoutMode === "compact"
                  ? "Compact"
                  : layoutMode === "LR"
                    ? "Horizontal"
                    : "Vertical"}
              </span>
            </button>
          )}

          {!isModal && (
            <button
              onClick={() => void handleExportPng()}
              disabled={exporting}
              title="Télécharger le schéma en PNG"
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] px-2 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition disabled:opacity-50"
            >
              {exporting ? (
                <Loader2 className="w-3 h-3 animate-spin" />
              ) : exportedOk ? (
                <Check className="w-3 h-3 text-emerald-600 dark:text-emerald-400" />
              ) : (
                <Download className="w-3 h-3" />
              )}
              <span>{exportedOk ? "Exporté" : "PNG"}</span>
            </button>
          )}

          {isModal ? (
            <button
              onClick={() => setFullscreen(false)}
              className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition"
              title="Fermer le plein écran"
            >
              <X className="w-4 h-4" />
            </button>
          ) : (
            <button
              onClick={() => setFullscreen(true)}
              className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition"
              title="Agrandir en plein écran"
            >
              <Maximize2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {renderBody(isModal)}
    </div>
  );

  return (
    <>
      {cardShell(false)}
      {fullscreen && (
        <div
          onClick={() => setFullscreen(false)}
          className="fixed inset-0 z-50 bg-black/55 backdrop-blur-xs flex items-center justify-center p-5 animate-tab-in"
        >
          <div onClick={(e) => e.stopPropagation()} className="w-full max-w-6xl">
            {cardShell(true)}
          </div>
        </div>
      )}
    </>
  );
}
