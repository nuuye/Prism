/**
 * Agent Inspector — tiroir droit repliable et redimensionnable horizontalement.
 *
 * Affiche en direct le flux SSE du run actif (pensées, appels d'outils,
 * arguments, durée ms, aperçu résultat, tokens) ainsi que l'historique SQLite.
 */

import { useEffect, useState } from "react";
import {
  Activity,
  Brain,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock,
  Cloud,
  Cpu,
  History,
  Loader2,
  Lock,
  Sparkles,
  Trash2,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import { api } from "../lib/api";
import type {
  AgentRunTrace,
  LiveInspectorRun,
  LiveToolCallItem,
} from "../types/prism";

interface AgentInspectorProps {
  open: boolean;
  onClose: () => void;
  liveRun: LiveInspectorRun | null;
  traces: AgentRunTrace[];
  onRefreshTraces: () => void;
}

const AGENT_LABELS: Record<string, string> = {
  mentor: "Mentor",
  interviewer: "Interviewer",
  daily_ops: "Daily Ops",
  cartographer: "Cartographe",
};

const MIN_WIDTH = 280;
const MAX_WIDTH = 720;
const DEFAULT_WIDTH = 380;
const STORAGE_KEY = "prism-inspector-width";

function formatDuration(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const totalSeconds = Math.round(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
}

export function AgentInspector({
  open,
  onClose,
  liveRun,
  traces,
  onRefreshTraces,
}: AgentInspectorProps) {
  const [tab, setTab] = useState<"live" | "history">("live");
  const [selectedTrace, setSelectedTrace] = useState<AgentRunTrace | null>(null);
  const [thinkingOpen, setThinkingOpen] = useState(false);
  const [confirmClearAll, setConfirmClearAll] = useState(false);
  const [clearingAll, setClearingAll] = useState(false);
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);
  const [isResizing, setIsResizing] = useState(false);
  const [width, setWidth] = useState<number>(() => {
    const saved = Number(window.localStorage.getItem(STORAGE_KEY));
    if (saved >= MIN_WIDTH && saved <= MAX_WIDTH) return saved;
    return DEFAULT_WIDTH;
  });

  useEffect(() => {
    if (!isResizing) return;

    const handleMouseMove = (e: MouseEvent) => {
      const nextWidth = Math.min(
        MAX_WIDTH,
        Math.max(MIN_WIDTH, window.innerWidth - e.clientX)
      );
      setWidth(nextWidth);
    };

    const handleMouseUp = () => {
      setIsResizing(false);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
    };

    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);

    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
    };
  }, [isResizing]);

  useEffect(() => {
    window.localStorage.setItem(STORAGE_KEY, String(width));
  }, [width]);

  const handleDeleteTrace = async (runId: string) => {
    if (deletingRunId) return;
    setDeletingRunId(runId);
    try {
      await api.deleteTrace(runId);
      if (selectedTrace?.run_id === runId) {
        setSelectedTrace(null);
      }
      onRefreshTraces();
    } finally {
      setDeletingRunId(null);
    }
  };

  const handleClearAllTraces = async () => {
    if (clearingAll) return;
    setClearingAll(true);
    try {
      await api.clearTraces();
      setSelectedTrace(null);
      setConfirmClearAll(false);
      onRefreshTraces();
    } finally {
      setClearingAll(false);
    }
  };

  const inspectedRun: LiveInspectorRun | null =
    tab === "live"
      ? liveRun
      : selectedTrace
        ? {
            run_id: selectedTrace.run_id,
            agent_id: selectedTrace.agent_id,
            provider: selectedTrace.provider,
            model: selectedTrace.model,
            is_local: selectedTrace.is_local,
            started_at: selectedTrace.started_at,
            status: selectedTrace.stopped_reason,
            thinking: "",
            tool_calls: selectedTrace.tool_traces.map((t) => ({
              step: t.step,
              call_id: t.call_id,
              tool_name: t.tool_name,
              arguments: t.arguments,
              status: t.ok ? "ok" : "error",
              duration_ms: t.duration_ms,
              preview: t.preview,
              error: t.error,
            })),
            steps: selectedTrace.steps,
            duration_ms: selectedTrace.duration_ms,
            usage: selectedTrace.usage,
          }
        : null;

  return (
    <aside
      style={{ width: open ? width : 0 }}
      aria-hidden={!open}
      className={`relative shrink-0 bg-[var(--bg-sidebar)] h-full overflow-hidden ${
        isResizing ? "transition-none" : "transition-[width,opacity] duration-250 ease-out"
      } ${
        open
          ? "opacity-100 border-l border-[var(--border-subtle)]"
          : "opacity-0 border-l-0 pointer-events-none"
      }`}
    >
      {/* Poignée de redimensionnement horizontal */}
      {open && (
        <div
          onMouseDown={() => setIsResizing(true)}
          onDoubleClick={() => setWidth(DEFAULT_WIDTH)}
          title="Glisser pour redimensionner (double-clic pour réinitialiser)"
          className="absolute inset-y-0 -left-1 w-2.5 cursor-col-resize z-20 flex items-center justify-center group"
        >
          <div
            className={`h-full w-0.5 transition-colors ${
              isResizing
                ? "bg-[var(--accent)]"
                : "bg-transparent group-hover:bg-[var(--accent)]/70"
            }`}
          />
        </div>
      )}

      {/* Conteneur interne à largeur fixe pour glisser sans écraser le texte */}
      <div style={{ width }} className="flex flex-col h-full">

      {/* Header */}
      <div className="h-14 px-4 border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <Activity className="w-4 h-4 text-[var(--accent)] shrink-0" />
          <span className="text-sm font-semibold text-[var(--text-primary)] truncate">
            Agent Inspector
          </span>
          {liveRun?.status === "running" && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--accent-soft)] px-2 py-0.5 text-[10px] font-medium text-[var(--accent-text)] border border-[var(--accent-border)]">
              <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)] animate-pulse" />
              Live
            </span>
          )}
        </div>
        <button
          onClick={onClose}
          className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] transition"
          title="Replier l'Agent Inspector"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

        {/* Onglets avec indicateur glissant */}
        <div className="px-3 pt-2.5 pb-2 border-b border-[var(--border-subtle)] shrink-0">
          <div className="relative grid grid-cols-2 rounded-xl bg-[var(--bg-subtle)]/70 p-0.5 border border-[var(--border-subtle)]">
            <span
              aria-hidden="true"
              className={`pointer-events-none absolute top-0.5 bottom-0.5 left-0.5 w-[calc(50%-2px)] rounded-[10px] bg-[var(--bg-surface)] border border-[var(--accent-border)] shadow-xs transition-transform duration-200 ease-out ${
                tab === "history" ? "translate-x-full" : "translate-x-0"
              }`}
            />
            <button
              onClick={() => setTab("live")}
              className={`relative z-10 flex items-center justify-center gap-1.5 rounded-[10px] py-1.5 text-xs font-medium transition-colors duration-200 ${
                tab === "live"
                  ? "text-[var(--accent-text)]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              En direct
            </button>
            <button
              onClick={() => {
                setTab("history");
                onRefreshTraces();
              }}
              className={`relative z-10 flex items-center justify-center gap-1.5 rounded-[10px] py-1.5 text-xs font-medium transition-colors duration-200 ${
                tab === "history"
                  ? "text-[var(--accent-text)]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <History className="w-3.5 h-3.5" />
              Historique ({traces.length})
            </button>
          </div>
        </div>

        {/* Contenu avec transition douce entre onglets */}
        <div key={tab} className="flex-1 overflow-y-auto p-3.5 space-y-3.5 animate-tab-in">
        {tab === "history" && (
          <div className="space-y-2">
            {traces.length > 0 && (
              <div className="flex items-center justify-between gap-2 pb-1">
                <span className="text-[11px] font-medium text-[var(--text-muted)]">
                  {traces.length} trace(s) enregistrée(s)
                </span>
                {confirmClearAll ? (
                  <div className="flex items-center gap-1">
                    <span className="text-[10px] font-medium text-rose-700 dark:text-rose-300">
                      Tout vider ?
                    </span>
                    <button
                      onClick={() => void handleClearAllTraces()}
                      disabled={clearingAll}
                      className="inline-flex items-center gap-0.5 rounded-md bg-rose-600 hover:bg-rose-500 px-2 py-0.5 text-[10px] font-medium text-white transition disabled:opacity-50"
                    >
                      {clearingAll ? (
                        <Loader2 className="w-2.5 h-2.5 animate-spin" />
                      ) : (
                        <Check className="w-2.5 h-2.5" />
                      )}
                      Oui
                    </button>
                    <button
                      onClick={() => setConfirmClearAll(false)}
                      className="p-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      title="Annuler"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={() => setConfirmClearAll(true)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-rose-500/40 hover:text-rose-600 dark:hover:text-rose-400 px-2 py-1 text-[11px] text-[var(--text-secondary)] transition"
                  >
                    <Trash2 className="w-3 h-3" />
                    Tout vider
                  </button>
                )}
              </div>
            )}

            {traces.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)] text-center py-6">
                Aucune trace enregistrée pour l&apos;instant.
              </p>
            ) : (
              traces.map((t) => {
                const active = selectedTrace?.run_id === t.run_id;
                const isDeleting = deletingRunId === t.run_id;
                return (
                  <div
                    key={t.run_id}
                    className={`group flex items-center gap-1 rounded-xl border pr-1.5 transition ${
                      active
                        ? "border-[var(--accent-border)] bg-[var(--accent-soft)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <button
                      onClick={() => setSelectedTrace(t)}
                      className="flex-1 min-w-0 text-left px-3 py-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-[var(--text-primary)]">
                          {AGENT_LABELS[t.agent_id] ?? t.agent_id}
                        </span>
                        <span
                          title={`${t.duration_ms} ms`}
                          className="text-[11px] font-mono text-[var(--text-muted)]"
                        >
                          {formatDuration(t.duration_ms)}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                        <span className="truncate font-mono">
                          {t.provider}:{t.model}
                        </span>
                        <span>{t.tool_traces.length} outil(s)</span>
                      </div>
                    </button>

                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteTrace(t.run_id);
                      }}
                      disabled={isDeleting}
                      title="Supprimer cette trace"
                      className={`p-1.5 rounded-lg text-[var(--text-muted)] hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 transition shrink-0 ${
                        active
                          ? "opacity-80 hover:opacity-100"
                          : "opacity-0 group-hover:opacity-100 focus:opacity-100"
                      }`}
                    >
                      {isDeleting ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="w-3.5 h-3.5" />
                      )}
                    </button>
                  </div>
                );
              })
            )}
          </div>
        )}

        {!inspectedRun ? (
          tab === "live" && (
            <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)]/60 p-6 text-center space-y-2 mt-4">
              <Cpu className="w-7 h-7 text-[var(--text-muted)] mx-auto" />
              <p className="text-xs font-medium text-[var(--text-primary)]">
                En attente d'une exécution
              </p>
              <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                Envoie un message au Mentor pour inspecter chaque appel d'outil et sa
                latence en temps réel.
              </p>
            </div>
          )
        ) : (
          <div className="space-y-3">
            {/* Résumé du run */}
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center rounded-lg bg-[var(--accent-soft)] px-2 py-0.5 text-xs font-semibold text-[var(--accent-text)] border border-[var(--accent-border)]">
                  {AGENT_LABELS[inspectedRun.agent_id] ?? inspectedRun.agent_id}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium border ${
                    inspectedRun.is_local
                      ? "bg-emerald-600/12 text-emerald-800 dark:text-emerald-300 border-emerald-600/30"
                      : "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-subtle)]"
                  }`}
                >
                  {inspectedRun.is_local ? (
                    <Lock className="w-3 h-3" />
                  ) : (
                    <Cloud className="w-3 h-3" />
                  )}
                  {inspectedRun.is_local ? "Local" : "Cloud"}
                </span>
              </div>

              <div className="font-mono text-[11px] text-[var(--text-secondary)] truncate">
                {inspectedRun.provider}:{inspectedRun.model}
              </div>

              <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)] pt-1.5 border-t border-[var(--border-subtle)]">
                <span
                  title={
                    inspectedRun.status === "running"
                      ? undefined
                      : `${inspectedRun.duration_ms} ms`
                  }
                  className="inline-flex items-center gap-1"
                >
                  <Clock className="w-3 h-3" />
                  {inspectedRun.status === "running"
                    ? "En cours…"
                    : formatDuration(inspectedRun.duration_ms)}
                </span>
                <span>{inspectedRun.steps} étape(s)</span>
                <span className="font-mono">{inspectedRun.usage.total_tokens} tok</span>
              </div>
            </div>

            {inspectedRun.error_message && (
              <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-2.5 text-xs text-rose-700 dark:text-rose-200">
                {inspectedRun.error_message}
              </div>
            )}

            {/* Pensée interne avec dépliage fluide */}
            {inspectedRun.thinking && (
              <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/60 overflow-hidden">
                <button
                  onClick={() => setThinkingOpen((o) => !o)}
                  className="w-full px-3 py-2 flex items-center justify-between text-xs font-medium text-[var(--accent-text)] hover:bg-[var(--accent-soft)]/80 transition-colors"
                >
                  <span className="flex items-center gap-1.5">
                    <Brain className="w-3.5 h-3.5 text-[var(--accent)]" />
                    Raisonnement ({inspectedRun.thinking.length} car.)
                  </span>
                  <ChevronRight
                    className={`w-3.5 h-3.5 transition-transform duration-200 ease-out ${
                      thinkingOpen ? "rotate-90" : "rotate-0"
                    }`}
                  />
                </button>
                <div
                  className={`grid transition-[grid-template-rows,opacity] duration-200 ease-out ${
                    thinkingOpen
                      ? "grid-rows-[1fr] opacity-100"
                      : "grid-rows-[0fr] opacity-0"
                  }`}
                >
                  <div className="overflow-hidden">
                    <pre className="px-3 pb-3 text-[11px] font-mono text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed max-h-56 overflow-y-auto border-t border-[var(--accent-border)] pt-2">
                      {inspectedRun.thinking}
                    </pre>
                  </div>
                </div>
              </div>
            )}

            {/* Timeline des outils */}
            <div className="space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] flex items-center gap-1.5">
                <Wrench className="w-3 h-3" />
                Appels d'outils ({inspectedRun.tool_calls.length})
              </div>

              {inspectedRun.tool_calls.length === 0 ? (
                <p className="text-xs text-[var(--text-muted)] italic px-1">
                  Aucun outil appelé sur ce tour.
                </p>
              ) : (
                <div className="space-y-2">
                  {inspectedRun.tool_calls.map((tc) => (
                    <ToolCallRow key={tc.call_id} item={tc} />
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      </div>
    </aside>
  );
}

function ToolCallRow({ item }: { item: LiveToolCallItem }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
      <button
        onClick={() => setExpanded((e) => !e)}
        className="w-full px-3 py-2 flex items-center justify-between gap-2 text-left hover:bg-[var(--bg-subtle)]/60 transition"
      >
        <div className="flex items-center gap-2 min-w-0">
          {item.status === "running" ? (
            <Loader2 className="w-3.5 h-3.5 text-[var(--accent)] animate-spin shrink-0" />
          ) : item.status === "ok" ? (
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
          ) : (
            <XCircle className="w-3.5 h-3.5 text-rose-500 shrink-0" />
          )}
          <span className="font-mono text-xs text-[var(--text-primary)] truncate">
            {item.tool_name}
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {item.duration_ms !== undefined && (
            <span
              title={`${item.duration_ms} ms`}
              className="font-mono text-[10px] text-[var(--text-muted)]"
            >
              {formatDuration(item.duration_ms)}
            </span>
          )}
          <ChevronRight
            className={`w-3.5 h-3.5 text-[var(--text-muted)] transition-transform duration-200 ease-out ${
              expanded ? "rotate-90" : "rotate-0"
            }`}
          />
        </div>
      </button>

      <div
        className={`grid transition-[grid-template-rows,opacity] duration-200 ease-out ${
          expanded ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"
        }`}
      >
        <div className="overflow-hidden">
          <div className="px-3 pb-3 pt-2 border-t border-[var(--border-subtle)] space-y-2 text-[11px]">
            <div>
              <div className="text-[var(--text-muted)] font-medium mb-1">Arguments :</div>
              <pre className="rounded-lg bg-[var(--bg-code)] border border-[var(--border-subtle)] p-2 font-mono text-[var(--text-primary)] overflow-x-auto max-h-36">
                {JSON.stringify(item.arguments, null, 2)}
              </pre>
            </div>
            {item.error && (
              <div className="text-rose-700 dark:text-rose-200 bg-rose-500/10 border border-rose-500/30 rounded-lg p-2 font-mono">
                {item.error}
              </div>
            )}
            {item.preview && (
              <div>
                <div className="text-[var(--text-muted)] font-medium mb-1">
                  Aperçu résultat :
                </div>
                <div className="rounded-lg bg-[var(--bg-code)] border border-[var(--border-subtle)] p-2 font-mono text-[var(--text-secondary)] break-words max-h-36 overflow-y-auto">
                  {item.preview}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
