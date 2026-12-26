"""Outil visuel `render_diagram` pour générer des schémas interactifs structurés.

Principe : le LLM ne génère jamais de Mermaid ni de coordonnées X/Y fragiles.
Il produit uniquement la structure sémantique (validée par Pydantic v2) selon
3 formats pédagogiques rendus nativement en React (React Flow + Dagre / cartes) :
- `flow` : architecture, graphe de composants, boucle agentique, flux de données.
- `steps` : pipeline ordonné étape par étape avec explications cliquables.
- `comparison` : cartes comparatives côte à côte (ex. Q4 vs Q6 vs FP16).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.tools_registry import ToolRegistry

DiagramTone = Literal["neutral", "accent", "info", "success", "warning"]


class DiagramNode(BaseModel):
    id: str = Field(description="Identifiant court unique du nœud (ex: 'llm', 'tools', 'db').")
    label: str = Field(description="Titre court du bloc (2 à 6 mots max).")
    subtitle: str = Field(default="", description="Sous-titre concis (optionnel, ex: 'FastAPI / SSE').")
    detail: str = Field(
        default="",
        description="Explication pédagogique détaillée affichée quand l'utilisateur clique sur ce bloc.",
    )
    tone: DiagramTone = Field(
        default="neutral",
        description="Couleur sémantique : 'accent' (élément central), 'info' (donnée/entrée), 'success' (sortie/validation), 'warning' (garde-fou/risque), 'neutral' (standard).",
    )


class DiagramEdge(BaseModel):
    source: str = Field(description="ID du nœud source.")
    target: str = Field(description="ID du nœud cible.")
    label: str = Field(
        default="",
        description="Étiquette très courte sur la flèche (1 à 3 mots max, ex: 'si approuvé', 'requête').",
    )
    animated: bool = Field(default=False, description="True pour mettre en évidence un flux actif ou une boucle.")


class DiagramStep(BaseModel):
    title: str = Field(description="Titre court de l'étape.")
    summary: str = Field(description="Résumé en 1 phrase de ce qui se passe à cette étape.")
    detail: str = Field(
        default="",
        description="Détail technique ou exemple concret affiché au clic sur l'étape.",
    )
    badge: str = Field(default="", description="Étiquette courte optionnelle (ex: 'Local', 'SSE', 'Pydantic').")
    tone: DiagramTone = Field(default="neutral")


class ComparisonColumn(BaseModel):
    title: str = Field(description="Titre de l'option comparée (ex: 'Quantification Q4').")
    badge: str = Field(default="", description="Badge court optionnel (ex: 'Recommandé', '~9 Go RAM').")
    tone: DiagramTone = Field(default="neutral")
    points: list[str] = Field(
        default_factory=list,
        description="3 à 6 points clés concis comparant cette option.",
    )
    footer: str = Field(default="", description="Verdict ou cas d'usage idéal en 1 phrase.")


class RenderDiagramArgs(BaseModel):
    """Schéma d'entrée strict de l'outil `render_diagram`."""

    diagram_type: Literal["flow", "steps", "comparison"] = Field(
        description="Type de schéma : 'flow' (architecture/graphe), 'steps' (pipeline ordonné), 'comparison' (comparatif)."
    )
    title: str = Field(description="Titre clair du schéma.")
    subtitle: str = Field(default="", description="Courte légende explicative (optionnel).")
    direction: Literal["LR", "TB"] = Field(
        default="LR",
        description="Orientation pour 'flow' : 'LR' (gauche->droite) ou 'TB' (haut->bas).",
    )
    nodes: list[DiagramNode] = Field(
        default_factory=list,
        description="Requis pour 'flow' : liste de 2 à 12 nœuds.",
    )
    edges: list[DiagramEdge] = Field(
        default_factory=list,
        description="Requis pour 'flow' : liens orientés entre les IDs de `nodes`.",
    )
    steps: list[DiagramStep] = Field(
        default_factory=list,
        description="Requis pour 'steps' : liste de 2 à 8 étapes ordonnées.",
    )
    columns: list[ComparisonColumn] = Field(
        default_factory=list,
        description="Requis pour 'comparison' : liste de 2 à 4 colonnes comparatives.",
    )


def register_visual_tools(registry: ToolRegistry) -> None:
    """Enregistre l'outil `render_diagram` dans le registre Prism."""

    @registry.tool(
        name="render_diagram",
        description=(
            "Affiche un schéma visuel interactif dans l'interface Prism (React Flow, "
            "pipeline d'étapes ou cartes comparatives). À utiliser dès qu'un schéma aide "
            "à comprendre une architecture, un flux, un concept technique ou un comparatif. "
            "Ne jamais dessiner de Mermaid ou d'ASCII art à la place."
        ),
        args_model=RenderDiagramArgs,
    )
    def render_diagram(args: RenderDiagramArgs) -> dict[str, Any]:
        if args.diagram_type == "flow":
            if len(args.nodes) < 2:
                raise ValueError("Un schéma 'flow' nécessite au moins 2 nœuds dans `nodes`.")
            nodes_list = list(args.nodes)
            valid_ids = {n.id for n in nodes_list}
            # Si le LLM référence un nœud dans `edges` en oubliant de le déclarer dans `nodes`,
            # on le crée proprement pour ne pas perdre la flèche.
            for edge in args.edges:
                for endpoint in (edge.source, edge.target):
                    clean_id = endpoint.strip()
                    if clean_id and clean_id not in valid_ids:
                        label = " ".join(
                            w.capitalize()
                            for w in clean_id.replace("-", "_").split("_")
                            if w
                        )
                        nodes_list.append(
                            DiagramNode(id=clean_id, label=label or clean_id, tone="neutral")
                        )
                        valid_ids.add(clean_id)
            clean_edges = [
                e for e in args.edges if e.source in valid_ids and e.target in valid_ids
            ]
            payload = args.model_copy(
                update={"nodes": nodes_list, "edges": clean_edges}
            ).model_dump()
        elif args.diagram_type == "steps":
            if len(args.steps) < 2:
                raise ValueError("Un schéma 'steps' nécessite au moins 2 étapes dans `steps`.")
            payload = args.model_dump()
        else:
            if len(args.columns) < 2:
                raise ValueError(
                    "Un schéma 'comparison' nécessite au moins 2 colonnes dans `columns`."
                )
            payload = args.model_dump()

        return {
            "__prism_diagram__": True,
            "diagram": payload,
            "llm_observation": {
                "ok": True,
                "rendered_title": args.title,
                "diagram_type": args.diagram_type,
            },
        }
