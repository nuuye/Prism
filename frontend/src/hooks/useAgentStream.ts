/**
 * Hook React de consommation SSE en temps réel (`POST /api/agents/{id}/chat`).
 *
 * Alimente simultanément :
 * 1. Le fil de messages du chat (tokens streamés en direct).
 * 2. Le tiroir `Agent Inspector` (pensées, appels d'outils, durées ms, tokens).
 */

import { useCallback, useRef, useState } from "react";
import { api } from "../lib/api";
import type {
  AgentEvent,
  ChatMessage,
  LiveInspectorRun,
  ProviderName,
} from "../types/prism";

interface UseAgentStreamOptions {
  agentId: string;
  onInspectorUpdate: (run: LiveInspectorRun) => void;
  onRunFinished?: () => void;
}

export function useAgentStream({
  agentId,
  onInspectorUpdate,
  onRunFinished,
}: UseAgentStreamOptions) {
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const stop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
  }, []);

  const resetConversation = useCallback(() => {
    stop();
    setConversationId(null);
    setMessages([]);
  }, [stop]);

  const loadConversation = useCallback(
    async (convId: string) => {
      stop();
      const data = await api.getConversationMessages(convId);
      setConversationId(convId);
      setMessages(
        data.messages.map((m) => ({
          id: `msg_${m.id}`,
          role: m.role,
          content: m.content,
          created_at: m.created_at,
          diagrams: (m.attachments ?? [])
            .filter((a) => a.type === "diagram" && a.diagram)
            .map((a) => a.diagram),
        }))
      );
    },
    [stop]
  );

  const sendMessage = useCallback(
    async (
      text: string,
      overrides?: { provider?: ProviderName; model?: string }
    ) => {
      const trimmed = text.trim();
      if (!trimmed || isStreaming) return;

      const userMsgId = `u_${Date.now()}`;
      const assistantMsgId = `a_${Date.now() + 1}`;

      setMessages((prev) => [
        ...prev,
        { id: userMsgId, role: "user", content: trimmed },
        { id: assistantMsgId, role: "assistant", content: "", streaming: true },
      ]);
      setIsStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;

      let liveRun: LiveInspectorRun | null = null;

      const pushInspector = (updater: (cur: LiveInspectorRun) => LiveInspectorRun) => {
        if (!liveRun) return;
        liveRun = updater(liveRun);
        onInspectorUpdate({ ...liveRun, tool_calls: [...liveRun.tool_calls] });
      };

      try {
        const resp = await fetch(`/api/agents/${encodeURIComponent(agentId)}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: trimmed,
            conversation_id: conversationId,
            provider: overrides?.provider ?? null,
            model: overrides?.model ?? null,
          }),
          signal: controller.signal,
        });

        if (!resp.ok || !resp.body) {
          throw new Error(`Erreur serveur HTTP ${resp.status}`);
        }

        const headerConvId = resp.headers.get("X-Conversation-Id");
        if (headerConvId) {
          setConversationId(headerConvId);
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
            const event = parseSseFrame(frame);
            if (!event) continue;

            switch (event.type) {
              case "run_start": {
                liveRun = {
                  run_id: event.run_id,
                  agent_id: event.agent_id,
                  provider: event.provider,
                  model: event.model,
                  is_local: event.is_local,
                  started_at: event.timestamp,
                  status: "running",
                  thinking: "",
                  tool_calls: [],
                  steps: 1,
                  duration_ms: 0,
                  usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 },
                };
                onInspectorUpdate(liveRun);
                break;
              }
              case "thinking_delta": {
                pushInspector((cur) => ({
                  ...cur,
                  steps: Math.max(cur.steps, event.step),
                  thinking: cur.thinking + event.delta,
                }));
                break;
              }
              case "text_delta": {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? { ...m, content: m.content + event.delta }
                      : m
                  )
                );
                break;
              }
              case "tool_call": {
                // Si le modèle a écrit du texte de réflexion avant d'appeler un outil,
                // on l'envoie dans l'Inspector et on garde la bulle de réponse propre.
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId && m.content
                      ? { ...m, content: "" }
                      : m
                  )
                );
                pushInspector((cur) => ({
                  ...cur,
                  steps: Math.max(cur.steps, event.step),
                  tool_calls: [
                    ...cur.tool_calls,
                    {
                      step: event.step,
                      call_id: event.call_id,
                      tool_name: event.tool_name,
                      arguments: event.arguments,
                      status: "running",
                    },
                  ],
                }));
                break;
              }
              case "tool_result": {
                pushInspector((cur) => ({
                  ...cur,
                  tool_calls: cur.tool_calls.map((tc) =>
                    tc.call_id === event.call_id
                      ? {
                          ...tc,
                          status: event.ok ? "ok" : "error",
                          duration_ms: event.duration_ms,
                          preview: event.preview,
                          error: event.error,
                        }
                      : tc
                  ),
                }));
                break;
              }
              case "diagram": {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? {
                          ...m,
                          diagrams: [...(m.diagrams ?? []), event.diagram],
                        }
                      : m
                  )
                );
                break;
              }
              case "error": {
                if (liveRun) {
                  pushInspector((cur) => ({
                    ...cur,
                    status: "error",
                    error_message: `[${event.code}] ${event.message}`,
                  }));
                }
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? { ...m, error: `[${event.code}] ${event.message}` }
                      : m
                  )
                );
                break;
              }
              case "done": {
                pushInspector((cur) => ({
                  ...cur,
                  status: event.stopped_reason,
                  steps: event.steps,
                  duration_ms: event.duration_ms,
                  usage: event.usage,
                }));
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? {
                          ...m,
                          content: event.final_text || m.content,
                          streaming: false,
                        }
                      : m
                  )
                );
                break;
              }
              default:
                break;
            }
          }
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          const errMsg = (err as Error).message || "Erreur inconnue";
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? { ...m, streaming: false, error: errMsg }
                : m
            )
          );
          if (liveRun) {
            pushInspector((cur) => ({
              ...cur,
              status: "error",
              error_message: errMsg,
            }));
          }
        } else {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId ? { ...m, streaming: false } : m
            )
          );
        }
      } finally {
        setIsStreaming(false);
        abortRef.current = null;
        onRunFinished?.();
      }
    },
    [agentId, conversationId, isStreaming, onInspectorUpdate, onRunFinished]
  );

  return {
    conversationId,
    messages,
    isStreaming,
    sendMessage,
    stop,
    loadConversation,
    resetConversation,
  };
}

function parseSseFrame(frame: string): AgentEvent | null {
  let dataStr = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("data:")) {
      dataStr += line.slice(5).trim();
    }
  }
  if (!dataStr) return null;
  try {
    return JSON.parse(dataStr) as AgentEvent;
  } catch {
    return null;
  }
}
