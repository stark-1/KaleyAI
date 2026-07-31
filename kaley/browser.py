# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Navigateur de Kaley — Selenium + Firefox (le snap déjà installé).

Playwright ne supporte pas Ubuntu 26.04 (trop récent) ; on passe donc par
Selenium qui pilote le Firefox système. Permet de rendre les pages en
JavaScript (que ``fetch_url`` ne voit pas) et de faire des captures d'écran.

Lourd (~Firefox par appel) : à réserver aux pages dynamiques, ponctuellement.
"""
from __future__ import annotations

import os
import shutil
import time


def _geckodriver() -> str:
    """Chemin de geckodriver, portable : env > PATH > snap firefox."""
    return (os.environ.get("KALEY_GECKODRIVER")
            or shutil.which("geckodriver")
            or "/snap/bin/geckodriver")


def _firefox_binary() -> str:
    for p in ("/snap/firefox/current/usr/lib/firefox/firefox", "/usr/bin/firefox"):
        if os.path.exists(p):
            return p
    return shutil.which("firefox") or "/usr/bin/firefox"


def _driver():
    from selenium import webdriver
    from selenium.webdriver.firefox.options import Options
    from selenium.webdriver.firefox.service import Service
    opt = Options()
    opt.add_argument("-headless")
    opt.binary_location = _firefox_binary()
    g = _geckodriver()
    service = Service(g) if os.path.exists(g) else Service()
    drv = webdriver.Firefox(service=service, options=opt)
    drv.set_page_load_timeout(35)
    return drv


def render_text(url: str, max_chars: int = 4000, wait: float = 1.5) -> str:
    """Charge la page (JS exécuté) et renvoie son texte lisible."""
    drv = _driver()
    try:
        drv.get(url)
        time.sleep(wait)  # laisse le JS se charger
        body = drv.find_element("tag name", "body").text
        text = " ".join(body.split())
        return text[:max_chars] + ("…" if len(text) > max_chars else "")
    finally:
        drv.quit()


def screenshot(url: str, wait: float = 1.5) -> bytes:
    drv = _driver()
    try:
        drv.get(url)
        time.sleep(wait)
        return drv.get_screenshot_as_png()
    finally:
        drv.quit()
