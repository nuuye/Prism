/**
 * Page — Sources & Paramètres (thème beige/orange chaud + Night Mode)
 */

import { useEffect, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Code2,
  Database,
  FolderCog,
  FolderSearch,
  GitCommitHorizontal,
  KeyRound,
  Loader2,
  Lock,
  RotateCcw,
  Save,
  Search,
  Sparkles,
  Square,
  Trash2,
  XCircle,
} from "lucide-react";
import type { ObsidianScanController } from "../hooks/useObsidianScan";
import { api } from "../lib/api";
import type {
  AgentRouteConfig,
  DevProjectsScanReport,
  HealthResponse,
  KnowledgeProfile,
  ProviderName,
  SettingsResponse,
} from "../types/prism";

interface SettingsPageProps {
  health: HealthResponse | null;
  onRefreshGlobal: () => void;
  obsidianScan: ObsidianScanController;
}

const AGENT_META: Array<{ id: string; label: string; localOnly: boolean }> = [
  { id: "cartographer", label: "Cartographe (Scan Obsidian)", localOnly: false },
  { id: "mentor", label: "Mentor (Coach & Roadmap)", localOnly: false },
  { id: "interviewer", label: "Interviewer (Active Recall)", localOnly: false },
  { id: "daily_ops", label: "Daily Ops (Docs & Gmail)", localOnly: true },
];

const PROVIDERS: ProviderName[] = ["ollama", "gemini", "groq", "openrouter"];

export function SettingsPage({
  health,
  onRefreshGlobal,
  obsidianScan,
}: SettingsPageProps) {
  const [settings, setSettings] = useState<SettingsResponse | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [routeSaveState, setRouteSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [scanningProjects, setScanningProjects] = useState(false);
  const [projectsReport, setProjectsReport] =
    useState<DevProjectsScanReport | null>(null);
  const [profile, setProfile] = useState<KnowledgeProfile | null>(null);
  const [notesListOpen, setNotesListOpen] = useState(false);
  const [projectsListOpen, setProjectsListOpen] = useState(false);
  const [notesFilter, setNotesFilter] = useState("");

  const {
    isScanning: scanningObsidian,
    progress: scanProgress,
    error: scanError,
    folderFilter,
    setFolderFilter,
    startScan: handleScanObsidian,
    stopScan: stopObsidianScan,
  } = obsidianScan;

  const displayedError = errorMsg || scanError;

  const loadProfile = async () => {
    try {
      setProfile(await api.getProfile());
    } catch {
      // ignore if backend starting
    }
  };

  const loadSettings = async () => {
    try {
      setSettings(await api.getSettings());
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  useEffect(() => {
    void loadSettings();
    void loadProfile();
  }, []);

  useEffect(() => {
    if (scanProgress && (scanProgress.processed_count > 0 || scanProgress.status === "completed")) {
      void loadProfile();
    }
  }, [scanProgress]);

  const handleSave = async () => {
    if (!settings) return;
    setSaving(true);
    setSaveMessage(null);
    setErrorMsg(null);
    try {
      const updated = await api.updateSettings({
        obsidian_vault_path: settings.obsidian_vault_path,
        obsidian_inbox_subdir: settings.obsidian_inbox_subdir,
        obsidian_exclude_dirs: settings.obsidian_exclude_dirs,
        dev_projects_path: settings.dev_projects_path,
        dev_projects_exclude: settings.dev_projects_exclude,
        docs_folder_path: settings.docs_folder_path,
        ollama_base_url: settings.providers.ollama_base_url,
        ollama_default_model: settings.providers.ollama_default_model,
        agent_routes: settings.agent_routes,
      });
      setSettings(updated);
      setSaveMessage("Paramètres sauvegardés dans backend/data/config.json.");
      onRefreshGlobal();
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const handleScanProjects = async () => {
    setScanningProjects(true);
    setErrorMsg(null);
    try {
      const report = await api.scanDevProjects();
      setProjectsReport(report);
      setProjectsListOpen(true);
      await loadProfile();
      onRefreshGlobal();
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setScanningProjects(false);
    }
  };

  const persistAgentRoutes = async (nextRoutes: Record<string, AgentRouteConfig>) => {
    setRouteSaveState("saving");
    setErrorMsg(null);
    try {
      const updated = await api.updateSettings({ agent_routes: nextRoutes });
      setSettings(updated);
      setRouteSaveState("saved");
      onRefreshGlobal();
      window.setTimeout(() => setRouteSaveState("idle"), 2000);
    } catch (err) {
      setRouteSaveState("idle");
      setErrorMsg((err as Error).message);
    }
  };

  const updateRoute = (
    agentId: string,
    patch: Partial<AgentRouteConfig>,
    options?: { autoSave?: boolean }
  ) => {
    if (!settings) return;
    const current = settings.agent_routes[agentId] ?? {
      provider: "ollama",
      model: settings.providers.ollama_default_model,
    };
    const nextProvider = patch.provider ?? current.provider;
    let nextModel = patch.model ?? current.model;
    if (patch.provider && patch.provider !== current.provider && !patch.model) {
      if (nextProvider === "ollama") nextModel = settings.providers.ollama_default_model;
      else if (nextProvider === "gemini")
        nextModel = settings.providers.gemini_default_model;
      else if (nextProvider === "groq") nextModel = settings.providers.groq_default_model;
      else nextModel = settings.providers.openrouter_default_model;
    }
    const nextRoutes: Record<string, AgentRouteConfig> = {
      ...settings.agent_routes,
      [agentId]: { provider: nextProvider, model: nextModel },
    };
    setSettings({
      ...settings,
      agent_routes: nextRoutes,
    });
    if (options?.autoSave) {
      void persistAgentRoutes(nextRoutes);
    }
  };

  if (!settings) {
    return (
      <div className="flex items-center justify-center h-full text-xs text-[var(--text-muted)] gap-2">
        <Loader2 className="w-4 h-4 animate-spin text-[var(--accent)]" />
        Chargement des paramètres…
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      <header className="h-14 px-6 border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0 bg-[var(--bg-app)]">
        <div className="flex items-center gap-2.5">
          <FolderCog className="w-4 h-4 text-[var(--accent)]" />
          <h1 className="text-sm font-semibold text-[var(--text-primary)]">
            Sources & Paramètres
          </h1>
        </div>
        <button
          onClick={() => void handleSave()}
          disabled={saving}
          className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--accent)] hover:bg-[var(--accent-hover)] disabled:opacity-50 px-3.5 py-1.5 text-xs font-medium text-white transition"
        >
          {saving ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Save className="w-3.5 h-3.5" />
          )}
          Enregistrer
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-6 py-6">
        <div className="max-w-4xl mx-auto space-y-6">
          {saveMessage && (
            <div className="rounded-xl border border-emerald-600/35 bg-emerald-600/10 px-4 py-2.5 text-xs text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              {saveMessage}
            </div>
          )}
          {displayedError && (
            <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-200 flex items-center gap-2">
              <XCircle className="w-4 h-4 shrink-0" />
              {displayedError}
            </div>
          )}

          {/* 1. Sources locales */}
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
            <h2 className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
              <FolderSearch className="w-4 h-4 text-[var(--accent)]" />
              Sources locales & Indexation
            </h2>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="md:col-span-2">
                <div className="flex items-center justify-between gap-2 mb-1">
                  <label className="block text-xs font-medium text-[var(--text-secondary)]">
                    Chemin du Vault Obsidian
                  </label>
                  {settings.running_in_docker && (
                    <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-2 py-0.5 text-[10px] text-[var(--text-muted)]">
                      Monté via Docker (.env)
                    </span>
                  )}
                </div>
                <input
                  type="text"
                  value={settings.obsidian_vault_path}
                  disabled={settings.running_in_docker}
                  onChange={(e) =>
                    setSettings({ ...settings, obsidian_vault_path: e.target.value })
                  }
                  placeholder="/Users/thomas/Library/Mobile Documents/iCloud~md~obsidian/Documents/code vault"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] disabled:opacity-75 focus:border-[var(--accent)] focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                  Dossier de brouillons (Inbox/)
                </label>
                <input
                  type="text"
                  value={settings.obsidian_inbox_subdir}
                  onChange={(e) =>
                    setSettings({ ...settings, obsidian_inbox_subdir: e.target.value })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                  Dossiers Obsidian exclus
                </label>
                <input
                  type="text"
                  value={settings.obsidian_exclude_dirs}
                  onChange={(e) =>
                    setSettings({ ...settings, obsidian_exclude_dirs: e.target.value })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                />
              </div>

              <div>
                <div className="flex items-center justify-between gap-2 mb-1">
                  <label className="block text-xs font-medium text-[var(--text-secondary)]">
                    Dossier Projets Dev
                  </label>
                  {settings.running_in_docker && (
                    <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-2 py-0.5 text-[10px] text-[var(--text-muted)]">
                      Docker (.env)
                    </span>
                  )}
                </div>
                <input
                  type="text"
                  value={settings.dev_projects_path}
                  disabled={settings.running_in_docker}
                  onChange={(e) =>
                    setSettings({ ...settings, dev_projects_path: e.target.value })
                  }
                  placeholder="/Users/thomas/dev"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] disabled:opacity-75 focus:border-[var(--accent)] focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                  Projets Dev exclus
                </label>
                <input
                  type="text"
                  value={settings.dev_projects_exclude}
                  onChange={(e) =>
                    setSettings({ ...settings, dev_projects_exclude: e.target.value })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                />
              </div>
            </div>

            <div className="pt-3 border-t border-[var(--border-subtle)] space-y-3">
              <div className="flex flex-wrap items-end gap-2.5">
                <div>
                  <label className="block text-[11px] text-[var(--text-muted)] mb-1">
                    Dossier à scanner
                  </label>
                  <select
                    value={folderFilter}
                    onChange={(e) => setFolderFilter(e.target.value)}
                    className="w-52 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                  >
                    <option value="">Tout le vault</option>
                    {settings.obsidian_folders.map((folder) => (
                      <option key={folder} value={folder}>
                        Uniquement : {folder}
                      </option>
                    ))}
                  </select>
                </div>
                {scanningObsidian ? (
                  <button
                    onClick={stopObsidianScan}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 hover:bg-rose-500 px-3.5 py-1.5 text-xs font-medium text-white transition"
                  >
                    <Square className="w-3.5 h-3.5" />
                    Arrêter le scan
                  </button>
                ) : (
                  <button
                    onClick={() => void handleScanObsidian()}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--accent)] hover:bg-[var(--accent-hover)] px-3.5 py-1.5 text-xs font-medium text-white transition"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    Scanner Obsidian (Cartographe IA)
                  </button>
                )}

                <button
                  onClick={() => void handleScanProjects()}
                  disabled={scanningProjects}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] hover:brightness-95 px-3 py-1.5 text-xs font-medium text-[var(--accent-text)] transition disabled:opacity-50"
                >
                  {scanningProjects ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Code2 className="w-3.5 h-3.5" />
                  )}
                  Scanner Projets Dev
                </button>
              </div>

              <p className="text-[11px] text-[var(--text-muted)]">
                Scanne automatiquement toutes les notes nouvelles ou modifiées dans{" "}
                <strong className="text-[var(--text-secondary)]">
                  {folderFilter
                    ? `le dossier « ${folderFilter} » uniquement`
                    : "tout le vault"}
                </strong>{" "}
                par lots successifs, avec suivi en direct dans l&apos;
                <strong>Agent Inspector</strong> (tu peux arrêter et reprendre plus tard
                sans perdre la progression).
              </p>

              {scanProgress && (
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5 text-xs space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--accent-text)] flex items-center gap-1.5">
                      {scanProgress.status === "running" && (
                        <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--accent)]" />
                      )}
                      {scanProgress.status === "running"
                        ? `Scan en cours — Lot ${scanProgress.batch_index}/${scanProgress.total_batches}`
                        : scanProgress.status === "completed"
                          ? "Scan Obsidian terminé"
                          : "Scan interrompu"}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                      {scanProgress.processed_count} / {scanProgress.total_to_process} note(s)
                    </span>
                  </div>

                  {scanProgress.total_to_process > 0 && (
                    <div className="h-2 w-full rounded-full bg-[var(--bg-subtle)] overflow-hidden">
                      <div
                        style={{
                          width: `${Math.round(
                            (scanProgress.processed_count /
                              scanProgress.total_to_process) *
                              100
                          )}%`,
                        }}
                        className={`h-full rounded-full transition-[width] duration-300 ${
                          scanProgress.status === "completed"
                            ? "bg-emerald-500"
                            : scanProgress.status === "error"
                              ? "bg-rose-500"
                              : "bg-[var(--accent)]"
                        }`}
                      />
                    </div>
                  )}

                  {scanProgress.message && (
                    <div className="text-[var(--text-secondary)]">
                      {scanProgress.message}
                    </div>
                  )}

                  {scanProgress.status === "running" &&
                    scanProgress.current_batch_notes.length > 0 && (
                      <div className="text-[11px] text-[var(--text-muted)] truncate">
                        Lot actif : {scanProgress.current_batch_notes.join(", ")}
                      </div>
                    )}

                  {scanProgress.extracted_concepts.length > 0 && (
                    <div className="text-emerald-700 dark:text-emerald-300 font-medium">
                      {scanProgress.extracted_concepts.length} concept(s) extrait(s) :{" "}
                      {scanProgress.extracted_concepts.slice(0, 12).join(", ")}
                      {scanProgress.extracted_concepts.length > 12 ? "…" : ""}
                    </div>
                  )}

                  {scanProgress.skipped_unreadable_count > 0 && (
                    <div className="text-amber-700 dark:text-amber-300 text-[11px]">
                      {scanProgress.skipped_unreadable_count} note(s) iCloud non
                      téléchargée(s) localement ignorée(s) (clic droit « Conserver
                      téléchargé » sur <code>code vault</code> dans le Finder).
                    </div>
                  )}
                </div>
              )}

              {projectsReport && (
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3.5 text-xs space-y-2">
                  <div className="font-semibold text-[var(--accent-text)]">
                    {projectsReport.projects_count} projets locaux scannés
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {projectsReport.projects.map((p) => (
                      <span
                        key={p.path_name}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)]"
                      >
                        <strong className="text-[var(--text-primary)]">{p.name}</strong>
                        {p.stack.length > 0 && (
                          <span> ({p.stack.slice(0, 3).join(", ")})</span>
                        )}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </section>

          {/* 1 bis. Inventaire de ce qui a déjà été scanné (Obsidian + Projets Dev) */}
          {profile && (
            <IndexedInventorySection
              profile={profile}
              notesListOpen={notesListOpen}
              onToggleNotes={() => setNotesListOpen((o) => !o)}
              projectsListOpen={projectsListOpen}
              onToggleProjects={() => setProjectsListOpen((o) => !o)}
              notesFilter={notesFilter}
              onChangeNotesFilter={setNotesFilter}
              onRemoveNote={async (relPath) => {
                await api.removeIndexedNote(relPath, true);
                await loadProfile();
                onRefreshGlobal();
                setSaveMessage(`Note « ${relPath} » retirée et ajoutée aux exclusions.`);
              }}
              onRestoreNote={async (relPath) => {
                await api.restoreExcludedNote(relPath);
                await loadProfile();
                setSaveMessage(`Note « ${relPath} » ré-incluse (reprise au prochain scan).`);
              }}
              onRemoveProject={async (pathName) => {
                await api.removeScannedProject(pathName, true);
                await Promise.all([loadProfile(), loadSettings()]);
                onRefreshGlobal();
                setSaveMessage(
                  `Projet « ${pathName} » retiré et ajouté dans « Projets Dev exclus ».`
                );
              }}
            />
          )}

          {/* 2. Providers & Ollama */}
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-4">
            <h2 className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-[var(--accent)]" />
              Providers LLM & Statut des clés (.env)
            </h2>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
              {[
                ["Google Gemini", settings.providers.has_gemini_key, "GEMINI_API_KEY"],
                ["Groq", settings.providers.has_groq_key, "GROQ_API_KEY"],
                [
                  "OpenRouter",
                  settings.providers.has_openrouter_key,
                  "OPENROUTER_API_KEY",
                ],
              ].map(([name, configured, envVar]) => (
                <div
                  key={String(name)}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3 flex items-center justify-between"
                >
                  <div>
                    <div className="font-medium text-[var(--text-primary)]">{name}</div>
                    <div className="text-[10px] font-mono text-[var(--text-muted)]">
                      {envVar}
                    </div>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium border ${
                      configured
                        ? "bg-emerald-600/12 text-emerald-800 dark:text-emerald-300 border-emerald-600/30"
                        : "bg-[var(--bg-subtle)] text-[var(--text-muted)] border-[var(--border-subtle)]"
                    }`}
                  >
                    {configured ? "Configurée" : "Absente"}
                  </span>
                </div>
              ))}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                  URL Ollama local
                </label>
                <input
                  type="text"
                  value={settings.providers.ollama_base_url}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      providers: {
                        ...settings.providers,
                        ollama_base_url: e.target.value,
                      },
                    })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                  Modèle Ollama par défaut
                </label>
                <input
                  type="text"
                  value={settings.providers.ollama_default_model}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      providers: {
                        ...settings.providers,
                        ollama_default_model: e.target.value,
                      },
                    })
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] px-3 py-2 text-xs font-mono text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                />
              </div>
            </div>

            {health?.ollama.models && health.ollama.models.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] text-[var(--text-muted)]">
                  Modèles Ollama détectés sur ta machine :
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {health.ollama.models.map((m) => (
                    <span
                      key={m}
                      className="rounded-md bg-emerald-600/12 border border-emerald-600/25 px-2 py-0.5 text-[11px] font-mono text-emerald-800 dark:text-emerald-300"
                    >
                      {m}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* 3. Matrice de routage */}
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Matrice de routage Agent ↔ Modèle
              </h2>
              {routeSaveState === "saving" && (
                <span className="inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
                  <Loader2 className="w-3 h-3 animate-spin text-[var(--accent)]" />
                  Enregistrement…
                </span>
              )}
              {routeSaveState === "saved" && (
                <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Enregistré automatiquement
                </span>
              )}
            </div>
            <p className="text-xs text-[var(--text-secondary)]">
              Chaque changement de provider ou de modèle est sauvegardé automatiquement dans{" "}
              <code className="font-mono">config.json</code>.{" "}
              <strong className="text-[var(--text-primary)]">Daily Ops</strong> reste
              verrouillé sur <code className="text-emerald-700 dark:text-emerald-300">ollama</code>.
            </p>

            {health?.ollama.models && health.ollama.models.length > 0 && (
              <datalist id="prism-ollama-models">
                {health.ollama.models.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            )}

            <div className="space-y-2.5">
              {AGENT_META.map((agent) => {
                const route = settings.agent_routes[agent.id] ?? {
                  provider: "ollama",
                  model: settings.providers.ollama_default_model,
                };
                return (
                  <div
                    key={agent.id}
                    className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] p-3 grid grid-cols-1 md:grid-cols-12 gap-3 items-center"
                  >
                    <div className="md:col-span-5">
                      <div className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5 flex-wrap">
                        <span>{agent.label}</span>
                        {agent.localOnly && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600/12 border border-emerald-600/30 px-2 py-0.5 text-[10px] text-emerald-800 dark:text-emerald-300">
                            <Lock className="w-2.5 h-2.5" />
                            Local uniquement
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] font-mono text-[var(--text-muted)]">
                        {agent.id}
                      </div>
                    </div>

                    <div className="md:col-span-3">
                      <select
                        value={route.provider}
                        disabled={agent.localOnly}
                        onChange={(e) =>
                          updateRoute(
                            agent.id,
                            { provider: e.target.value as ProviderName },
                            { autoSave: true }
                          )
                        }
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] disabled:opacity-60 focus:border-[var(--accent)] focus:outline-none"
                      >
                        {(agent.localOnly ? (["ollama"] as const) : PROVIDERS).map(
                          (p) => (
                            <option key={p} value={p}>
                              {p}
                            </option>
                          )
                        )}
                      </select>
                    </div>

                    <div className="md:col-span-4">
                      <input
                        type="text"
                        list={
                          route.provider === "ollama"
                            ? "prism-ollama-models"
                            : undefined
                        }
                        value={route.model}
                        onChange={(e) =>
                          updateRoute(agent.id, { model: e.target.value })
                        }
                        onBlur={() => void persistAgentRoutes(settings.agent_routes)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            void persistAgentRoutes(settings.agent_routes);
                          }
                        }}
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

interface IndexedInventorySectionProps {
  profile: KnowledgeProfile;
  notesListOpen: boolean;
  onToggleNotes: () => void;
  projectsListOpen: boolean;
  onToggleProjects: () => void;
  notesFilter: string;
  onChangeNotesFilter: (value: string) => void;
  onRemoveNote: (relPath: string) => Promise<void>;
  onRestoreNote: (relPath: string) => Promise<void>;
  onRemoveProject: (pathName: string) => Promise<void>;
}

function IndexedInventorySection({
  profile,
  notesListOpen,
  onToggleNotes,
  projectsListOpen,
  onToggleProjects,
  notesFilter,
  onChangeNotesFilter,
  onRemoveNote,
  onRestoreNote,
  onRemoveProject,
}: IndexedInventorySectionProps) {
  const [removingKey, setRemovingKey] = useState<string | null>(null);
  const excludedNotes = profile.excluded_notes ?? [];
  const indexedNotes = Object.entries(profile.vault_index).sort(([a], [b]) =>
    a.localeCompare(b)
  );
  const scannedProjects = Object.values(profile.dev_projects).sort((a, b) =>
    a.name.localeCompare(b.name)
  );
  const conceptsCount = Object.keys(profile.concepts).length;

  const q = notesFilter.trim().toLowerCase();
  const filteredNotes = indexedNotes.filter(([path, entry]) => {
    if (!q) return true;
    return (
      path.toLowerCase().includes(q) ||
      entry.category.toLowerCase().includes(q) ||
      entry.extracted_concepts.some((c) => c.toLowerCase().includes(q)) ||
      entry.tags.some((t) => t.toLowerCase().includes(q))
    );
  });

  const updatedLabel = (() => {
    const d = new Date(profile.updated_at);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString("fr-FR", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  })();

  return (
    <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
          <Database className="w-4 h-4 text-[var(--accent)]" />
          Contenu déjà scanné
        </h2>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-muted)]">
          <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-2.5 py-0.5 text-[var(--text-secondary)]">
            {indexedNotes.length} note(s)
          </span>
          <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-2.5 py-0.5 text-[var(--text-secondary)]">
            {conceptsCount} concept(s)
          </span>
          <span className="rounded-full bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-2.5 py-0.5 text-[var(--text-secondary)]">
            {scannedProjects.length} projet(s) dev
          </span>
          {updatedLabel && <span>· MàJ {updatedLabel}</span>}
        </div>
      </div>

      {/* Accordéon 1 : Notes Obsidian indexées */}
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] overflow-hidden">
        <button
          onClick={onToggleNotes}
          className="w-full px-3.5 py-2.5 flex items-center justify-between gap-2 text-left hover:bg-[var(--bg-subtle)]/50 transition-colors"
        >
          <span className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-2">
            <BookOpen className="w-3.5 h-3.5 text-[var(--accent)]" />
            Notes Obsidian indexées ({indexedNotes.length})
          </span>
          <ChevronRight
            className={`w-4 h-4 text-[var(--text-muted)] transition-transform duration-200 ${
              notesListOpen ? "rotate-90" : "rotate-0"
            }`}
          />
        </button>

        <div
          className={`grid transition-[grid-template-rows,opacity] duration-200 ease-out ${
            notesListOpen ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"
          }`}
        >
          <div className="overflow-hidden">
            <div className="px-3.5 pb-3.5 pt-2 border-t border-[var(--border-subtle)] space-y-2.5">
              {indexedNotes.length === 0 ? (
                <p className="text-xs text-[var(--text-muted)] py-2">
                  Aucune note Obsidian scannée pour l&apos;instant.
                </p>
              ) : (
                <>
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      type="text"
                      value={notesFilter}
                      onChange={(e) => onChangeNotesFilter(e.target.value)}
                      placeholder="Filtrer par dossier, titre ou concept…"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] pl-8 pr-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent)] focus:outline-none"
                    />
                  </div>

                  <div className="max-h-72 overflow-y-auto space-y-1.5 pr-1">
                    {filteredNotes.map(([relPath, entry]) => {
                      const isRemoving = removingKey === `note:${relPath}`;
                      return (
                        <div
                          key={relPath}
                          className="group rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 flex items-start justify-between gap-2"
                        >
                          <div className="min-w-0 flex-1 flex flex-col gap-1">
                            <div className="flex items-center gap-2 min-w-0">
                              <span className="text-xs font-mono text-[var(--text-primary)] truncate">
                                {relPath}
                              </span>
                              <span className="rounded-md bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] text-[var(--text-muted)] shrink-0">
                                {entry.category}
                              </span>
                            </div>
                            {entry.extracted_concepts.length > 0 ? (
                              <div className="flex flex-wrap gap-1">
                                {entry.extracted_concepts.map((cid) => (
                                  <span
                                    key={cid}
                                    className="rounded-full bg-sky-500/12 border border-sky-500/25 px-2 py-0.2 text-[10px] font-mono text-sky-800 dark:text-sky-300"
                                  >
                                    {cid}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span className="text-[10px] text-[var(--text-muted)] italic">
                                Aucun concept extrait
                              </span>
                            )}
                          </div>

                          <button
                            onClick={async () => {
                              setRemovingKey(`note:${relPath}`);
                              try {
                                await onRemoveNote(relPath);
                              } finally {
                                setRemovingKey(null);
                              }
                            }}
                            disabled={isRemoving}
                            title="Retirer cette note du contexte et l'exclure des futurs scans"
                            className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 opacity-0 group-hover:opacity-100 focus:opacity-100 transition shrink-0"
                          >
                            {isRemoving ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="w-3.5 h-3.5" />
                            )}
                          </button>
                        </div>
                      );
                    })}
                    {filteredNotes.length === 0 && (
                      <p className="text-xs text-[var(--text-muted)] text-center py-3">
                        Aucune note ne correspond à « {notesFilter} ».
                      </p>
                    )}
                  </div>

                  {excludedNotes.length > 0 && (
                    <div className="pt-2.5 border-t border-[var(--border-subtle)] space-y-1.5">
                      <div className="text-[11px] font-medium text-[var(--text-muted)]">
                        Notes exclues des futurs scans ({excludedNotes.length})
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {excludedNotes.map((relPath) => (
                          <span
                            key={relPath}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-[11px] font-mono text-[var(--text-secondary)]"
                          >
                            <span className="truncate max-w-60">{relPath}</span>
                            <button
                              onClick={() => void onRestoreNote(relPath)}
                              title="Ré-inclure cette note dans les futurs scans"
                              className="inline-flex items-center gap-0.5 text-[10px] font-sans font-medium text-[var(--accent-text)] hover:underline"
                            >
                              <RotateCcw className="w-3 h-3" />
                              Ré-inclure
                            </button>
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Accordéon 2 : Projets Dev scannés */}
      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-app)] overflow-hidden">
        <button
          onClick={onToggleProjects}
          className="w-full px-3.5 py-2.5 flex items-center justify-between gap-2 text-left hover:bg-[var(--bg-subtle)]/50 transition-colors"
        >
          <span className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-2">
            <Code2 className="w-3.5 h-3.5 text-[var(--accent)]" />
            Projets Dev scannés ({scannedProjects.length})
          </span>
          <ChevronRight
            className={`w-4 h-4 text-[var(--text-muted)] transition-transform duration-200 ${
              projectsListOpen ? "rotate-90" : "rotate-0"
            }`}
          />
        </button>

        <div
          className={`grid transition-[grid-template-rows,opacity] duration-200 ease-out ${
            projectsListOpen
              ? "grid-rows-[1fr] opacity-100"
              : "grid-rows-[0fr] opacity-0"
          }`}
        >
          <div className="overflow-hidden">
            <div className="px-3.5 pb-3.5 pt-2 border-t border-[var(--border-subtle)]">
              {scannedProjects.length === 0 ? (
                <p className="text-xs text-[var(--text-muted)] py-2">
                  Aucun projet Dev scanné pour l&apos;instant. Clique sur « Scanner Projets
                  Dev » ci-dessus.
                </p>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-80 overflow-y-auto pr-1">
                  {scannedProjects.map((proj) => {
                    const isRemoving = removingKey === `proj:${proj.path_name}`;
                    return (
                      <div
                        key={proj.path_name}
                        className="group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-[var(--text-primary)] truncate">
                            {proj.name}
                          </span>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <span className="text-[10px] text-[var(--text-muted)]">
                              {proj.dependencies.length} dép.
                            </span>
                            <button
                              onClick={async () => {
                                setRemovingKey(`proj:${proj.path_name}`);
                                try {
                                  await onRemoveProject(proj.path_name);
                                } finally {
                                  setRemovingKey(null);
                                }
                              }}
                              disabled={isRemoving}
                              title="Retirer ce projet du contexte et l'ajouter aux exclusions"
                              className="p-1 rounded-md text-[var(--text-muted)] hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 opacity-0 group-hover:opacity-100 focus:opacity-100 transition"
                            >
                              {isRemoving ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <Trash2 className="w-3.5 h-3.5" />
                              )}
                            </button>
                          </div>
                        </div>

                        {proj.stack.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {proj.stack.map((tech) => (
                              <span
                                key={tech}
                                className="rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] px-2 py-0.2 text-[10px] font-medium text-[var(--accent-text)]"
                              >
                                {tech}
                              </span>
                            ))}
                          </div>
                        )}

                        {proj.recent_commits.length > 0 && (
                          <div className="text-[10px] font-mono text-[var(--text-muted)] flex items-center gap-1 truncate">
                            <GitCommitHorizontal className="w-3 h-3 shrink-0" />
                            <span className="truncate">{proj.recent_commits[0]}</span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
