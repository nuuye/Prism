/**
 * Vue — Daily Ask (Documents & Gmail) — Aperçu Jalon 3 (V3).
 */

import { Inbox, Lock } from "lucide-react";

export function DailyAskPage() {
  return (
    <div className="flex flex-col h-full">
      <header className="h-14 px-6 border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0 bg-[var(--bg-app)]">
        <div className="flex items-center gap-2.5">
          <Inbox className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          <h1 className="text-sm font-semibold text-[var(--text-primary)]">
            Daily Ask — Documents & Gmail
          </h1>
          <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--text-secondary)]">
            Jalon 3 (V3)
          </span>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-600/12 border border-emerald-600/30 px-3 py-1 text-xs font-medium text-emerald-800 dark:text-emerald-300">
          <Lock className="w-3.5 h-3.5" />
          100 % Local — Ollama
        </span>
      </header>

      <div className="flex-1 flex items-center justify-center p-6">
        <div className="max-w-lg w-full rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-center space-y-4 shadow-xs">
          <div className="h-12 w-12 rounded-2xl bg-emerald-600/12 border border-emerald-600/30 flex items-center justify-center mx-auto">
            <Lock className="w-6 h-6 text-emerald-600 dark:text-emerald-400" />
          </div>
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Prêt pour le Jalon 3 : RAG Hybride 100 % Local
          </h2>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            Cette vue branchera l'agent <code>daily_ops</code> (déjà verrouillé sur{" "}
            <code>Ollama</code> dans le harness et les paramètres) sur tes PDF locaux et
            Gmail en lecture seule via SQLite FTS5 + vecteurs + fusion RRF et citations
            cliquables.
          </p>
        </div>
      </div>
    </div>
  );
}
