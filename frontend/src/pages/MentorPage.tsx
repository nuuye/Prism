/**
 * Page dédiée — Chat Mentor
 *
 * - Panneau latéral repliable d'historique des conversations (navigation + suppression inline)
 * - Fil de discussion centré et épuré avec l'agent `mentor`
 * - Sauvegarde de brouillons dans Obsidian (`Inbox/`) et handoff vers l'Interviewer
 */

import { useEffect, useRef, useState } from "react";
import {
  Check,
  FilePlus2,
  GraduationCap,
  History,
  Loader2,
  MessageSquare,
  MessageSquarePlus,
  Search,
  Send,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { MarkdownMessage } from "../components/MarkdownMessage";
import { VisualDiagramCard } from "../components/VisualDiagramCard";
import { useAgentStream } from "../hooks/useAgentStream";
import { api } from "../lib/api";
import type { ConversationSummary, LiveInspectorRun } from "../types/prism";

interface MentorPageProps {
  pendingPrompt: string | null;
  onConsumePendingPrompt: () => void;
  onInspectorUpdate: (run: LiveInspectorRun) => void;
  onRunFinished: () => void;
  onHandoffToInterviewer: (topic: string) => void;
}

const STARTER_PROMPTS = [
  "Fais un bilan de mon profil et propose-moi ma prochaine étape IA.",
  "Explique-moi avec un schéma comment fonctionne l'Agent Harness de Prism.",
  "Compare visuellement les quantifications Q4, Q6 et FP16 sur Ollama.",
];

const HISTORY_STORAGE_KEY = "prism-mentor-history-open";

function formatShortDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const isSameDay =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate();

  if (isSameDay) {
    return date.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
}

export function MentorPage({
  pendingPrompt,
  onConsumePendingPrompt,
  onInspectorUpdate,
  onRunFinished,
  onHandoffToInterviewer,
}: MentorPageProps) {
  const [input, setInput] = useState("");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [historyOpen, setHistoryOpen] = useState<boolean>(() => {
    const saved = window.localStorage.getItem(HISTORY_STORAGE_KEY);
    return saved === null ? true : saved === "true";
  });
  const [historySearch, setHistorySearch] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const [draftMsgId, setDraftMsgId] = useState<string | null>(null);
  const [draftFilename, setDraftFilename] = useState("");
  const [draftSaving, setDraftSaving] = useState(false);
  const [draftFeedback, setDraftFeedback] = useState<Record<string, string>>({});

  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const loadConversationsList = async () => {
    try {
      const list = await api.listConversations("mentor");
      setConversations(list);
    } catch {
      // backend may be starting
    }
  };

  const {
    conversationId,
    messages,
    isStreaming,
    sendMessage,
    stop,
    loadConversation,
    resetConversation,
  } = useAgentStream({
    agentId: "mentor",
    onInspectorUpdate,
    onRunFinished: () => {
      onRunFinished();
      void loadConversationsList();
    },
  });

  useEffect(() => {
    window.localStorage.setItem(HISTORY_STORAGE_KEY, String(historyOpen));
  }, [historyOpen]);

  useEffect(() => {
    void loadConversationsList();
  }, []);

  // Déclenche automatiquement un prompt envoyé depuis la page Radar IA
  useEffect(() => {
    if (pendingPrompt && !isStreaming) {
      const text = pendingPrompt;
      onConsumePendingPrompt();
      void sendMessage(text);
    }
  }, [pendingPrompt, isStreaming, onConsumePendingPrompt, sendMessage]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSend = () => {
    if (!input.trim() || isStreaming) return;
    const text = input;
    setInput("");
    void sendMessage(text);
  };

  const handleDeleteConversation = async (id: string) => {
    if (deletingId) return;
    setDeletingId(id);
    try {
      await api.deleteConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (conversationId === id) {
        resetConversation();
      }
      setConfirmDeleteId(null);
    } catch {
      // ignore
    } finally {
      setDeletingId(null);
    }
  };

  const handleSaveDraft = async (msgId: string, content: string) => {
    if (!draftFilename.trim() || draftSaving) return;
    setDraftSaving(true);
    try {
      const res = await api.saveObsidianDraft(draftFilename.trim(), content, false);
      setDraftFeedback((prev) => ({ ...prev, [msgId]: `Sauvegardé : ${res.rel_path}` }));
      setDraftMsgId(null);
      setDraftFilename("");
    } catch (err) {
      setDraftFeedback((prev) => ({
        ...prev,
        [msgId]: `Erreur : ${(err as Error).message}`,
      }));
    } finally {
      setDraftSaving(false);
    }
  };

  const activeConv = conversations.find((c) => c.id === conversationId) ?? null;
  const filteredConversations = conversations.filter((c) => {
    const q = historySearch.trim().toLowerCase();
    return !q || c.title.toLowerCase().includes(q);
  });

  return (
    <div className="flex h-full overflow-hidden">
      {/* Tiroir gauche d'historique des conversations */}
      <aside
        style={{ width: historyOpen ? 256 : 0 }}
        aria-hidden={!historyOpen}
        className={`shrink-0 bg-[var(--bg-sidebar)]/65 h-full overflow-hidden transition-[width,opacity] duration-200 ease-out ${
          historyOpen
            ? "opacity-100 border-r border-[var(--border-subtle)]"
            : "opacity-0 border-r-0 pointer-events-none"
        }`}
      >
        <div className="w-64 h-full flex flex-col">
          <div className="h-14 px-3 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 shrink-0">
            <span className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
              <History className="w-3.5 h-3.5 text-[var(--accent)]" />
              Conversations ({conversations.length})
            </span>
            <button
              onClick={() => {
                resetConversation();
                setConfirmDeleteId(null);
              }}
              title="Nouvelle discussion"
              className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] hover:bg-[var(--accent-hover)] px-2.5 py-1 text-[11px] font-medium text-white transition"
            >
              <MessageSquarePlus className="w-3 h-3" />
              Nouveau
            </button>
          </div>

          {conversations.length > 4 && (
            <div className="px-2.5 pt-2.5 pb-1 shrink-0">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={historySearch}
                  onChange={(e) => setHistorySearch(e.target.value)}
                  placeholder="Filtrer…"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] pl-8 pr-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent)] focus:outline-none"
                />
              </div>
            </div>
          )}

          <div className="flex-1 overflow-y-auto p-2 space-y-1">
            {filteredConversations.length === 0 ? (
              <div className="px-3 py-8 text-center text-xs text-[var(--text-muted)]">
                {conversations.length === 0
                  ? "Aucune conversation enregistrée."
                  : "Aucun résultat pour ce filtre."}
              </div>
            ) : (
              filteredConversations.map((conv) => {
                const isActive = conv.id === conversationId;
                const isConfirming = confirmDeleteId === conv.id;
                const isDeleting = deletingId === conv.id;

                return (
                  <div
                    key={conv.id}
                    className={`group rounded-xl border transition ${
                      isActive
                        ? "bg-[var(--accent-soft)] border-[var(--accent-border)]"
                        : "bg-transparent border-transparent hover:bg-[var(--bg-subtle)]/75 hover:border-[var(--border-subtle)]"
                    }`}
                  >
                    {isConfirming ? (
                      <div className="px-2.5 py-2 flex items-center justify-between gap-2">
                        <span className="text-[11px] font-medium text-rose-700 dark:text-rose-300 truncate">
                          Supprimer ?
                        </span>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            onClick={() => void handleDeleteConversation(conv.id)}
                            disabled={isDeleting}
                            className="inline-flex items-center gap-1 rounded-md bg-rose-600 hover:bg-rose-500 px-2 py-1 text-[10px] font-medium text-white transition disabled:opacity-50"
                            title="Confirmer la suppression"
                          >
                            {isDeleting ? (
                              <Loader2 className="w-3 h-3 animate-spin" />
                            ) : (
                              <Check className="w-3 h-3" />
                            )}
                            Oui
                          </button>
                          <button
                            onClick={() => setConfirmDeleteId(null)}
                            className="p-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition"
                            title="Annuler"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center gap-1 pr-1.5">
                        <button
                          onClick={() => {
                            setConfirmDeleteId(null);
                            void loadConversation(conv.id);
                          }}
                          className="flex-1 min-w-0 text-left px-2.5 py-2"
                        >
                          <div
                            className={`text-xs truncate ${
                              isActive
                                ? "font-semibold text-[var(--accent-text)]"
                                : "font-medium text-[var(--text-primary)]"
                            }`}
                          >
                            {conv.title}
                          </div>
                          <div className="mt-0.5 flex items-center gap-1.5 text-[10px] text-[var(--text-muted)]">
                            <span>{formatShortDate(conv.updated_at)}</span>
                            <span>·</span>
                            <span>{conv.message_count} msg</span>
                          </div>
                        </button>

                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDeleteId(conv.id);
                          }}
                          title="Supprimer cette conversation"
                          className={`p-1.5 rounded-lg text-[var(--text-muted)] hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 transition shrink-0 ${
                            isActive
                              ? "opacity-80 hover:opacity-100"
                              : "opacity-0 group-hover:opacity-100 focus:opacity-100"
                          }`}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </aside>

      {/* Colonne principale de chat */}
      <div className="flex-1 min-w-0 flex flex-col h-full overflow-hidden">
        {/* En-tête minimaliste */}
        <header className="h-14 px-5 border-b border-[var(--border-subtle)] flex items-center justify-between gap-3 shrink-0 bg-[var(--bg-app)]">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              onClick={() => setHistoryOpen((o) => !o)}
              title={historyOpen ? "Masquer l'historique" : "Afficher l'historique"}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition shrink-0 ${
                historyOpen
                  ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-text)]"
                  : "bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <History className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Historique</span>
            </button>

            <MessageSquare className="w-4 h-4 text-[var(--accent)] shrink-0" />
            <h1 className="text-sm font-semibold text-[var(--text-primary)] truncate">
              {activeConv ? activeConv.title : "Mentor"}
            </h1>
          </div>

          <button
            onClick={() => {
              resetConversation();
              setConfirmDeleteId(null);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] px-3 py-1.5 text-xs font-medium text-[var(--text-primary)] transition shrink-0"
            title="Nouvelle discussion"
          >
            <MessageSquarePlus className="w-3.5 h-3.5 text-[var(--accent)]" />
            Nouveau
          </button>
        </header>

        {/* Fil de discussion centré */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          {messages.length === 0 ? (
            <div className="max-w-xl mx-auto flex flex-col items-center justify-center min-h-[60vh] text-center space-y-5">
              <img
                src="/prism-logo.png"
                alt="Prism"
                className="w-16 h-16 object-contain drop-shadow-sm"
              />
              <div className="space-y-1.5">
                <h2 className="text-lg font-semibold text-[var(--text-primary)]">
                  Que veux-tu explorer aujourd&apos;hui ?
                </h2>
                <p className="text-xs text-[var(--text-secondary)] leading-relaxed max-w-md mx-auto">
                  Mentor s&apos;appuie sur tes notes Obsidian, tes projets locaux et
                  la roadmap IA pour te guider sans répéter ce que tu maîtrises déjà.
                </p>
              </div>

              <div className="w-full grid grid-cols-1 gap-2 pt-2">
                {STARTER_PROMPTS.map((suggestion) => (
                  <button
                    key={suggestion}
                    onClick={() => void sendMessage(suggestion)}
                    className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--accent-border)] hover:bg-[var(--accent-soft)]/50 px-4 py-3 text-xs text-[var(--text-primary)] text-left transition"
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto space-y-5">
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${
                    msg.role === "user" ? "justify-end" : "justify-start"
                  }`}
                >
                  <div
                    className={`rounded-2xl px-4 py-3.5 ${
                      msg.role === "user"
                        ? "bg-[var(--accent)] text-white text-sm max-w-[82%] shadow-xs"
                        : "bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-primary)] w-full shadow-xs"
                    }`}
                  >
                    {msg.role === "user" ? (
                      <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                    ) : (
                      <>
                        {msg.diagrams && msg.diagrams.length > 0 && (
                          <div className="space-y-3 mb-2">
                            {msg.diagrams.map((diagram, dIdx) => (
                              <VisualDiagramCard
                                key={`${msg.id}_diag_${dIdx}`}
                                diagram={diagram}
                              />
                            ))}
                          </div>
                        )}

                        {msg.content ? (
                          <MarkdownMessage content={msg.content} />
                        ) : msg.streaming ? (
                          <div className="flex items-center gap-2 text-xs text-[var(--text-muted)] py-1">
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--accent)]" />
                            Le Mentor consulte tes outils et prépare sa réponse…
                          </div>
                        ) : null}

                        {msg.error && (
                          <div className="mt-2.5 rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-200">
                            {msg.error}
                          </div>
                        )}

                        {!msg.streaming && msg.content && (
                          <div className="mt-3.5 pt-3 border-t border-[var(--border-subtle)] space-y-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                onClick={() => {
                                  setDraftMsgId(draftMsgId === msg.id ? null : msg.id);
                                  setDraftFilename(
                                    `mentor-${new Date().toISOString().slice(0, 10)}`
                                  );
                                }}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] hover:border-[var(--border-strong)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition"
                              >
                                <FilePlus2 className="w-3.5 h-3.5 text-[var(--accent)]" />
                                Brouillon Obsidian (Inbox/)
                              </button>

                              <button
                                onClick={() =>
                                  onHandoffToInterviewer(
                                    msg.content.slice(0, 140).replace(/\n+/g, " ")
                                  )
                                }
                                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] hover:brightness-95 px-2.5 py-1.5 text-[11px] font-medium text-[var(--accent-text)] transition"
                              >
                                <GraduationCap className="w-3.5 h-3.5" />
                                Me tester dessus
                              </button>
                            </div>

                            {draftMsgId === msg.id && (
                              <div className="flex items-center gap-2 pt-1">
                                <input
                                  type="text"
                                  value={draftFilename}
                                  onChange={(e) => setDraftFilename(e.target.value)}
                                  placeholder="nom-de-la-note.md"
                                  className="flex-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-app)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                                />
                                <button
                                  onClick={() =>
                                    void handleSaveDraft(msg.id, msg.content)
                                  }
                                  disabled={draftSaving}
                                  className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] hover:bg-[var(--accent-hover)] px-3 py-1.5 text-xs font-medium text-white transition disabled:opacity-50"
                                >
                                  {draftSaving ? (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                  ) : (
                                    <Check className="w-3.5 h-3.5" />
                                  )}
                                  Enregistrer
                                </button>
                              </div>
                            )}

                            {draftFeedback[msg.id] && (
                              <div className="text-[11px] text-emerald-700 dark:text-emerald-300 font-medium">
                                {draftFeedback[msg.id]}
                              </div>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
              ))}
              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* Zone de saisie */}
        <div className="px-6 py-4 border-t border-[var(--border-subtle)] bg-[var(--bg-app)] shrink-0">
          <div className="max-w-3xl mx-auto flex items-end gap-2.5">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              rows={1}
              placeholder="Pose une question à Mentor…"
              className="flex-1 resize-none rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2.5 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent)] focus:outline-none max-h-36 shadow-xs"
            />
            {isStreaming ? (
              <button
                onClick={stop}
                className="h-10 px-4 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-medium inline-flex items-center gap-1.5 transition shrink-0"
              >
                <Square className="w-3.5 h-3.5" />
                Stop
              </button>
            ) : (
              <button
                onClick={handleSend}
                disabled={!input.trim()}
                className="h-10 px-4 rounded-xl bg-[var(--accent)] hover:bg-[var(--accent-hover)] disabled:opacity-40 text-white text-xs font-medium inline-flex items-center gap-1.5 transition shrink-0"
              >
                <Send className="w-3.5 h-3.5" />
                Envoyer
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
