/**
 * Layout global de Prism :
 * - Sidebar gauche dépliable / repliable + logo Prism + toggle Night Mode
 * - Zone centrale épurée
 * - Tiroir droit repliable & redimensionnable (Agent Inspector)
 */

import type { ReactNode } from "react";
import {
  Activity,
  Compass,
  FolderCog,
  GraduationCap,
  Inbox,
  Loader2,
  Lock,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
} from "lucide-react";
import type { HealthResponse, NavView } from "../types/prism";

interface LayoutProps {
  activeView: NavView;
  onSelectView: (view: NavView) => void;
  health: HealthResponse | null;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  sidebarCollapsed: boolean;
  onToggleSidebar: () => void;
  inspectorOpen: boolean;
  onToggleInspector: () => void;
  activeScanLabel?: string | null;
  inspectorPanel: ReactNode;
  children: ReactNode;
}

const NAV_ITEMS: Array<{
  id: NavView;
  label: string;
  subtitle: string;
  icon: typeof Compass;
  badge?: string;
}> = [
  {
    id: "radar",
    label: "Radar IA",
    subtitle: "Recommandations & Roadmap",
    icon: Compass,
  },
  {
    id: "mentor",
    label: "Mentor",
    subtitle: "Chat & Brouillons",
    icon: MessageSquare,
  },
  {
    id: "interviewer",
    label: "Interviewer",
    subtitle: "Active Recall",
    icon: GraduationCap,
    badge: "V2",
  },
  {
    id: "daily_ops",
    label: "Daily Ask",
    subtitle: "Docs & Gmail",
    icon: Inbox,
    badge: "V3",
  },
  {
    id: "settings",
    label: "Paramètres",
    subtitle: "Vault, Dev & Modèles",
    icon: FolderCog,
  },
];

export function Layout({
  activeView,
  onSelectView,
  health,
  theme,
  onToggleTheme,
  sidebarCollapsed,
  onToggleSidebar,
  inspectorOpen,
  onToggleInspector,
  activeScanLabel,
  inspectorPanel,
  children,
}: LayoutProps) {
  const ollamaOn = Boolean(health?.ollama.reachable);

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[var(--bg-app)] text-[var(--text-primary)]">
      {/* Sidebar gauche repliable */}
      <aside
        className={`${
          sidebarCollapsed ? "w-16" : "w-60"
        } shrink-0 border-r border-[var(--border-subtle)] bg-[var(--bg-sidebar)] flex flex-col justify-between transition-[width] duration-200 ease-out`}
      >
        <div>
          {/* En-tête Logo Prism + bouton collapse */}
          <div
            className={`h-14 border-b border-[var(--border-subtle)] flex items-center ${
              sidebarCollapsed ? "justify-center px-2" : "justify-between px-3.5"
            }`}
          >
            {!sidebarCollapsed && (
              <div className="flex items-center gap-2.5 min-w-0">
                <img
                  src="/prism-logo.png"
                  alt="Prism"
                  className="h-8 w-8 object-contain shrink-0"
                />
                <div className="min-w-0">
                  <div className="text-sm font-bold tracking-tight text-[var(--text-primary)] truncate">
                    Prism
                  </div>
                  <div className="text-[10px] text-[var(--text-muted)] -mt-0.5 truncate">
                    Second Brain
                  </div>
                </div>
              </div>
            )}

            <button
              onClick={onToggleSidebar}
              title={sidebarCollapsed ? "Déplier la sidebar" : "Replier la sidebar"}
              className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] transition"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen className="w-4 h-4" />
              ) : (
                <PanelLeftClose className="w-4 h-4" />
              )}
            </button>
          </div>

          {sidebarCollapsed && (
            <div className="pt-3 pb-1 flex justify-center">
              <img
                src="/prism-logo.png"
                alt="Prism"
                className="h-8 w-8 object-contain"
              />
            </div>
          )}

          {/* Navigation */}
          <nav className="p-2 space-y-1">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeView === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => onSelectView(item.id)}
                  title={sidebarCollapsed ? `${item.label} — ${item.subtitle}` : undefined}
                  className={`w-full flex items-center ${
                    sidebarCollapsed ? "justify-center px-2 py-2.5" : "gap-2.5 px-3 py-2"
                  } rounded-xl text-left transition border ${
                    isActive
                      ? "bg-[var(--accent-soft)] text-[var(--accent-text)] border-[var(--accent-border)]"
                      : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] border-transparent"
                  }`}
                >
                  <Icon
                    className={`w-4 h-4 shrink-0 ${
                      isActive ? "text-[var(--accent)]" : "text-[var(--text-muted)]"
                    }`}
                  />
                  {!sidebarCollapsed && (
                    <div className="min-w-0 flex-1">
                      <div className="text-xs font-medium truncate flex items-center gap-1.5">
                        <span>{item.label}</span>
                        {item.badge && (
                          <span className="rounded-md bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-1.5 text-[9px] font-semibold text-[var(--text-muted)]">
                            {item.badge}
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] text-[var(--text-muted)] truncate">
                        {item.subtitle}
                      </div>
                    </div>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Contrôles bas de sidebar */}
        <div className="p-2.5 border-t border-[var(--border-subtle)] space-y-2">
          {/* Indicateur de scan Obsidian actif même si on est sur une autre vue */}
          {activeScanLabel && (
            <button
              onClick={() => onSelectView("settings")}
              title={`${activeScanLabel} — Cliquer pour voir l'avancement`}
              className={`w-full flex items-center ${
                sidebarCollapsed ? "justify-center p-2" : "gap-2 px-3 py-2"
              } rounded-xl text-xs font-medium border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-text)] transition`}
            >
              <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--accent)] shrink-0" />
              {!sidebarCollapsed && <span className="truncate">{activeScanLabel}</span>}
            </button>
          )}

          {/* Bouton Night Mode */}
          <button
            onClick={onToggleTheme}
            title={theme === "dark" ? "Passer en mode clair (Beige)" : "Passer en Night Mode"}
            className={`w-full flex items-center ${
              sidebarCollapsed ? "justify-center p-2" : "justify-between px-3 py-2"
            } rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)] transition`}
          >
            <span className="flex items-center gap-2">
              {theme === "dark" ? (
                <Sun className="w-3.5 h-3.5 text-[var(--accent)]" />
              ) : (
                <Moon className="w-3.5 h-3.5 text-[var(--accent)]" />
              )}
              {!sidebarCollapsed && (
                <span>{theme === "dark" ? "Mode clair" : "Night Mode"}</span>
              )}
            </span>
          </button>

          {/* Toggle Agent Inspector */}
          <button
            onClick={onToggleInspector}
            title="Afficher / masquer l'Agent Inspector"
            className={`w-full flex items-center ${
              sidebarCollapsed ? "justify-center p-2" : "justify-between px-3 py-2"
            } rounded-xl text-xs font-medium border transition ${
              inspectorOpen
                ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-text)]"
                : "bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]"
            }`}
          >
            <span className="flex items-center gap-2">
              <Activity className="w-3.5 h-3.5 text-[var(--accent)]" />
              {!sidebarCollapsed && <span>Inspector</span>}
            </span>
            {!sidebarCollapsed && (
              <span className="text-[10px] opacity-80">
                {inspectorOpen ? "Ouvert" : "Fermé"}
              </span>
            )}
          </button>

          {/* Statuts Ollama / Sources */}
          {sidebarCollapsed ? (
            <div
              className="flex justify-center py-1"
              title={`Ollama : ${ollamaOn ? "ON" : "OFF"}`}
            >
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  ollamaOn ? "bg-emerald-500" : "bg-[var(--text-muted)]"
                }`}
              />
            </div>
          ) : (
            <div className="rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-2.5 space-y-1.5 text-[11px]">
              <div className="flex items-center justify-between">
                <span className="text-[var(--text-secondary)] flex items-center gap-1.5">
                  <Lock className="w-3 h-3 text-[var(--text-muted)]" />
                  Ollama Local
                </span>
                <span
                  className={`inline-flex items-center gap-1 font-medium ${
                    ollamaOn
                      ? "text-emerald-700 dark:text-emerald-400"
                      : "text-[var(--text-muted)]"
                  }`}
                >
                  <span
                    className={`h-2 w-2 rounded-full ${
                      ollamaOn ? "bg-emerald-500" : "bg-[var(--text-muted)]"
                    }`}
                  />
                  {ollamaOn ? `ON (${health?.ollama.models.length ?? 0})` : "OFF"}
                </span>
              </div>

              <div className="flex items-center justify-between text-[10px] text-[var(--text-muted)]">
                <span>Vault Obsidian</span>
                <span
                  className={
                    health?.obsidian_configured
                      ? "text-emerald-700 dark:text-emerald-400 font-medium"
                      : "text-[var(--accent-text)] font-medium"
                  }
                >
                  {health?.obsidian_configured ? "Connecté" : "À configurer"}
                </span>
              </div>

              <div className="flex items-center justify-between text-[10px] text-[var(--text-muted)]">
                <span>Projets Dev</span>
                <span
                  className={
                    health?.dev_projects_configured
                      ? "text-emerald-700 dark:text-emerald-400 font-medium"
                      : "text-[var(--text-muted)]"
                  }
                >
                  {health?.dev_projects_configured ? "Connecté" : "Optionnel"}
                </span>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* Zone centrale */}
      <main className="flex-1 min-w-0 flex flex-col overflow-hidden bg-[var(--bg-app)]">
        {children}
      </main>

      {/* Tiroir droit redimensionnable */}
      {inspectorPanel}
    </div>
  );
}
