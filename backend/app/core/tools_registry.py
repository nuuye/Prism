"""Registre d'outils Python -> JSON Schema avec validation Pydantic v2.

Chaque outil enregistré :
1. Expose un schéma JSON standard (compatible Ollama, OpenAI/Groq/OpenRouter, Gemini).
2. Valide ses arguments via Pydantic avant d'exécuter la fonction Python.
3. Capture les exceptions proprement afin que l'AgentRunner puisse renvoyer
   une observation d'erreur exploitable au LLM (auto-correction).
"""

from __future__ import annotations

import inspect
import json
import time
from dataclasses import dataclass
from typing import Any, Callable, get_type_hints

from pydantic import BaseModel, ValidationError, create_model

MAX_PREVIEW_CHARS = 320


class ToolSchema(BaseModel):
    """Représentation agnostique d'un outil envoyée aux providers LLM."""

    name: str
    description: str
    parameters: dict[str, Any]


class ToolExecutionResult(BaseModel):
    """Résultat standardisé d'un appel d'outil."""

    ok: bool
    output: Any = None
    error: str | None = None
    duration_ms: int = 0

    def to_observation_text(self) -> str:
        """Formate le résultat en texte JSON concis à injecter comme message `tool`."""
        if self.ok:
            if isinstance(self.output, str):
                return self.output
            return json.dumps(self.output, ensure_ascii=False, default=str)
        return json.dumps({"error": self.error}, ensure_ascii=False)

    def preview(self, max_chars: int = MAX_PREVIEW_CHARS) -> str:
        """Aperçu court pour l'Agent Inspector."""
        text = self.to_observation_text().replace("\n", " ").strip()
        if len(text) <= max_chars:
            return text
        return text[: max_chars - 1] + "…"


@dataclass(frozen=True)
class RegisteredTool:
    """Entrée interne du registre liant une fonction Python à son modèle d'arguments."""

    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable[..., Any]
    takes_model: bool = False

    def to_schema(self) -> ToolSchema:
        """Génère le JSON Schema des paramètres sans champs Pydantic superflus."""
        raw_schema = self.args_model.model_json_schema()
        raw_schema.pop("title", None)
        return ToolSchema(
            name=self.name,
            description=self.description,
            parameters=raw_schema,
        )


def _resolve_type_hints(
    func: Callable[..., Any],
    extra_locals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Résout les annotations de type en supportant `from __future__ import annotations`."""
    try:
        return get_type_hints(func, localns=extra_locals)
    except NameError:
        # Cas où un modèle Pydantic est défini dans une portée locale (ex: tests ou factory)
        frame = inspect.currentframe()
        merged_locals: dict[str, Any] = dict(extra_locals or {})
        try:
            while frame is not None:
                merged_locals.update(frame.f_locals)
                frame = frame.f_back
        finally:
            del frame
        return get_type_hints(func, localns=merged_locals)


def _build_args_model_from_signature(func: Callable[..., Any], tool_name: str) -> tuple[type[BaseModel], bool]:
    """Construit un modèle Pydantic à partir des annotations d'une fonction.

    Si la fonction accepte un unique paramètre typé `BaseModel`, on réutilise ce
    modèle directement (`takes_model=True`). Sinon, on génère un modèle dynamique
    à partir de ses paramètres nommés (`takes_model=False`).
    """
    sig = inspect.signature(func)
    hints = _resolve_type_hints(func)
    params = list(sig.parameters.values())

    if len(params) == 1:
        param = params[0]
        annotation = hints.get(param.name, Any)
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return annotation, True

    fields: dict[str, Any] = {}
    for param in params:
        annotation = hints.get(param.name, Any)
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[param.name] = (annotation, default)

    model = create_model(f"{tool_name}_Args", **fields)
    return model, False


class ToolRegistry:
    """Catalogue central des outils exécutables par les agents Prism."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(
        self,
        func: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
        args_model: type[BaseModel] | None = None,
    ) -> RegisteredTool:
        """Enregistre une fonction Python (sync ou async) dans le registre."""
        tool_name = name or func.__name__
        tool_description = (description or inspect.getdoc(func) or "").strip()
        if not tool_description:
            raise ValueError(f"L'outil '{tool_name}' doit avoir une description ou une docstring.")

        if args_model is not None:
            model = args_model
            sig = inspect.signature(func)
            params = list(sig.parameters.values())
            hints = _resolve_type_hints(func, extra_locals={args_model.__name__: args_model})
            takes_model = (
                len(params) == 1
                and isinstance(hints.get(params[0].name), type)
                and issubclass(hints[params[0].name], BaseModel)
            )
        else:
            model, takes_model = _build_args_model_from_signature(func, tool_name)

        entry = RegisteredTool(
            name=tool_name,
            description=tool_description,
            args_model=model,
            func=func,
            takes_model=takes_model,
        )
        self._tools[tool_name] = entry
        return entry

    def tool(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        args_model: type[BaseModel] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Décorateur ergonomique pour enregistrer un outil."""

        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self.register(func, name=name, description=description, args_model=args_model)
            return func

        return decorator

    def has(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> RegisteredTool:
        if name not in self._tools:
            raise KeyError(f"Outil inconnu : '{name}'")
        return self._tools[name]

    def list_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def get_schemas(self, allowed_tools: list[str]) -> list[ToolSchema]:
        """Retourne les schémas JSON uniquement pour les outils autorisés par l'agent."""
        schemas: list[ToolSchema] = []
        for tool_name in allowed_tools:
            if tool_name in self._tools:
                schemas.append(self._tools[tool_name].to_schema())
        return schemas

    async def execute(self, name: str, raw_arguments: dict[str, Any] | str) -> ToolExecutionResult:
        """Valide les arguments, exécute l'outil et mesure la durée en ms."""
        started = time.perf_counter()

        if name not in self._tools:
            return ToolExecutionResult(
                ok=False,
                error=f"Outil introuvable dans le registre : '{name}'.",
                duration_ms=_elapsed_ms(started),
            )

        entry = self._tools[name]

        # Parsing défensif si le LLM a renvoyé une chaîne JSON au lieu d'un dict
        if isinstance(raw_arguments, str):
            try:
                parsed = json.loads(raw_arguments) if raw_arguments.strip() else {}
            except json.JSONDecodeError as exc:
                return ToolExecutionResult(
                    ok=False,
                    error=f"Arguments JSON invalides pour '{name}' : {exc}",
                    duration_ms=_elapsed_ms(started),
                )
        else:
            parsed = raw_arguments or {}

        # Validation Pydantic stricte des paramètres
        try:
            validated = entry.args_model.model_validate(parsed)
        except ValidationError as exc:
            return ToolExecutionResult(
                ok=False,
                error=f"Validation des arguments échouée pour '{name}' : {exc.errors()}",
                duration_ms=_elapsed_ms(started),
            )

        # Exécution isolée (sync ou async)
        try:
            if entry.takes_model:
                result = entry.func(validated)
            else:
                result = entry.func(**validated.model_dump())

            if inspect.isawaitable(result):
                result = await result

            if isinstance(result, BaseModel):
                result = result.model_dump()

            return ToolExecutionResult(
                ok=True,
                output=result,
                duration_ms=_elapsed_ms(started),
            )
        except Exception as exc:  # noqa: BLE001 — capturé volontairement pour auto-correction LLM
            return ToolExecutionResult(
                ok=False,
                error=f"{type(exc).__name__}: {exc}",
                duration_ms=_elapsed_ms(started),
            )


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))
