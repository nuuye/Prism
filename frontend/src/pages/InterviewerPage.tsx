/**
 * Vue — Interviewer (Active Recall) — Aperçu Jalon 2 (V2).
 */

import { GraduationCap, Sparkles } from "lucide-react";

interface InterviewerPageProps {
  handoffTopic: string | null;
  onClearHandoff: () => void;
}

export function InterviewerPage({
  handoffTopic,
  onClearHandoff,
}: InterviewerPageProps) {
  return (
    <div className="flex flex-col h-full">
      <header className="h-14 px-6 border-b border-[var(--border-subtle)] flex items-center gap-2.5 shrink-0 bg-[var(--bg-app)]">
        <GraduationCap className="w-4 h-4 text-[var(--accent)]" />
        <h1 className="text-sm font-semibold text-[var(--text-primary)]">
          Interviewer — Active Recall
        </h1>
        <span className="rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] px-2 py-0.5 text-[10px] font-medium text-[var(--accent-text)]">
          Jalon 2 (V2)
        </span>
      </header>

      <div className="flex-1 flex items-center justify-center p-6">
        <div className="max-w-lg w-full rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-center space-y-4 shadow-xs">
          <div className="h-12 w-12 rounded-2xl bg-[var(--accent-soft)] border border-[var(--accent-border)] flex items-center justify-center mx-auto">
            <Sparkles className="w-6 h-6 text-[var(--accent)]" />
          </div>
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Prêt pour le Jalon 2 : Boucle d'Active Recall
          </h2>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            Cette vue accueillera les modes <strong>Audit de mon Vault</strong> (concepts{" "}
            <code>noted_only</code> / <code>stale</code>) et{" "}
            <strong>Session Thématique</strong> socratique avec mise à jour en direct de{" "}
            <code>understanding_score</code> dans <code>knowledge_profile.json</code>.
          </p>

          {handoffTopic && (
            <div className="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 text-left space-y-1.5">
              <div className="text-[11px] font-semibold text-[var(--accent-text)]">
                Handoff reçu depuis le Mentor :
              </div>
              <p className="text-xs text-[var(--text-primary)] line-clamp-3">
                {handoffTopic}
              </p>
              <button
                onClick={onClearHandoff}
                className="text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] underline"
              >
                Effacer le sujet
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
