# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Services longue durée lancés par Kaley (serveurs, workers, watchers).

run_shell sert aux commandes COURTES (bac à sable + timeout). Ici Kaley peut
lancer des process PERSISTANTS (serveur web local, worker…), les lister et les
arrêter. Hors bac à sable (un serveur a besoin du réseau et de durer), mais :
denylist anti-catastrophe, cwd = PC de Kaley, logs fichier, et seul Tille peut
le demander (whitelist Telegram). Les process sont suivis dans services.json et
survivent à un redémarrage de Kaley (elle les retrouve par leur PID).

Garde-fou : pas de suppression système, max KALEY_MAX_SERVICES services (def 5).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
import time

from kaley.config import config
from kaley.tools import tool

_STATE = config.workspace / "services.json"


def _max() -> int:
    try:
        return int(os.environ.get("KALEY_MAX_SERVICES", "5") or 5)
    except ValueError:
        return 5


def _slug(n: str) -> str:
    return re.sub(r"[^\w.-]", "_", str(n).strip())[:40] or "service"


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def _load() -> list[dict]:
    try:
        return json.loads(_STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def _save(lst: list[dict]) -> None:
    try:
        _STATE.write_text(json.dumps(lst), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


@tool(
    name="lancer_service",
    description="Lance un SERVICE / serveur en arrière-plan (process longue durée : serveur "
                "web local, worker, watcher…). Donne un nom et la commande. Il reste actif "
                "jusqu'à arrêt explicite. Pour une commande COURTE, utilise run_shell.",
    parameters={"type": "object", "properties": {
        "nom": {"type": "string", "description": "Nom court du service (ex. « api-test »)."},
        "commande": {"type": "string", "description": "Commande à lancer (ex. « python3 -m http.server 8000 »)."}},
        "required": ["nom", "commande"]})
async def lancer_service(nom: str, commande: str) -> str:
    from kaley import pc
    from kaley.tools_code import _is_dangerous
    nom = _slug(nom)
    commande = commande.strip()
    if not commande:
        return "Commande vide."
    if _is_dangerous(commande):
        return "Refusé : commande potentiellement destructrice."
    lst = [s for s in _load() if _alive(s.get("pid"))]
    if any(s.get("nom") == nom for s in lst):
        return f"Un service « {nom} » tourne déjà — arrête-le d'abord (arreter_service)."
    if len(lst) >= _max():
        return f"Trop de services actifs (max {_max()}). Arrête-en un avant."
    cwd = str(pc.ensure())
    logdir = config.logs_dir / "services"
    logdir.mkdir(parents=True, exist_ok=True)
    logpath = str(logdir / f"{nom}.log")
    try:
        # `with` (audit 27/07) : si build_command ou Popen levait, le descripteur
        # restait ouvert — une fuite par lancement raté.
        with open(logpath, "ab") as logf:
            from kaley import sandbox
            # ISOLATION (audit 26/07) : ce lancement contournait entièrement le bac
            # à sable — pleins droits + réseau + survie au parent. Il passe par la
            # même isolation que run_shell. Réseau autorisé explicitement ; le reste
            # du durcissement (FS lecture seule, secrets masqués, rlimits) tient.
            # allow_net en PARAMÈTRE (audit 26/07) : muter os.environ était une
            # course — KaleyAI a des threads (heartbeat, scheduler, bot), et une
            # commande run_shell construite pendant cette fenêtre partait avec le
            # réseau ouvert.
            # persistent=True (audit 27/07) : sans ça --die-with-parent tuait le
            # service au premier redémarrage du cerveau, /maj compris.
            argv, use_shell = sandbox.build_command(commande, shell=True,
                                                    sandbox_dir=cwd, allow_net=True,
                                                    persistent=True)
            proc = subprocess.Popen(argv, shell=use_shell, cwd=cwd, stdout=logf,
                                    stderr=subprocess.STDOUT, start_new_session=True)
    except Exception as exc:  # noqa: BLE001
        return f"Lancement impossible : {exc}"
    await asyncio.sleep(1.0)   # laisse-le démarrer (ou planter tout de suite)
    if proc.poll() is not None:
        tail = ""
        try:
            from pathlib import Path as _P
            tail = _P(logpath).read_bytes()[-300:].decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
        return f"⚠️ « {nom} » s'est arrêté immédiatement (code {proc.returncode}).\n{tail}"
    try:
        pgid = os.getpgid(proc.pid)
    except Exception:  # noqa: BLE001
        pgid = proc.pid
    lst.append({"nom": nom, "pid": proc.pid, "pgid": pgid, "cmd": commande,
                "log": logpath, "started": time.time()})
    _save(lst)
    return f"🟢 Service « {nom} » lancé (PID {proc.pid}). Log : {logpath}"


@tool(
    name="arreter_service",
    description="Arrête un service lancé par lancer_service (par son nom).",
    parameters={"type": "object", "properties": {"nom": {"type": "string"}}, "required": ["nom"]})
async def arreter_service(nom: str) -> str:
    nom = _slug(nom)
    lst = _load()
    keep, stopped = [], False
    for s in lst:
        if s.get("nom") == nom and _alive(s.get("pid")):
            pgid = s.get("pgid", s.get("pid"))
            try:
                os.killpg(pgid, signal.SIGTERM)
            except OSError:
                try:
                    os.kill(s["pid"], signal.SIGTERM)
                except OSError:
                    pass
            await asyncio.sleep(2.0)
            if _alive(s.get("pid")):
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    pass
            stopped = True
        elif _alive(s.get("pid")):
            keep.append(s)
    _save(keep)
    return f"🔴 Service « {nom} » arrêté." if stopped else f"Aucun service actif nommé « {nom} »."


@tool(
    name="lister_services",
    description="Liste les services (process longue durée) actuellement actifs.",
    parameters={"type": "object", "properties": {}})
async def lister_services() -> str:
    lst = [s for s in _load() if _alive(s.get("pid"))]
    _save(lst)   # purge les morts
    if not lst:
        return "Aucun service actif."
    out = []
    for s in lst:
        up = int(time.time() - s.get("started", time.time()))
        out.append(f"🟢 {s['nom']} (PID {s['pid']}, {up // 60} min) — {s['cmd'][:50]}")
    return "Services actifs :\n" + "\n".join(out)
