# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Framework d'outils de Kaley.

Un outil = un nom, un schéma JSON de paramètres, et une coroutine. Le LLM
(via OpenRouter, format function-calling OpenAI) décide quels outils appeler ;
l'agent les exécute et renvoie les résultats au modèle jusqu'à la réponse
finale.

Enregistrement via le décorateur ``@tool`` ; le registre produit les schémas
attendus par l'API et dispatche les appels.
"""
from __future__ import annotations

import inspect
import json
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

log = logging.getLogger("kaley.tools")


def _personalize_schema(obj):
    """personalize() récursif sur toutes les chaînes d'un schéma JSON."""
    from kaley.config import personalize
    if isinstance(obj, str):
        return personalize(obj)
    if isinstance(obj, dict):
        return {k: _personalize_schema(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_personalize_schema(v) for v in obj]
    return obj


ToolFn = Callable[..., Awaitable[str]]


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict           # JSON Schema (type=object)
    fn: ToolFn
    confirm: bool = False       # action irréversible -> confirmation (Phase 2+)

    def schema(self) -> dict:
        # Généralisation : description ET parameters adaptés à l'utilisateur courant
        # (« Tille » → propriétaire, « Kaley » → assistante). No-op par défaut.
        from kaley.config import personalize
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": personalize(self.description),
                # personalize AUSSI les parameters : les « description » d'arguments
                # contenaient « Tille » (audit 27/07 — le test CI ne couvrait que
                # la description de l'outil, pas ce sous-arbre).
                "parameters": _personalize_schema(self.parameters),
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool
        log.debug("Outil enregistré : %s", tool.name)   # debug : évite ~390 lignes au boot

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._tools.values()]

    async def dispatch(self, name: str, arguments: str | dict) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"ERREUR: outil inconnu '{name}'."
        try:
            from kaley import activity
            activity.record(activity.tool_system(name) or "tool", name)
        except Exception:  # noqa: BLE001
            pass
        from kaley import modes
        if modes.blocked_in_lecture(name):
            return ("🔒 Mode lecture seule actif : je n'exécute pas d'action "
                    f"(« {name} »). Tape /lecture pour réactiver mes actions.")
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
        except json.JSONDecodeError as exc:
            return f"ERREUR: arguments JSON invalides ({exc})."
        args = _coerce_args(args, tool.parameters)
        try:
            result = tool.fn(**args)
            if inspect.isawaitable(result):
                result = await result
            return str(result)
        except TypeError as exc:
            return f"ERREUR: mauvais arguments pour '{name}' : {exc}"
        except Exception as exc:  # noqa: BLE001 - on renvoie l'erreur au LLM
            log.exception("Outil %s a échoué", name)
            return f"ERREUR: {name} a échoué : {exc}"


def _coerce_args(args: dict, schema: dict) -> dict:
    """Les LLM passent souvent les nombres/booléens en chaînes (« 5 », « true »).
    On les convertit selon le type déclaré dans le schéma JSON pour éviter les
    erreurs (ex : slice avec une str)."""
    props = (schema or {}).get("properties", {})
    out = dict(args)
    for key, val in list(out.items()):
        if not isinstance(val, str):
            continue
        typ = props.get(key, {}).get("type")
        types = typ if isinstance(typ, list) else [typ]
        try:
            if "integer" in types and val.lstrip("+-").isdigit():
                out[key] = int(val)
            elif "number" in types:
                out[key] = float(val)
            elif "boolean" in types:
                out[key] = val.strip().lower() in ("true", "1", "yes", "oui")
        except (ValueError, AttributeError):
            pass
    return out


# Registre global partagé par l'agent.
registry = ToolRegistry()


def tool(
    name: str,
    description: str,
    parameters: dict,
    confirm: bool = False,
) -> Callable[[ToolFn], ToolFn]:
    """Décorateur d'enregistrement d'outil."""

    def deco(fn: ToolFn) -> ToolFn:
        registry.register(Tool(name, description, parameters, fn, confirm))
        return fn

    return deco
