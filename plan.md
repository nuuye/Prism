# Plan d'Architecture & Spécifications — Second Brain Multi-Agents

> **Document destiné à servir de référence complète d'implémentation.**
> **Objectif double :**
> 1. Construire un **Second Brain** personnel doté d'une interface graphique moderne (« vrai produit »).
> 2. Servir de **terrain d'apprentissage pratique sur l'IA agentique** : *agent harnesses*, tool calling, mémoire structurée, architecture multi-agents, RAG hybride et évaluations (*evals*).

---

## 1. Contexte, Contraintes & Principes Directeurs

### 1.1 Profil développeur & philosophie de code
- **Compétences existantes :** React, Node.js, Spring, scripts Python.
- **Répartition de l'effort :**
  - Le **Frontend (React + TypeScript)** et la plomberie standard doivent être propres mais peuvent être générés rapidement.
  - Le **Cœur IA en Python (`backend/core/`, `backend/memory/`, `backend/evals/`)** doit être **limpide, modulaire, typé et pédagogique** : **pas de framework agentique opaque** (type LangChain/CrewAI) en V1. On implémente notre propre `AgentRunner` (harness maison) pour comprendre chaque étape (boucle, injection de contexte, tool calling, gestion d'erreurs, streaming).

### 1.2 Contraintes matérielles, financières & confidentialité
- **Machine cible :** MacBook Pro **M3 — 18 Go de RAM unifiée**.
  - Budget mémoire à respecter : ne pas charger plusieurs gros modèles en même temps. Un `qwen3:14b` (Q4) consomme ~9–10 Go ; garder les embeddings légers (~0,5–1 Go) et éviter Docker ou bases lourdes.
- **Budget : 0 €**
  - Local gratuit via **Ollama** (`qwen3:14b`, avec contrôle du mode `think` / `no_think`).
  - Cloud gratuit (free tiers) : **Google AI Studio (Gemini API)**, **Groq**, **OpenRouter (`:free`)**.
- **Confidentialité stricte (Séparation des flux) :**
  - **Données personnelles (`Documents`, `Gmail`) → 100 % Local uniquement (Ollama)**. Aucune donnée personnelle ne quitte le Mac.
  - **Notes techniques (`Obsidian`) → Cloud gratuit autorisé** (ou local au choix), avec routage configurable par agent dans l'UI.

---

## 2. Stack Technique

### Backend (Python 3.11+)
- **API & Streaming :** `FastAPI` + `Uvicorn` + **SSE (Server-Sent Events)** pour streamer tokens et traces d'agents en temps réel.
- **Validation & Contrats :** `Pydantic v2` (schémas d'outils, validation JSON stricte, configuration).
- **Base de données & Recherche hybride (zéro serveur externe) :**
  - `SQLite` : stockage relationnel (sessions, traces, métadonnées) + **FTS5** (recherche plein texte BM25 pour numéros de facture, noms exacts, termes techniques).
  - Vecteurs locaux embarqués : `sqlite-vec` ou `LanceDB` (stockage sur disque dans `./data/`).
- **Connecteurs & Parsing :**
  - Obsidian : lecture directe du vault Markdown (`python-frontmatter`, regex `[[wikilinks]]` et `#tags`, hashing SHA-256 pour l'indexation incrémentale).
  - Documents : `PyMuPDF` (`fitz`) ou `Docling` (léger) pour PDF/texte + extraction page par page.
  - Gmail : interface abstraite `MailConnector` (lecture seule uniquement), implémentable via **IMAP + App Password** (zéro friction) ou **Gmail API OAuth2 (`gmail.readonly`)**.
- **Clients LLM :** `httpx` / SDK officiel `google-genai` + client compatible OpenAI (couvre Ollama `/v1`, Groq, OpenRouter).

### Frontend (TypeScript + React)
- **Base :** `React 18+`, `TypeScript`, `Vite`, `Tailwind CSS`.
- **Développement local-first, Desktop-ready :**
  - Phase V1–V3 : lancé sur `localhost` via Vite (itération ultra rapide).
  - Phase V4 : empaquetage natif macOS avec **Tauri** autour du build Vite existant (sans réécrire l'UI), avec backend Python en *sidecar* ou lancé au démarrage.

---

## 3. Architecture Globale : « 1 Harness, 4 Agents Spécialisés »

Plutôt que de dupliquer la logique IA, tout repose sur **un seul moteur d'exécution (`AgentRunner`)** paramétré par des **`AgentSpec` déclaratives**.

```text
┌──────────────────────────────────────────────────────────────────────────┐
│                         FRONTEND REACT (Vite / Tauri)                    │
│  [1. Radar & Mentor]  [2. Interviewer]  [3. Daily Ask]  [4. Sources/Cfg] │
│  + Tiroir latéral transverse : [Agent Inspector (Traces SSE en direct)]  │
└────────────────────────────────────┬─────────────────────────────────────┘
                                     │ HTTP REST + SSE Stream
┌────────────────────────────────────▼─────────────────────────────────────┐
│                          BACKEND PYTHON (FastAPI)                        │
│                                                                          │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │                   AGENT HARNESS (core/harness.py)                  │  │
│  │  • Injection dynamique : date/heure réelle, contexte agent         │  │
│  │  • Boucle bornée : Think -> Tool Call -> Observation -> Answer     │  │
│  │  • Abstraction LLMProvider (Ollama / Gemini / Groq / OpenRouter)   │  │
│  │  • Streaming d'événements SSE (tokens, tool_call, tool_result...)  │  │
│  └──────────┬──────────────┬───────────────┬──────────────┬───────────┘  │
│             │              │               │              │              │
│       [Cartographe]    [Mentor]      [Interviewer]   [Daily Ops]         │
│       (Background)    (Obsidian)     (Active Recall) (Docs+Gmail)        │
│             │              │               │              │              │
│  ┌──────────▼──────────────▼───────────────▼──────────────▼───────────┐  │
│  │                     MÉMOIRE PARTAGÉE & INDEX                       │  │
│  │  • knowledge_profile.json (ce que l'utilisateur sait + lacunes)    │  │
│  │  • ai_roadmap_taxonomy.json (référentiel des notions IA à savoir)  │  │
│  │  • second_brain.db (SQLite FTS5 + Vecteurs + Sessions + Traces)    │  │
│  └────────────────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────────────┘
```

### 3.1 Fonctionnement du Harness (`core/harness.py`)
Chaque exécution d'agent passe par `AgentRunner.run(spec, user_message, session_history)`:
1. **System Prompt dynamique :** injecte systématiquement la **date et l'heure du jour** (`CURRENT_DATE`), le rôle strict de l'agent, ses règles (ex: interdiction d'inventer des sources), et si pertinent un résumé compact de `knowledge_profile.json`.
2. **Boucle Tool-Calling bornée (`max_steps`, défaut 8) :**
   - Envoie messages + définitions JSON Schema des outils autorisés dans `spec.allowed_tools` au `LLMProvider`.
   - Si le LLM demande un ou plusieurs outils :
     - Vérifie que l'outil appartient bien à `spec.allowed_tools` (sécurité).
     - Exécute la fonction Python correspondante avec gestion d'exceptions (si l'outil échoue, l'erreur formatée est renvoyée comme observation au LLM pour qu'il puisse s'auto-corriger).
     - Émet des événements SSE `tool_call` et `tool_result` (latence + payload) pour l'*Agent Inspector*.
   - Si le LLM produit une réponse finale : stream les chunks texte (`text_delta`), enregistre la trace complète en SQLite, et émet `done`.
3. **Gestion du mode `thinking` (Qwen3 / modèles compatibles) :**
   - `AgentSpec` expose un paramètre `thinking_mode: Literal["auto", "on", "off"]`.
   - Extraction JSON / raisonnement / quiz complexe → `think` activé.
   - Discussion rapide / reformulation simple → `no_think` possible.

### 3.2 Roster des 4 Agents (`core/specs.py`)

| ID Agent | Rôle & Responsabilité | Outils autorisés (`allowed_tools`) | Provider par défaut | Règles strictes |
| :--- | :--- | :--- | :--- | :--- |
| **`cartographer`** | Tâche de fond. Scanne Obsidian de façon incrémentale, extrait les concepts dev/IA, met à jour `knowledge_profile.json`. | `list_changed_notes`, `read_note`, `upsert_concept_profile` | Cloud gratuit (Gemini) ou Ollama `think` | Sortie JSON stricte validée par Pydantic. Ne modifie jamais les notes. |
| **`mentor`** | Coach d'apprentissage. Sait ce que l'utilisateur connaît déjà, détecte les angles morts via `ai_roadmap_taxonomy.json`, explique et propose les prochaines notions (LangChain, Hermes, Harness, MCP, Evals...). | `get_knowledge_profile`, `get_roadmap_gaps`, `search_obsidian_notes`, `read_note`, `web_search`, `draft_obsidian_note`, `suggest_handoff` | Cloud gratuit (Gemini / Groq / OpenRouter) | Ne réexplique pas les bases marquées `verified`. Écrit uniquement des brouillons dans `Inbox/`. |
| **`interviewer`** | Active Recall & validation. Génère des entretiens sur le vault ou sur un thème libre, évalue les réponses de manière socratique, met à jour le niveau réel de maîtrise. | `get_knowledge_profile`, `search_obsidian_notes`, `read_note`, `create_quiz_session`, `record_turn_eval`, `update_concept_mastery` | Cloud gratuit ou Ollama `think` | Ne donne pas la réponse trop vite (indice d'abord). Cite les notes de l'utilisateur en cas d'oubli/contradiction. |
| **`daily_ops`** | Assistant factuel personnel sur `Documents` + `Gmail`. | `hybrid_search_docs`, `read_pdf_pages`, `search_emails`, `read_email_thread` | **100 % Local (Ollama `qwen3:14b`)** | **Bloqué en local** (refuse tout provider cloud). Citations obligatoires. Zéro extrapolation : si absent des sources, le dire clairement. |

---

## 4. Spécification Détaillée de la Mémoire & des Schémas

### 4.1 `knowledge_profile.json` (Mémoire structurée partagée)
Évite aux agents de relire des centaines de fichiers Markdown à chaque requête.

```json
{
  "version": "1.0",
  "updated_at": "2026-12-19T12:58:00Z",
  "vault_index": {
    "AI/agents-harness.md": {
      "sha256": "a1b2c3...",
      "last_indexed_at": "2026-12-19T12:00:00Z",
      "extracted_concepts": ["agent_harness", "tool_calling"]
    }
  },
  "concepts": {
    "agent_harness": {
      "label": "Agent Harness & Boucle d'exécution",
      "category": "ai_agents",
      "status": "learning",
      "has_obsidian_notes": true,
      "obsidian_sources": ["AI/agents-harness.md"],
      "understanding_score": 2,
      "last_tested_at": "2026-12-19T12:30:00Z",
      "test_count": 1,
      "identified_gaps": [
        "gestion des erreurs d'outils et retry borné",
        "injection dynamique du contexte système (date, état)"
      ],
      "key_takeaways": [
        "Un LLM nu n'a ni horloge ni état"
      ]
    }
  }
}
```

**Cycle de vie du champ `status` :**
- `unexplored` : présent dans `ai_roadmap_taxonomy.json`, absent du vault et jamais testé.
- `noted_only` : détecté par le `Cartographe` dans Obsidian, mais `test_count == 0`.
- `learning` : testé par l'`Interviewer` avec `understanding_score` entre `1` et `3`, ou lacunes actives.
- `verified` : validé par l'`Interviewer` (`understanding_score >= 4`, zéro lacune critique).
- `stale` : était `verified` mais `last_tested_at` date de plus de 30 jours (candidat pour rappel espacé).

### 4.2 `ai_roadmap_taxonomy.json` (Référentiel des concepts IA)
Un graphe orienté (DAG simple) regroupant les thèmes clés de l'écosystème IA/Dev :
- `llm_fundamentals` (tokens, context window, structured outputs, reasoning/thinking)
- `tool_use_mcp` (JSON schema, function calling, Model Context Protocol)
- `agent_harnesses` (boucle think/act/observe, gestion d'erreurs, budget d'itérations, streaming)
- `rag_memory` (chunking, embeddings, recherche hybride BM25+vecteurs, reranking, mémoire épisodique/sémantique)
- `orchestration_frameworks` (LangChain, LangGraph, state machines, multi-agents, Hermes / patterns de délégation)
- `evals_observability` (datasets d'evals, LLM-as-a-judge, tracing de latence/coût)

Chaque nœud possède `id`, `label`, `category`, `prerequisites: list[str]`, `difficulty` (`1..3`). Le calcul des **« Prochaines notions recommandées »** consiste à trouver les concepts `unexplored` ou `noted_only` dont les `prerequisites` sont déjà au moins `noted_only`/`learning`/`verified`.

### 4.3 Base SQLite (`second_brain.db`)
Tables principales :
1. **`documents`** : `id`, `source_type` (`obsidian` | `local_doc` | `gmail`), `source_uri` (chemin fichier ou `thread_id`), `title`, `metadata_json` (expéditeur, date, nb pages), `content_hash`, `indexed_at`.
2. **`chunks`** : `id`, `document_id`, `chunk_index`, `page_number` (nullable), `text`, `embedding` (blob ou table `sqlite-vec`).
3. **`chunks_fts`** (`VIRTUAL TABLE USING fts5`) : miroir plein texte de `chunks.text` + `title`.
4. **`quiz_sessions`** & **`quiz_turns`** : `id`, `mode` (`vault_audit` | `topic`), `topic`, `difficulty`, `status`, `question`, `user_answer`, `evaluation_json`, `score`, `created_at`.
5. **`conversations`**, **`messages`**, **`agent_traces`** : persistance des échanges et de chaque étape d'outil (pour rejouer/inspecter dans l'*Agent Inspector*).

### 4.4 RAG Hybride (`memory/retriever.py`)
Pour `daily_ops` (et recherche détaillée Obsidian) :
1. Requête parallèle sur **FTS5** (top 15 lexical) et **Vecteurs** (top 15 sémantique).
2. Fusion via **Reciprocal Rank Fusion (RRF)** : `score = sum(1 / (60 + rank_i))`.
3. Retourne les top *K* chunks avec métadonnées complètes (`source_uri`, `page_number`, `score`) pour générer des **citations cliquables**.

---

## 5. Spécifications de l'Interface Graphique (GUI React)

### Layout Global
- **Barre latérale gauche** : Navigation entre les 4 vues + pastille de statut Ollama (ON/OFF) et indexation.
- **Zone centrale** : Vue active.
- **Tiroir droit repliable (`Agent Inspector`)** :
  - Affiche en temps réel le flux SSE de l'agent actif :
    - Badge agent (`Mentor`, `Interviewer`, `Daily Ops`) + provider/modèle réel (`ollama:qwen3:14b` ou `gemini-2.5-flash`).
    - Timeline dépliable de chaque appel d'outil (`nom`, `arguments`, `durée ms`, `aperçu résultat`).
    - Diff visuel dès que `knowledge_profile.json` est modifié.
    - Compteur de tokens / durée totale.

### Détail des 4 Vues
1. **Vue « Radar & Mentor IA »**
   - **Haut :** Carte / matrice visuelle de l'arbre de compétences IA (`ai_roadmap_taxonomy.json` croisé avec `knowledge_profile.json`), filtrable par statut (`Tout`, `À découvrir`, `Noté seulement`, `Vérifié`), avec bloc **« 3 Prochaines Notions Recommandées »**.
   - **Bas / Split :** Chat avec l'agent `mentor` + boutons d'action sur ses réponses :
     - *« Sauvegarder en brouillon Obsidian (`Inbox/`) »*
     - *« Me tester dessus (Interviewer) »* → déclenche un handoff vers la Vue 2 avec le sujet pré-rempli.
2. **Vue « Interviewer (Active Recall) »**
   - **Panneau de lancement :**
     - Bouton *« Audit de mon Vault »* (sélectionne auto 3–5 notions `noted_only` ou `stale`).
     - Formulaire *« Session Thématique »* : champ thème libre, niveau (`Débutant` / `Intermédiaire` / `Avancé`), nombre de questions (`3` / `5`).
   - **Zone de session :** barre de progression (`Question 2 / 5`), zone de réponse libre, bouton *« Demander un indice »*, affichage du feedback détaillé + lien vers les notes Obsidian concernées + mise à jour live du score dans le profil.
3. **Vue « Daily Ask (Documents & Gmail) »**
   - Badge rassurant visible en permanence : **`100 % Local — Ollama`**.
   - Chat factuel + panneau latéral **« Sources citées »** :
     - Clic sur une citation PDF → ouvre le document local via l'OS ou un aperçu à la bonne page.
     - Clic sur une citation Gmail → affiche le thread email complet dans un modal.
4. **Vue « Sources & Paramètres »**
   - Configuration des chemins : `OBSIDIAN_VAULT_PATH`, `DOCS_FOLDER_PATH`, configuration Gmail (IMAP ou OAuth `gmail.readonly`, bouton Test Connexion) + boutons *« Scanner maintenant »*.
   - Configuration des providers LLM (URL Ollama, choix modèle local, clés API Gemini / Groq / OpenRouter stockées en `.env` local).
   - **Matrice de routage Agent ↔ Modèle** (avec verrou sécurité : `daily_ops` bloqué sur providers locaux uniquement).

---

## 6. Arborescence Cible du Projet

```text
second-brain/
├── PLAN.md
├── .env.example
├── backend/
│   ├── pyproject.toml              # Dépendances Python (uv ou pip)
│   ├── app/
│   │   ├── main.py                 # App FastAPI, CORS, lifespan, montage routes
│   │   ├── config.py               # Settings Pydantic (.env + config.json)
│   │   ├── core/
│   │   │   ├── harness.py          # AgentRunner (boucle, injection date, SSE events)
│   │   │   ├── providers.py        # LLMProvider ABC + Ollama, Gemini, OpenAI-compat
│   │   │   ├── specs.py            # Définitions AgentSpec des 4 agents
│   │   │   └── tools_registry.py   # Décorateur/registre convertissant fonctions Python -> JSON Schema
│   │   ├── memory/
│   │   │   ├── db.py               # Connexion SQLite, migrations, FTS5, vecteurs
│   │   │   ├── profile_store.py    # Lecture/écriture atomique knowledge_profile.json
│   │   │   ├── taxonomy.py         # Chargement ai_roadmap_taxonomy.json + calcul recommandations
│   │   │   └── retriever.py        # Recherche hybride (FTS5 + vecteurs + fusion RRF)
│   │   ├── connectors/
│   │   │   ├── obsidian.py         # Scan .md, frontmatter, wikilinks, write draft Inbox/
│   │   │   ├── documents.py        # Extraction PDF/texte + chunking avec n° page
│   │   │   └── gmail.py            # MailConnector (IMAP readonly / Gmail API readonly)
│   │   ├── tools/
│   │   │   ├── obsidian_tools.py   # Outils exposés à Cartographe/Mentor/Interviewer
│   │   │   ├── quiz_tools.py       # Outils de session/notation de l'Interviewer
│   │   │   ├── daily_tools.py      # Outils recherche docs & mails pour Daily Ops
│   │   │   └── web_tools.py        # web_search (DuckDuckGo/Tavily) pour Mentor
│   │   └── api/
│   │       ├── routes_agents.py    # POST /api/agents/{id}/chat (SSE), traces
│   │       ├── routes_profile.py   # GET /api/profile, GET /api/roadmap, POST /api/scan/obsidian
│   │       ├── routes_quiz.py      # Endpoints sessions Interviewer
│   │       └── routes_sources.py   # Scan Documents/Gmail, ouverture sécurisée fichiers
│   ├── data/
│   │   ├── ai_roadmap_taxonomy.json
│   │   ├── knowledge_profile.json  # Généré à l'exécution (gitignored)
│   │   └── second_brain.db         # Généré à l'exécution (gitignored)
│   ├── evals/
│   │   ├── dataset_daily.jsonl     # Questions tests sur docs/mails
│   │   ├── dataset_mentor.jsonl    # Cas tests connaissances Obsidian
│   │   └── run_evals.py            # Benchmark Qwen3 (no-think vs think) vs Gemini
│   └── tests/
│       ├── test_harness.py         # Tests unitaires boucle agent avec provider mocké
│       ├── test_retriever.py       # Tests fusion RRF
│       └── test_profile_store.py   # Tests mise à jour JSON
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── App.tsx
        ├── types/                  # Types TS alignés sur schémas Pydantic + SSE events
        ├── hooks/
        │   └── useAgentStream.ts   # Hook consommation SSE + alimentation Agent Inspector
        ├── components/
        │   ├── Layout.tsx
        │   ├── AgentInspector.tsx  # Tiroir DevTools IA temps réel
        │   ├── MarkdownMessage.tsx
        │   └── SourceCitation.tsx
        └── pages/
            ├── MentorRadarPage.tsx
            ├── InterviewerPage.tsx
            ├── DailyAskPage.tsx
            └── SettingsPage.tsx
```

---

## 7. Feuille de Route Incrémentale (Jalons)

### Jalon 1 (V1) — Socle Harness + Obsidian + Mentor + Cartographe
- **Objectif :** Avoir un produit utilisable immédiatement sur les notes Obsidian.
- **Livrables :**
  1. `AgentRunner` + `tools_registry` + `LLMProvider` (Ollama + Gemini API minimum) + streaming SSE.
  2. Connecteur Obsidian + `cartographer` qui génère `knowledge_profile.json` + taxonomie IA initiale (`ai_roadmap_taxonomy.json`).
  3. Agent `mentor` avec `get_knowledge_profile`, `search_obsidian_notes`, `read_note`, `web_search`, `draft_obsidian_note`.
  4. UI React : Vue **Radar & Mentor**, Vue **Paramètres** basique, et **Agent Inspector** fonctionnel.
  5. Tests unitaires du harness (`test_harness.py` avec provider mocké).

### Jalon 2 (V2) — Agent `Interviewer` & Boucle d'Apprentissage
- **Objectif :** Fermer la boucle *Note → Compréhension → Validation → Mise à jour profil*.
- **Livrables :**
  1. Persistance SQLite `quiz_sessions` / `quiz_turns`.
  2. Agent `interviewer` (modes *Audit Vault* et *Thème libre*, évaluation socratique, mise à jour de `understanding_score` et `identified_gaps`).
  3. Handoff direct UI *Mentor → Interviewer*.
  4. UI React : Vue **Interviewer** interactive.

### Jalon 3 (V3) — Pilier `Daily Ops` (Documents + Gmail) & RAG Hybride
- **Objectif :** Recherche personnelle fiable 100 % locale avec citations vérifiables.
- **Livrables :**
  1. Connecteur `documents.py` (PDF/texte chunkés par page) + `retriever.py` (SQLite FTS5 + vecteurs + RRF).
  2. Connecteur `gmail.py` en **lecture seule** (IMAP ou Gmail API) avec indexation par thread.
  3. Agent `daily_ops` verrouillé sur provider local Ollama (`qwen3:14b`).
  4. UI React : Vue **Daily Ask** avec citations cliquables (ouverture PDF / modal email).

### Jalon 4 (V4) — Evals & Packaging Desktop macOS (Tauri)
- **Objectif :** Mesurer objectivement les modèles et finaliser l'expérience produit.
- **Livrables :**
  1. `evals/run_evals.py` pour comparer `qwen3:14b` (`no-think` vs `think`) et `Gemini` sur précision des citations, respect du JSON et latence.
  2. Wrapper **Tauri** autour de `frontend/` + lancement auto du backend Python (icône Dock macOS, raccourci clavier global optionnel).

---

## 8. Directives d'Implémentation (pour l'agent codeur)

1. **Commencer strictement par le Jalon 1 (V1)** : ne pas coder Gmail ni Tauri tant que le harness, `knowledge_profile.json`, le Mentor et l'UI V1 ne tournent pas bout en bout.
2. **Clarté avant astuce :** dans `backend/app/core/`, privilégier des fonctions courtes, des docstrings concises et des types explicites plutôt que des métaclasses ou abstractions complexes.
3. **Contrats typés :** définir les schémas SSE et API en Pydantic côté backend et les refléter fidèlement dans `frontend/src/types/`.
4. **Sécurité par défaut :**
   - Valider tous les chemins fichiers contre une whitelist (`OBSIDIAN_VAULT_PATH`, `DOCS_FOLDER_PATH`) pour prévenir tout *path traversal*.
   - Ne jamais écrire dans Obsidian ailleurs que dans le sous-dossier configuré pour les brouillons (`Inbox/`), et jamais sans action explicite de l'utilisateur.
   - Ne jamais exposer les clés API au frontend ni logger les contenus sensibles des mails/documents en clair dans des logs persistants non chiffrés.
5. **Vérification systématique :** après chaque module critique (`harness.py`, `retriever.py`, `profile_store.py`), écrire et exécuter des tests `pytest` automatisés (avec mocks pour les LLM).
