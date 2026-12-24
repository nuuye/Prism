import { useCallback, useEffect, useState } from "react";
import { AgentInspector } from "./components/AgentInspector";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Layout } from "./components/Layout";
import { useObsidianScan } from "./hooks/useObsidianScan";
import { api } from "./lib/api";
import { DailyAskPage } from "./pages/DailyAskPage";
import { InterviewerPage } from "./pages/InterviewerPage";
import { MentorPage } from "./pages/MentorPage";
import { RadarPage } from "./pages/RadarPage";
import { SettingsPage } from "./pages/SettingsPage";
import type {
  AgentRunTrace,
  HealthResponse,
  LiveInspectorRun,
  NavView,
  RoadmapOverview,
} from "./types/prism";

const THEME_STORAGE_KEY = "prism-theme";
const SIDEBAR_STORAGE_KEY = "prism-sidebar-collapsed";

export function App() {
  const [activeView, setActiveView] = useState<NavView>("radar");
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    return saved === "dark" ? "dark" : "light";
  });
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true";
  });
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [roadmap, setRoadmap] = useState<RoadmapOverview | null>(null);
  const [liveRun, setLiveRun] = useState<LiveInspectorRun | null>(null);
  const [traces, setTraces] = useState<AgentRunTrace[]>([]);
  const [pendingMentorPrompt, setPendingMentorPrompt] = useState<string | null>(null);
  const [handoffTopic, setHandoffTopic] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  useEffect(() => {
    window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(sidebarCollapsed));
  }, [sidebarCollapsed]);

  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await api.getHealth());
    } catch {
      setHealth(null);
    }
  }, []);

  const refreshRoadmap = useCallback(async () => {
    try {
      setRoadmap(await api.getRoadmap(3));
    } catch {
      // backend may be offline
    }
  }, []);

  const refreshTraces = useCallback(async () => {
    try {
      setTraces(await api.listTraces(undefined, 25));
    } catch {
      // ignore
    }
  }, []);

  const refreshAll = useCallback(() => {
    void refreshHealth();
    void refreshRoadmap();
    void refreshTraces();
  }, [refreshHealth, refreshRoadmap, refreshTraces]);

  const obsidianScan = useObsidianScan({
    onInspectorUpdate: setLiveRun,
    onRefreshGlobal: refreshAll,
  });

  useEffect(() => {
    refreshAll();
    const timer = window.setInterval(() => {
      void refreshHealth();
    }, 15000);
    return () => window.clearInterval(timer);
  }, [refreshAll, refreshHealth]);

  const handleExploreWithMentor = (prompt: string) => {
    setPendingMentorPrompt(prompt);
    setActiveView("mentor");
  };

  const handleHandoffToInterviewer = (topic: string) => {
    setHandoffTopic(topic);
    setActiveView("interviewer");
  };

  return (
    <Layout
      activeView={activeView}
      onSelectView={setActiveView}
      health={health}
      theme={theme}
      onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
      sidebarCollapsed={sidebarCollapsed}
      onToggleSidebar={() => setSidebarCollapsed((c) => !c)}
      inspectorOpen={inspectorOpen}
      onToggleInspector={() => setInspectorOpen((o) => !o)}
      activeScanLabel={
        obsidianScan.isScanning
          ? obsidianScan.progress && obsidianScan.progress.total_to_process > 0
            ? `Scan ${obsidianScan.progress.processed_count}/${obsidianScan.progress.total_to_process}`
            : "Scan en cours…"
          : null
      }
      inspectorPanel={
        <AgentInspector
          open={inspectorOpen}
          onClose={() => setInspectorOpen(false)}
          liveRun={liveRun}
          traces={traces}
          onRefreshTraces={() => void refreshTraces()}
        />
      }
    >
      <ErrorBoundary resetKey={activeView}>
        {activeView === "radar" && (
          <RadarPage
            roadmap={roadmap}
            onRefreshRoadmap={refreshRoadmap}
            onExploreWithMentor={handleExploreWithMentor}
            onHandoffToInterviewer={handleHandoffToInterviewer}
            onOpenSettings={() => setActiveView("settings")}
          />
        )}

        {activeView === "mentor" && (
          <MentorPage
            pendingPrompt={pendingMentorPrompt}
            onConsumePendingPrompt={() => setPendingMentorPrompt(null)}
            onInspectorUpdate={setLiveRun}
            onRunFinished={() => {
              void refreshTraces();
              void refreshRoadmap();
            }}
            onHandoffToInterviewer={handleHandoffToInterviewer}
          />
        )}

        {activeView === "interviewer" && (
          <InterviewerPage
            handoffTopic={handoffTopic}
            onClearHandoff={() => setHandoffTopic(null)}
          />
        )}

        {activeView === "daily_ops" && <DailyAskPage />}

        {activeView === "settings" && (
          <SettingsPage
            health={health}
            onRefreshGlobal={refreshAll}
            obsidianScan={obsidianScan}
          />
        )}
      </ErrorBoundary>
    </Layout>
  );
}

export default App;
