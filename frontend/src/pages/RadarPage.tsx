/**
 * Page dédiée — Radar IA & Recommandations
 *
 * Affiche la progression sur la taxonomie IA, les 3 prochaines notions
 * recommandées et la matrice de compétences filtrable.
 * Un clic sur « Explorer avec le Mentor » bascule sur la page Mentor IA.
 */

import { useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Check,
  Compass,
  FolderCog,
  GraduationCap,
  Loader2,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import type {
  ConceptStatus,
  RoadmapConceptView,
  RoadmapOverview,
} from "../types/prism";

interface RadarPageProps {
  roadmap: RoadmapOverview | null;
  onRefreshRoadmap: () => Promise<void>;
  onExploreWithMentor: (prompt: string) => void;
  onHandoffToInterviewer: (topic: string) => void;
  onOpenSettings: () => void;
}

const STATUS_META: Record<
  ConceptStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  unexplored: {
    label: "À découvrir",
    badgeClass:
      "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-subtle)]",
    dotClass: "bg-[var(--text-muted)]",
  },
  noted_only: {
    label: "Noté",
    badgeClass:
      "bg-sky-500/12 text-sky-800 dark:text-sky-300 border-sky-500/30",
    dotClass: "bg-sky-500",
  },
  learning: {
    label: "En cours",
    badgeClass:
      "bg-amber-500/12 text-amber-800 dark:text-amber-300 border-amber-500/30",
    dotClass: "bg-amber-500",
  },
  verified: {
    label: "Vérifié",
    badgeClass:
      "bg-emerald-600/12 text-emerald-800 dark:text-emerald-300 border-emerald-600/30",
    dotClass: "bg-emerald-500",
  },
  stale: {
    label: "À réviser",
    badgeClass:
      "bg-rose-500/12 text-rose-800 dark:text-rose-300 border-rose-500/30",
    dotClass: "bg-rose-500",
  },
};

export function RadarPage({
  roadmap,
  onRefreshRoadmap,
  onExploreWithMentor,
  onHandoffToInterviewer,
  onOpenSettings,
}: RadarPageProps) {
  const [statusFilter, setStatusFilter] = useState<ConceptStatus | "all">("all");
  const [selectedConcept, setSelectedConcept] = useState<RoadmapConceptView | null>(
    null
  );
  const [refreshPhase, setRefreshPhase] = useState<"idle" | "loading" | "done">("idle");

  const handleRefreshClick = async () => {
    if (refreshPhase === "loading") return;
    setRefreshPhase("loading");
    const minAnimationDelay = new Promise((resolve) => window.setTimeout(resolve, 520));
    try {
      await Promise.all([onRefreshRoadmap(), minAnimationDelay]);
      setRefreshPhase("done");
      window.setTimeout(() => setRefreshPhase("idle"), 1300);
    } catch {
      setRefreshPhase("idle");
    }
  };

  const launchConceptInMentor = (label: string, id: string) => {
    onExploreWithMentor(
      `Explique-moi la notion "${label}" (${id}) en tenant compte de ce que je sais déjà dans mon profil, mes notes Obsidian et mes projets de code. Termine par un exemple concret lié à mon contexte.`
    );
  };

  const filteredConcepts =
    roadmap?.concepts.filter(
      (c) => statusFilter === "all" || c.status === statusFilter
    ) ?? [];

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* En-tête épuré */}
      <header className="h-14 px-6 border-b border-[var(--border-subtle)] flex items-center justify-between gap-3 shrink-0 bg-[var(--bg-app)]">
        <div className="flex items-center gap-2.5 min-w-0">
          <Compass className="w-4 h-4 text-[var(--accent)] shrink-0" />
          <h1 className="text-sm font-semibold text-[var(--text-primary)] truncate">
            Radar IA & Recommandations
          </h1>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          {roadmap && (
            <div className="hidden md:flex items-center gap-1.5 text-[11px]">
              <span className="rounded-full bg-emerald-600/12 border border-emerald-600/25 text-emerald-800 dark:text-emerald-300 px-2.5 py-0.5 font-medium">
                {roadmap.stats.verified}{" "}
                {roadmap.stats.verified > 1 ? "concepts acquis" : "concept acquis"}
              </span>
              <span className="rounded-full bg-sky-500/12 border border-sky-500/30 text-sky-800 dark:text-sky-300 px-2.5 py-0.5 font-medium">
                {roadmap.stats.noted_only}{" "}
                {roadmap.stats.noted_only > 1 ? "concepts abordés" : "concept abordé"}
              </span>
              <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[var(--text-secondary)] px-2.5 py-0.5 font-medium">
                {roadmap.stats.unexplored}{" "}
                {roadmap.stats.unexplored > 1
                  ? "concepts à explorer"
                  : "concept à explorer"}
              </span>
            </div>
          )}

          <button
            onClick={() => void handleRefreshClick()}
            disabled={refreshPhase === "loading"}
            className="relative overflow-hidden inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition"
          >
            {/* Barre de remplissage horizontale gauche -> droite */}
            <span
              aria-hidden="true"
              className={`pointer-events-none absolute inset-y-0 left-0 bg-[var(--accent)]/20 ${
                refreshPhase === "loading"
                  ? "w-full transition-[width] duration-500 ease-out"
                  : refreshPhase === "done"
                    ? "w-full bg-emerald-500/18 transition-colors duration-200"
                    : "w-0 transition-none"
              }`}
            />
            <span className="relative z-10 inline-flex items-center gap-1.5">
              {refreshPhase === "done" ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                  <span className="text-emerald-800 dark:text-emerald-300">À jour</span>
                </>
              ) : (
                <>
                  <RefreshCw
                    className={`w-3.5 h-3.5 ${
                      refreshPhase === "loading"
                        ? "animate-spin text-[var(--accent)]"
                        : ""
                    }`}
                  />
                  <span>
                    {refreshPhase === "loading" ? "Actualisation…" : "Actualiser"}
                  </span>
                </>
              )}
            </span>
          </button>
        </div>
      </header>

      {/* Contenu pleine page */}
      <div className="flex-1 overflow-y-auto px-6 py-6">
        {!roadmap ? (
          <div className="flex items-center justify-center py-20 text-xs text-[var(--text-muted)] gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[var(--accent)]" />
            Chargement de la roadmap IA…
          </div>
        ) : (
          <div className="max-w-5xl mx-auto space-y-8">
            {/* Bandeau discret d'accueil tant qu'aucun concept n'a encore été scanné */}
            {roadmap.stats.unexplored === roadmap.concepts.length && (
              <div className="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/70 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-[var(--accent-text)]">
                  Aucun concept de ton vault n'est encore indexé dans{" "}
                  <code className="font-mono">knowledge_profile.json</code>. Lance un
                  premier scan Cartographe pour voir ton Radar s'animer.
                </p>
                <button
                  onClick={onOpenSettings}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] hover:bg-[var(--accent-hover)] px-3 py-1.5 text-xs font-medium text-white transition shrink-0"
                >
                  <FolderCog className="w-3.5 h-3.5" />
                  Lancer un scan
                </button>
              </div>
            )}

            {/* 1. Prochaines notions recommandées */}
            <section className="space-y-3.5">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-[var(--accent)]" />
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--accent-text)]">
                  3 Prochaines Notions Recommandées
                </h2>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {roadmap.recommendations.map((rec) => (
                  <div
                    key={rec.id}
                    className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 flex flex-col justify-between gap-4 shadow-xs hover:border-[var(--accent-border)] transition"
                  >
                    <div className="space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium border ${STATUS_META[rec.status].badgeClass}`}
                        >
                          {STATUS_META[rec.status].label}
                        </span>
                        <span className="text-[11px] text-[var(--text-muted)]">
                          Niveau {rec.difficulty}/3
                        </span>
                      </div>
                      <h3 className="text-sm font-semibold text-[var(--text-primary)] leading-snug">
                        {rec.label}
                      </h3>
                      <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                        {rec.reason}
                      </p>
                    </div>

                    <button
                      onClick={() => launchConceptInMentor(rec.label, rec.id)}
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl bg-[var(--accent)] hover:bg-[var(--accent-hover)] py-2 text-xs font-medium text-white transition"
                    >
                      Explorer avec le Mentor
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </section>

            {/* 2. Arbre de compétences IA */}
            <section className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                    Arbre de compétences IA
                  </h2>
                  <p className="text-xs text-[var(--text-muted)]">
                    Clique sur une notion pour voir son détail, tes notes associées ou lancer
                    une session.
                  </p>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {(
                    [
                      ["all", "Tout"],
                      ["unexplored", "À découvrir"],
                      ["noted_only", "Noté seulement"],
                      ["learning", "En cours"],
                      ["verified", "Vérifié"],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      onClick={() => setStatusFilter(key)}
                      className={`rounded-full px-3 py-1 text-xs font-medium border transition ${
                        statusFilter === key
                          ? "bg-[var(--accent-soft)] text-[var(--accent-text)] border-[var(--accent-border)]"
                          : "bg-[var(--bg-surface)] text-[var(--text-secondary)] border-[var(--border-subtle)] hover:border-[var(--border-strong)]"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Panneau détail concept sélectionné */}
              {selectedConcept && (
                <div className="rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface)] p-5 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-xs">
                  <div className="space-y-1.5 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-semibold text-[var(--text-primary)]">
                        {selectedConcept.label}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium border ${STATUS_META[selectedConcept.status].badgeClass}`}
                      >
                        {STATUS_META[selectedConcept.status].label}
                      </span>
                      {selectedConcept.understanding_score > 0 && (
                        <span className="text-xs text-[var(--text-muted)]">
                          Score : {selectedConcept.understanding_score}/5
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                      {selectedConcept.summary}
                    </p>
                    {selectedConcept.obsidian_sources.length > 0 && (
                      <div className="text-xs text-[var(--accent-text)] flex items-center gap-1.5 pt-0.5">
                        <BookOpen className="w-3.5 h-3.5 shrink-0" />
                        Notes : {selectedConcept.obsidian_sources.join(", ")}
                      </div>
                    )}
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() =>
                        launchConceptInMentor(selectedConcept.label, selectedConcept.id)
                      }
                      className="rounded-xl bg-[var(--accent)] hover:bg-[var(--accent-hover)] px-3.5 py-2 text-xs font-medium text-white transition"
                    >
                      Travailler avec le Mentor
                    </button>
                    <button
                      onClick={() => onHandoffToInterviewer(selectedConcept.label)}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-subtle)] hover:bg-[var(--border-subtle)] px-3.5 py-2 text-xs font-medium text-[var(--text-primary)] transition"
                    >
                      <GraduationCap className="w-3.5 h-3.5" />
                      Me tester
                    </button>
                  </div>
                </div>
              )}

              {/* Grille des 6 catégories */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {roadmap.categories.map((cat) => {
                  const catConcepts = filteredConcepts.filter(
                    (c) => c.category === cat.id
                  );
                  if (catConcepts.length === 0) return null;
                  return (
                    <div
                      key={cat.id}
                      className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3"
                    >
                      <div>
                        <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                          {cat.label}
                        </h3>
                        <p className="text-[11px] text-[var(--text-muted)] mt-0.5">
                          {cat.description}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {catConcepts.map((c) => {
                          const meta = STATUS_META[c.status];
                          const isSelected = selectedConcept?.id === c.id;
                          return (
                            <button
                              key={c.id}
                              onClick={() => setSelectedConcept(isSelected ? null : c)}
                              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs border transition ${
                                meta.badgeClass
                              } ${
                                isSelected
                                  ? "ring-2 ring-[var(--accent)]"
                                  : "hover:border-[var(--border-strong)]"
                              }`}
                            >
                              <span
                                className={`h-1.5 w-1.5 rounded-full shrink-0 ${meta.dotClass}`}
                              />
                              <span>{c.label}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
