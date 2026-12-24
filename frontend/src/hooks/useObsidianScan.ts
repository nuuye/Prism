/**
 * Hook global de scan Obsidian (monté dans App.tsx) pour survivre aux
 * changements de page sans jamais perdre la progression ni couper le flux SSE.
 */

import { useCallback, useRef, useState } from "react";
import type {
  AgentEvent,
  LiveInspectorRun,
  ScanProgressEvent,
} from "../types/prism";

interface UseObsidianScanOptions {
  onInspectorUpdate: (run: LiveInspectorRun) => void;
  onRefreshGlobal: () => void;
}

export interface ObsidianScanController {
  isScanning: boolean;
  progress: ScanProgressEvent | null;
  error: string | null;
  folderFilter: string;
  setFolderFilter: (folder: string) => void;
  startScan: (folderOverride?: string) => Promise<void>;
  stopScan: () => void;
}

export function useObsidianScan({
  onInspectorUpdate,
  onRefreshGlobal,
}: UseObsidianScanOptions): ObsidianScanController {
  const [isScanning, setIsScanning] = useState(false);
  const [progress, setProgress] = useState<ScanProgressEvent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [folderFilter, setFolderFilter] = useState("");
  const abortRef = useRef<AbortController | null>(null);

  const stopScan = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsScanning(false);
  }, []);

  const startScan = useCallback(
    async (folderOverride?: string) => {
      if (isScanning) return;
      const targetFolder = (folderOverride ?? folderFilter).trim() || null;

      setIsScanning(true);
      setError(null);
      setProgress(null);

      const controller = new AbortController();
      abortRef.current = controller;
      let liveRun: LiveInspectorRun | null = null;

      const pushInspector = (updater: (cur: LiveInspectorRun) => LiveInspectorRun) => {
        if (!liveRun) return;
        liveRun = updater(liveRun);
        onInspectorUpdate({ ...liveRun, tool_calls: [...liveRun.tool_calls] });
      };

      try {
        const resp = await fetch("/api/scan/obsidian/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            batch_size: 3,
            folder_filter: targetFolder,
          }),
          signal: controller.signal,
        });

        if (!resp.ok || !resp.body) {
          let detail = `HTTP ${resp.status}`;
          try {
            const err = await resp.json();
            if (err?.detail) detail = String(err.detail);
          } catch {
            // ignore
          }
          throw new Error(detail);
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() ?? "";

          for (const frame of frames) {
            let dataStr = "";
            for (const line of frame.split("\n")) {
              if (line.startsWith("data:")) dataStr += line.slice(5).trim();
            }
            if (!dataStr) continue;

            let parsed: AgentEvent | ScanProgressEvent;
            try {
              parsed = JSON.parse(dataStr) as AgentEvent | ScanProgressEvent;
            } catch {
              continue;
            }

            if (parsed.type === "scan_progress") {
              setProgress(parsed);
              if (parsed.status === "error" && parsed.message) {
                setError(parsed.message);
              }
              if (parsed.processed_count > 0 || parsed.status === "completed") {
                onRefreshGlobal();
              }
              continue;
            }

            switch (parsed.type) {
              case "run_start":
                liveRun = {
                  run_id: parsed.run_id,
                  agent_id: parsed.agent_id,
                  provider: parsed.provider,
                  model: parsed.model,
                  is_local: parsed.is_local,
                  started_at: parsed.timestamp,
                  status: "running",
                  thinking: "",
                  tool_calls: [],
                  steps: 1,
                  duration_ms: 0,
                  usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 },
                };
                onInspectorUpdate(liveRun);
                break;
              case "thinking_delta":
                pushInspector((cur) => ({
                  ...cur,
                  steps: Math.max(cur.steps, parsed.step),
                  thinking: cur.thinking + parsed.delta,
                }));
                break;
              case "tool_call":
                pushInspector((cur) => ({
                  ...cur,
                  steps: Math.max(cur.steps, parsed.step),
                  tool_calls: [
                    ...cur.tool_calls,
                    {
                      step: parsed.step,
                      call_id: parsed.call_id,
                      tool_name: parsed.tool_name,
                      arguments: parsed.arguments,
                      status: "running",
                    },
                  ],
                }));
                break;
              case "tool_result":
                pushInspector((cur) => ({
                  ...cur,
                  tool_calls: cur.tool_calls.map((tc) =>
                    tc.call_id === parsed.call_id
                      ? {
                          ...tc,
                          status: parsed.ok ? "ok" : "error",
                          duration_ms: parsed.duration_ms,
                          preview: parsed.preview,
                          error: parsed.error,
                        }
                      : tc
                  ),
                }));
                break;
              case "error":
                pushInspector((cur) => ({
                  ...cur,
                  status: "error",
                  error_message: `[${parsed.code}] ${parsed.message}`,
                }));
                break;
              case "done":
                pushInspector((cur) => ({
                  ...cur,
                  status: parsed.stopped_reason,
                  steps: parsed.steps,
                  duration_ms: parsed.duration_ms,
                  usage: parsed.usage,
                }));
                break;
              default:
                break;
            }
          }
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setError((err as Error).message);
        }
      } finally {
        abortRef.current = null;
        setIsScanning(false);
        onRefreshGlobal();
      }
    },
    [folderFilter, isScanning, onInspectorUpdate, onRefreshGlobal]
  );

  return {
    isScanning,
    progress,
    error,
    folderFilter,
    setFolderFilter,
    startScan,
    stopScan,
  };
}
