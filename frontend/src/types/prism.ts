/**
 * Types TypeScript strictement alignés sur les schémas Pydantic du backend Prism.
 */

export type ProviderName = "ollama" | "gemini" | "groq" | "openrouter";

export type ConceptStatus =
  | "unexplored"
  | "noted_only"
  | "learning"
  | "verified"
  | "stale";

export type NavView = "radar" | "mentor" | "interviewer" | "daily_ops" | "settings";

// ---------------------------------------------------------------------------
// Événements SSE (backend/app/core/events.py)
// ---------------------------------------------------------------------------

export interface UsageStats {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface RunStartEvent {
  type: "run_start";
  run_id: string;
  agent_id: string;
  provider: string;
  model: string;
  is_local: boolean;
  timestamp: string;
}

export interface ThinkingDeltaEvent {
  type: "thinking_delta";
  step: number;
  delta: string;
}

export interface TextDeltaEvent {
  type: "text_delta";
  step: number;
  delta: string;
}

export interface ToolCallEvent {
  type: "tool_call";
  step: number;
  call_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
}

export interface ToolResultEvent {
  type: "tool_result";
  step: number;
  call_id: string;
  tool_name: string;
  ok: boolean;
  duration_ms: number;
  preview: string;
  error?: string | null;
}

export interface ProfileUpdatedEvent {
  type: "profile_updated";
  summary: string;
  changed_concepts: string[];
}

export type DiagramTone = "neutral" | "accent" | "info" | "success" | "warning";

export interface DiagramNodeSpec {
  id: string;
  label: string;
  subtitle?: string;
  detail?: string;
  tone?: DiagramTone;
}

export interface DiagramEdgeSpec {
  source: string;
  target: string;
  label?: string;
  animated?: boolean;
}

export interface DiagramStepSpec {
  title: string;
  summary: string;
  detail?: string;
  badge?: string;
  tone?: DiagramTone;
}

export interface ComparisonColumnSpec {
  title: string;
  badge?: string;
  tone?: DiagramTone;
  points: string[];
  footer?: string;
}

export interface DiagramSpec {
  diagram_type: "flow" | "steps" | "comparison";
  title: string;
  subtitle?: string;
  direction?: "LR" | "TB";
  nodes?: DiagramNodeSpec[];
  edges?: DiagramEdgeSpec[];
  steps?: DiagramStepSpec[];
  columns?: ComparisonColumnSpec[];
}

export interface DiagramEvent {
  type: "diagram";
  step: number;
  call_id: string;
  diagram: DiagramSpec;
}

export interface MessageAttachment {
  type: "diagram";
  diagram: DiagramSpec;
}

export interface ErrorEvent {
  type: "error";
  code: string;
  message: string;
}

export interface DoneEvent {
  type: "done";
  run_id: string;
  agent_id: string;
  final_text: string;
  steps: number;
  duration_ms: number;
  usage: UsageStats;
  stopped_reason: "completed" | "max_steps" | "error";
}

export type AgentEvent =
  | RunStartEvent
  | ThinkingDeltaEvent
  | TextDeltaEvent
  | ToolCallEvent
  | ToolResultEvent
  | ProfileUpdatedEvent
  | DiagramEvent
  | ErrorEvent
  | DoneEvent;

// ---------------------------------------------------------------------------
// Traces & Agent Inspector
// ---------------------------------------------------------------------------

export interface ToolTrace {
  step: number;
  call_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  duration_ms: number;
  preview: string;
  error?: string | null;
}

export interface AgentRunTrace {
  run_id: string;
  conversation_id?: string | null;
  agent_id: string;
  provider: string;
  model: string;
  is_local: boolean;
  started_at: string;
  duration_ms: number;
  steps: number;
  final_text: string;
  stopped_reason: "completed" | "max_steps" | "error";
  usage: UsageStats;
  tool_traces: ToolTrace[];
}

export interface LiveToolCallItem {
  step: number;
  call_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: "running" | "ok" | "error";
  duration_ms?: number;
  preview?: string;
  error?: string | null;
}

export interface LiveInspectorRun {
  run_id: string;
  agent_id: string;
  provider: string;
  model: string;
  is_local: boolean;
  started_at: string;
  status: "running" | "completed" | "max_steps" | "error";
  thinking: string;
  tool_calls: LiveToolCallItem[];
  steps: number;
  duration_ms: number;
  usage: UsageStats;
  error_message?: string;
}

// ---------------------------------------------------------------------------
// Agents, Conversations & Messages
// ---------------------------------------------------------------------------

export interface AgentInfo {
  id: string;
  display_name: string;
  description: string;
  allowed_tools: string[];
  local_only: boolean;
  thinking_mode: string;
  provider: ProviderName;
  model: string;
}

export interface ConversationSummary {
  id: string;
  agent_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  streaming?: boolean;
  error?: string;
  diagrams?: DiagramSpec[];
}

// ---------------------------------------------------------------------------
// Profil, Taxonomie IA & Scans
// ---------------------------------------------------------------------------

export interface TaxonomyCategory {
  id: string;
  label: string;
  description: string;
}

export interface RoadmapConceptView {
  id: string;
  label: string;
  category: string;
  difficulty: number;
  prerequisites: string[];
  summary: string;
  status: ConceptStatus;
  has_obsidian_notes: boolean;
  obsidian_sources: string[];
  understanding_score: number;
  test_count: number;
  last_tested_at: string | null;
  identified_gaps: string[];
  key_takeaways: string[];
  prerequisites_met: boolean;
}

export interface RecommendedConcept {
  id: string;
  label: string;
  category: string;
  difficulty: number;
  status: ConceptStatus;
  reason: string;
  summary: string;
}

export interface RoadmapOverview {
  categories: TaxonomyCategory[];
  concepts: RoadmapConceptView[];
  recommendations: RecommendedConcept[];
  stats: Record<ConceptStatus, number>;
}

export interface DevProjectSummary {
  name: string;
  path_name: string;
  stack: string[];
  dependencies: string[];
  has_readme: boolean;
  readme_excerpt: string;
  top_level_entries: string[];
  recent_commits: string[];
  last_scanned_at: string;
}

export interface VaultNoteIndexEntry {
  sha256: string;
  last_indexed_at: string;
  title: string;
  category: string;
  tags: string[];
  wikilinks: string[];
  extracted_concepts: string[];
}

export interface ConceptProfile {
  label: string;
  category: string;
  status: ConceptStatus;
  has_obsidian_notes: boolean;
  obsidian_sources: string[];
  understanding_score: number;
  last_tested_at: string | null;
  test_count: number;
  identified_gaps: string[];
  key_takeaways: string[];
}

export interface KnowledgeProfile {
  version: string;
  updated_at: string;
  vault_index: Record<string, VaultNoteIndexEntry>;
  concepts: Record<string, ConceptProfile>;
  dev_projects: Record<string, DevProjectSummary>;
  excluded_notes?: string[];
}

export interface ScanProgressEvent {
  type: "scan_progress";
  status: "running" | "completed" | "error";
  batch_index: number;
  total_batches: number;
  processed_count: number;
  total_to_process: number;
  unchanged_count: number;
  total_vault_notes: number;
  skipped_unreadable_count: number;
  extracted_concepts: string[];
  current_batch_notes: string[];
  message?: string | null;
}

export interface ObsidianScanReport {
  total_vault_notes: number;
  unchanged_notes: number;
  deleted_notes: string[];
  skipped_unreadable_notes: string[];
  processed_notes: string[];
  remaining_changed_notes: number;
  extracted_concepts: string[];
  used_llm: boolean;
  run_id: string | null;
  stopped_reason: string;
  duration_ms: number;
  usage: UsageStats;
}

export interface DevProjectsScanReport {
  projects_count: number;
  projects: DevProjectSummary[];
}

// ---------------------------------------------------------------------------
// Paramètres & Santé
// ---------------------------------------------------------------------------

export interface AgentRouteConfig {
  provider: ProviderName;
  model: string;
}

export interface ProvidersStatus {
  has_gemini_key: boolean;
  has_groq_key: boolean;
  has_openrouter_key: boolean;
  ollama_base_url: string;
  ollama_default_model: string;
  gemini_default_model: string;
  groq_default_model: string;
  openrouter_default_model: string;
}

export interface SettingsResponse {
  obsidian_vault_path: string;
  obsidian_inbox_subdir: string;
  obsidian_exclude_dirs: string;
  obsidian_folders: string[];
  dev_projects_path: string;
  dev_projects_exclude: string;
  docs_folder_path: string;
  running_in_docker: boolean;
  providers: ProvidersStatus;
  agent_routes: Record<string, AgentRouteConfig>;
}

export interface SettingsUpdatePayload {
  obsidian_vault_path?: string;
  obsidian_inbox_subdir?: string;
  obsidian_exclude_dirs?: string;
  dev_projects_path?: string;
  dev_projects_exclude?: string;
  docs_folder_path?: string;
  ollama_base_url?: string;
  ollama_default_model?: string;
  agent_routes?: Record<string, AgentRouteConfig>;
}

export interface HealthResponse {
  status: string;
  app: string;
  ollama: {
    reachable: boolean;
    base_url: string;
    models: string[];
  };
  obsidian_configured: boolean;
  dev_projects_configured: boolean;
}
