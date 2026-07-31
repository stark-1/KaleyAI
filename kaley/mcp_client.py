# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Client MCP de Kaley (Phase 5) — connexion à des serveurs d'outils externes.

Le Model Context Protocol permet de brancher des serveurs d'outils tiers
(fichiers, bases, APIs…). Kaley lit une config (``workspace/mcp.json``), se
connecte à chaque serveur en stdio, découvre ses outils et les enregistre dans
son registre — ils deviennent utilisables comme n'importe quel outil natif.

Format de ``mcp.json`` :
    {
      "demo": {"command": ".venv/bin/python", "args": ["mcp_servers/demo.py"]},
      "files": {"command": "uvx", "args": ["mcp-server-filesystem", "/chemin"]}
    }
Si le fichier est absent, aucun serveur n'est chargé (fonctionnalité en veille).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re

import os

from kaley.config import config, PROJECT_ROOT
from kaley.tools import Tool, registry

log = logging.getLogger("kaley.mcp")

# Placeholders portables dans mcp.json : ${KALEY_ROOT} = racine du projet,
# ${HOME} = home de l'utilisateur. Expansés au chargement → mcp.json reste
# valable quel que soit le nom d'utilisateur / l'emplacement du clone.
_KALEY_ROOT = str(PROJECT_ROOT)
_HOME = os.path.expanduser("~")


def _sub(value):
    if not isinstance(value, str):
        return value
    return value.replace("${KALEY_ROOT}", _KALEY_ROOT).replace("${HOME}", _HOME)


def _expand_paths(servers: dict) -> dict:
    """Remplace les placeholders ${KALEY_ROOT}/${HOME} dans command/args/cwd/env.
    Remplacement littéral de jetons : ne touche jamais aux clés API."""
    for spec in servers.values():
        if not isinstance(spec, dict):
            continue
        if "command" in spec:
            spec["command"] = _sub(spec["command"])
        if isinstance(spec.get("args"), list):
            spec["args"] = [_sub(a) for a in spec["args"]]
        if spec.get("cwd"):
            spec["cwd"] = _sub(spec["cwd"])
        if isinstance(spec.get("env"), dict):
            spec["env"] = {k: _sub(v) for k, v in spec["env"].items()}
    return servers


def _safe(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:48]


class MCPManager:
    def __init__(self) -> None:
        self.sessions: dict[str, object] = {}
        self.tool_count = 0
        self._tasks: list = []
        self._shutdown: "asyncio.Event | None" = None

    def _config_path(self):
        return config.workspace / "mcp.json"

    def load_servers(self) -> dict:
        path = self._config_path()
        if not path.exists():
            return {}
        try:
            servers = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            log.warning("mcp.json invalide : %s", exc)
            return {}
        return _expand_paths(servers)

    async def _serve(self, sname: str, spec: dict, ready: "asyncio.Future") -> None:
        """Maintient un serveur MCP ouvert dans SA tâche (clé pour anyio) : connecte,
        publie la session via `ready`, puis attend le signal d'arrêt."""
        import os
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        try:
            env = {**os.environ, **spec["env"]} if spec.get("env") else None
            params = StdioServerParameters(
                command=spec["command"], args=spec.get("args", []),
                env=env, cwd=spec.get("cwd", str(config.workspace.parent)),
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    if not ready.done():
                        ready.set_result((session, tools))
                    await self._shutdown.wait()      # garde le contexte vivant
        except Exception as exc:  # noqa: BLE001
            if not ready.done():
                ready.set_exception(exc)

    async def start(self) -> int:
        servers = self.load_servers()
        if not servers:
            return 0
        self._shutdown = asyncio.Event()
        loop = asyncio.get_running_loop()
        # Toutes les connexions démarrent EN PARALLÈLE (chaque serveur = un
        # sous-processus + handshake). Temps total = le plus lent, pas la somme.
        futures: dict[str, asyncio.Future] = {}
        for sname, spec in servers.items():
            fut = loop.create_future()
            futures[sname] = fut
            self._tasks.append(asyncio.create_task(self._serve(sname, spec, fut)))
        # Handshake borné : un serveur qui démarre mais ne répond jamais à
        # initialize() (npx qui télécharge, process muet) ne doit PAS suspendre
        # le boot indéfiniment. Timeout par serveur (KALEY_MCP_TIMEOUT, déf. 30 s).
        import os
        try:
            hs_timeout = float(os.environ.get("KALEY_MCP_TIMEOUT", "30") or 30)
        except ValueError:
            hs_timeout = 30.0
        for sname, fut in futures.items():
            try:
                session, tools = await asyncio.wait_for(fut, timeout=hs_timeout)
                self.sessions[sname] = session
                for t in tools:
                    self._register(sname, session, t)
                log.info("MCP « %s » : %d outil(s) chargé(s).", sname, len(tools))
            except asyncio.TimeoutError:
                log.warning("MCP « %s » : pas de réponse en %.0fs — ignoré (boot non bloqué).",
                            sname, hs_timeout)
            except Exception as exc:  # noqa: BLE001
                log.warning("MCP « %s » indisponible : %s", sname, exc)
        return self.tool_count

    def _register(self, sname: str, session, t) -> None:
        tool_name = f"mcp_{_safe(sname)}_{_safe(t.name)}"
        params = t.inputSchema or {"type": "object", "properties": {}}

        async def _fn(__s=session, __t=t.name, **kwargs) -> str:
            result = await __s.call_tool(__t, kwargs)
            parts = []
            for c in getattr(result, "content", []) or []:
                parts.append(getattr(c, "text", None) or str(c))
            return "\n".join(parts) if parts else "(pas de sortie)"

        registry.register(Tool(
            name=tool_name,
            description=f"[MCP:{sname}] {t.description or t.name}",
            parameters=params,
            fn=_fn,
        ))
        self.tool_count += 1

    async def stop(self) -> None:
        if self._shutdown is not None:
            self._shutdown.set()        # chaque tâche ferme SON contexte proprement
        if self._tasks:
            # EN PARALLÈLE — séquentiel = N × 5 s au pire : systemd pouvait SIGKILLer
            # le process avant la fin (arrêts en 'timeout').
            _done, pending = await asyncio.wait(self._tasks, timeout=5)
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        self._tasks.clear()


_manager: MCPManager | None = None


def get_manager() -> MCPManager:
    global _manager
    if _manager is None:
        _manager = MCPManager()
    return _manager
