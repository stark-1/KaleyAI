# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP « système » de Kaley.

Donne à Kaley des outils pour surveiller et gérer la VM sur laquelle elle
tourne : RAM, disque, processus, et sa propre santé (service systemd).

Lancé en stdio par le client MCP de Kaley (cf. workspace/mcp.json).
"""
import shutil
import time

import psutil
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("systeme")


@mcp.tool()
def etat_systeme() -> str:
    """État global de la machine : CPU, RAM, disque, uptime."""
    vm = psutil.virtual_memory()
    du = shutil.disk_usage("/")
    cpu = psutil.cpu_percent(interval=0.5)
    boot = psutil.boot_time()
    up_h = (time.time() - boot) / 3600
    return (
        f"CPU : {cpu:.0f}%  ({psutil.cpu_count()} cœurs)\n"
        f"RAM : {vm.used/1e9:.1f}/{vm.total/1e9:.1f} Go ({vm.percent:.0f}%)\n"
        f"Disque / : {du.used/1e9:.0f}/{du.total/1e9:.0f} Go "
        f"({du.used/du.total*100:.0f}%, libre {du.free/1e9:.0f} Go)\n"
        f"Uptime : {up_h:.1f} h"
    )


@mcp.tool()
def top_processus(n: int = 5) -> str:
    """Les n processus qui consomment le plus de mémoire."""
    procs = []
    for p in psutil.process_iter(["name", "memory_percent", "cpu_percent"]):
        try:
            procs.append((p.info["name"], p.info["memory_percent"] or 0))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda x: x[1], reverse=True)
    lines = [f"- {name}: {mem:.1f}% RAM" for name, mem in procs[:n]]
    return "Top processus (mémoire) :\n" + "\n".join(lines)


@mcp.tool()
def espace_disque() -> str:
    """Espace disque libre sur les partitions montées."""
    out = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
            out.append(f"- {part.mountpoint} : {u.free/1e9:.0f} Go libres "
                       f"sur {u.total/1e9:.0f} ({u.percent:.0f}% utilisé)")
        except PermissionError:
            continue
    return "Espace disque :\n" + "\n".join(out)


@mcp.tool()
def etat_kaley() -> str:
    """État de Kaley : tourne-t-elle ? mémoire, uptime. (via psutil, robuste —
    pas de dépendance au bus systemd qui manque dans un sous-processus)."""
    for p in psutil.process_iter(["cmdline", "memory_info", "create_time"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
            if "kaley.main" in cmd:
                up = (time.time() - p.info["create_time"]) / 3600
                mem = p.info["memory_info"].rss / 1e6
                return (f"Kaley tourne ✅ (PID {p.pid})\n"
                        f"Mémoire : {mem:.0f} Mo\nUptime : {up:.1f} h")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return "Kaley ne semble pas tourner (aucun processus kaley.main trouvé)."


if __name__ == "__main__":
    mcp.run()
