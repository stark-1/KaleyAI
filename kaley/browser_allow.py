# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Liste blanche des domaines où Kaley AGIT (clic/saisie) SANS confirmation.

Vide par défaut → elle demande partout (prudent). On ajoute des domaines de
confiance via la commande Telegram /sites. Persisté dans le workspace ; fusionne
aussi KALEY_BROWSER_ALLOWLIST (env) pour compatibilité. Un domaine couvre ses
sous-domaines (ex. « google.com » autorise « mail.google.com »).
"""
from __future__ import annotations

import json
import os
from urllib.parse import urlparse

from kaley.config import config

_PATH = config.workspace / "browser_allowlist.json"


def _file_list() -> list[str]:
    try:
        return [str(d).lower() for d in json.loads(_PATH.read_text(encoding="utf-8"))]
    except Exception:  # noqa: BLE001
        return []


def _env_list() -> list[str]:
    return [d.strip().lower() for d in os.environ.get("KALEY_BROWSER_ALLOWLIST", "").split(",") if d.strip()]


def domains() -> list[str]:
    return sorted(set(_file_list()) | set(_env_list()))


def _clean(domain: str) -> str:
    d = domain.strip().lower().lstrip("*.")
    if "/" in d or "://" in d:        # une URL collée → on garde le hostname
        host = urlparse(d if "://" in d else "//" + d).hostname
        if host:
            return host
    return d.rstrip("/")


def add(domain: str) -> list[str]:
    cur = set(_file_list())
    cur.add("*" if domain.strip() == "*" else _clean(domain))   # * = tous les sites
    _PATH.write_text(json.dumps(sorted(cur)), encoding="utf-8")
    return domains()


def remove(domain: str) -> list[str]:
    cur = set(_file_list())
    # Symétrique d'add() : « * » est un cas spécial (_clean('*') renvoie '').
    cur.discard("*" if domain.strip() == "*" else _clean(domain))
    _PATH.write_text(json.dumps(sorted(cur)), encoding="utf-8")
    return domains()


def is_allowed(url: str) -> bool:
    d = domains()
    if "*" in d:                       # « tous les sites de confiance »
        return True
    host = (urlparse(url).hostname or "").lower()
    return any(host == x or host.endswith("." + x) for x in d)
