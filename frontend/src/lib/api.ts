/**
 * Client HTTP REST typé vers l'API FastAPI Prism (`/api/*`).
 */

import type {
  AgentInfo,
  AgentRunTrace,
  ConversationSummary,
  DevProjectsScanReport,
  HealthResponse,
  KnowledgeProfile,
  ObsidianScanReport,
  RoadmapOverview,
  SettingsResponse,
  SettingsUpdatePayload,
} from "../types/prism";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  getHealth: () => requestJson<HealthResponse>("/api/health"),

  getAgents: () => requestJson<AgentInfo[]>("/api/agents"),

  getRoadmap: (limit = 3) =>
    requestJson<RoadmapOverview>(`/api/roadmap?limit=${limit}`),

  getProfile: () => requestJson<KnowledgeProfile>("/api/profile"),

  getSettings: () => requestJson<SettingsResponse>("/api/settings"),

  updateSettings: (payload: SettingsUpdatePayload) =>
    requestJson<SettingsResponse>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  scanObsidian: (opts?: {
    max_notes?: number;
    folder_filter?: string | null;
    use_llm?: boolean;
  }) =>
    requestJson<ObsidianScanReport>("/api/scan/obsidian", {
      method: "POST",
      body: JSON.stringify({
        max_notes: opts?.max_notes ?? 8,
        folder_filter: opts?.folder_filter ?? null,
        use_llm: opts?.use_llm ?? true,
      }),
    }),

  scanDevProjects: () =>
    requestJson<DevProjectsScanReport>("/api/scan/projects", {
      method: "POST",
    }),

  saveObsidianDraft: (filename: string, content: string, overwrite = false) =>
    requestJson<{ saved: boolean; rel_path: string }>("/api/obsidian/draft", {
      method: "POST",
      body: JSON.stringify({ filename, content, overwrite }),
    }),

  listConversations: (agentId?: string) => {
    const qs = agentId ? `?agent_id=${encodeURIComponent(agentId)}` : "";
    return requestJson<ConversationSummary[]>(`/api/conversations${qs}`);
  },

  getConversationMessages: (conversationId: string) =>
    requestJson<{
      conversation: ConversationSummary;
      messages: Array<{
        id: number;
        conversation_id: string;
        role: "user" | "assistant";
        content: string;
        created_at: string;
      }>;
    }>(`/api/conversations/${encodeURIComponent(conversationId)}/messages`),

  deleteConversation: (conversationId: string) =>
    requestJson<{ deleted: boolean }>(
      `/api/conversations/${encodeURIComponent(conversationId)}`,
      { method: "DELETE" }
    ),

  listTraces: (agentId?: string, limit = 25) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (agentId) params.set("agent_id", agentId);
    return requestJson<AgentRunTrace[]>(`/api/traces?${params.toString()}`);
  },

  deleteTrace: (runId: string) =>
    requestJson<{ deleted: boolean }>(`/api/traces/${encodeURIComponent(runId)}`, {
      method: "DELETE",
    }),

  clearTraces: (agentId?: string) => {
    const qs = agentId ? `?agent_id=${encodeURIComponent(agentId)}` : "";
    return requestJson<{ deleted_count: number }>(`/api/traces${qs}`, {
      method: "DELETE",
    });
  },
};
