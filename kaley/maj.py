# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Mise à jour de Kaley par Telegram — « /maj » : pull + redémarrage propre.

Deux temps, jamais de surprise :
  /maj      → montre ce qui attend (commits entrants, requirements modifiés) ;
  /maj go   → applique : ``git pull --ff-only``, ``pip install`` si besoin,
              puis redémarrage DIFFÉRÉ des services via un timer systemd
              transitoire — la réponse Telegram part AVANT que le process meure,
              et une seule instance tourne à tout moment (pas de 409).

Sécurité : ff-only (jamais de merge auto), échec de pull rapporté tel quel,
redémarre le cerveau toujours + dashboard/téléphonie seulement si leurs
fichiers ont changé. Kill-switch : KALEY_MAJ=0.
"""
from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger("kaley.maj")

ROOT = Path(__file__).resolve().parent.parent


def enabled() -> bool:
    return os.environ.get("KALEY_MAJ", "1").strip() != "0"


def _git(*args: str, timeout: int = 60) -> tuple[int, str]:
    r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True,
                       text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def check() -> dict:
    """Fetch + état : ce qui attend d'être appliqué. Ne modifie rien."""
    rc, out = _git("fetch", "--quiet", timeout=90)
    if rc != 0:
        return {"error": f"git fetch KO : {out[:200]}"}
    _rc, branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    _rc, behind = _git("rev-list", "--count", f"HEAD..origin/{branch}")
    behind = int(behind or 0)
    commits: list[str] = []
    files: list[str] = []
    if behind:
        _rc, logout = _git("log", "--oneline", f"HEAD..origin/{branch}", "--", ".")
        commits = logout.splitlines()[:12]
        _rc, fout = _git("diff", "--name-only", f"HEAD..origin/{branch}")
        files = fout.splitlines()
    return {
        "branch": branch,
        "behind": behind,
        "commits": commits,
        "files": files,
        "requirements": "requirements.txt" in files,
    }


def _services_to_restart(files: list[str]) -> list[str]:
    svcs = ["kaley"]                       # le cerveau, toujours
    if any("dashboard" in f or "live" in f for f in files):
        svcs.append("kaley-dashboard")
    if any("telephony" in f or "twilio" in f for f in files):
        svcs.append("kaley-telephony")
    return svcs


def apply(files: list[str]) -> dict:
    """Pull + pip éventuel + redémarrage différé. → rapport dict."""
    rc, out = _git("pull", "--ff-only", timeout=120)
    if rc != 0:
        return {"ok": False, "step": "pull", "detail": out[:400]}
    pip_done = None
    if "requirements.txt" in files:
        r = subprocess.run([str(ROOT / ".venv/bin/pip"), "install", "-q",
                            "-r", str(ROOT / "requirements.txt")],
                           capture_output=True, text=True, timeout=600)
        pip_done = (r.returncode == 0)
        if not pip_done:
            return {"ok": False, "step": "pip",
                    "detail": (r.stdout + r.stderr)[-400:]}
    svcs = _services_to_restart(files)
    # Redémarrage DIFFÉRÉ (5 s) par timer systemd transitoire : la réponse
    # Telegram part d'abord, puis systemd relance — jamais deux instances.
    r = subprocess.run(
        ["systemd-run", "--user", "--on-active=5",
         "--unit=kaley-maj-restart", "--collect",
         "systemctl", "--user", "restart", *svcs],
        capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        return {"ok": False, "step": "restart",
                "detail": (r.stdout + r.stderr)[-300:]}
    return {"ok": True, "pull": out.splitlines()[-1][:120] if out else "",
            "pip": pip_done, "services": svcs}
