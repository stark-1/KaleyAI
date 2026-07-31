# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Navigateur agentique de Kaley — Selenium + Firefox, session PERSISTANTE.

Une seule instance Firefox est gardée vivante (lazy), avec un profil persistant
à elle (dans la zone accessible au snap) : cookies/login conservés entre les
appels ET entre les redémarrages. Téléchargements dirigés vers ~/Kaley_PC.

Selenium n'est pas thread-safe : toutes les ops passent par un verrou et sont
appelées depuis un thread (asyncio.to_thread) par la couche outils.

(Playwright était le choix initial, mais ses navigateurs ne supportent pas
Ubuntu 26.04 ; on s'appuie sur le Firefox snap déjà présent, qui fait le job.)
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time

from kaley import pc

log = logging.getLogger("kaley.webagent")


def _geckodriver() -> str:
    """Chemin de geckodriver, portable : env > PATH > snap firefox."""
    import shutil
    return (os.environ.get("KALEY_GECKODRIVER")
            or shutil.which("geckodriver")
            or "/snap/bin/geckodriver")


_GECKO = _geckodriver()
_lock = threading.Lock()          # sérialise UNE opération driver (Selenium pas thread-safe)
_driver = None

# --- possession EXCLUSIVE du navigateur partagé ---------------------------
# Le Firefox est unique et persistant. Sans coordination, deux tâches simultanées
# (le runner tourne 2 tâches en //) entrelaceraient leur navigation sur le MÊME
# onglet (la tâche A va sur site1, B va sur site2, A lit la page de B…).
# Solution : une tâche asyncio détient le navigateur pour TOUTE sa séquence
# (plusieurs appels d'outils) ; les autres patientent. Libération automatique
# quand la tâche se termine, ou après une longue inactivité (filet anti-blocage).
_owner = None                     # asyncio.Task détentrice
_owner_guard: "asyncio.Lock | None" = None
_last_use = 0.0
_IDLE_RELEASE = 300.0             # s sans op -> bail réputé lâché (> timeout confirmation)


def _guard() -> "asyncio.Lock":
    global _owner_guard
    if _owner_guard is None:
        _owner_guard = asyncio.Lock()
    return _owner_guard


async def claim() -> None:
    """Donne l'accès EXCLUSIF du navigateur à la tâche asyncio courante, tenu sur
    toute sa séquence. Réentrant pour la même tâche ; bloque tant qu'une AUTRE
    tâche le détient (sauf si elle est terminée ou inactive trop longtemps)."""
    global _owner, _last_use
    me = asyncio.current_task()
    if me is None:                # hors contexte de tâche : best-effort, pas de bail
        return
    while True:
        async with _guard():
            stale = (_owner is None or _owner.done()
                     or (time.monotonic() - _last_use) > _IDLE_RELEASE)
            if _owner is me or stale:
                _owner = me
                _last_use = time.monotonic()
                return
        await asyncio.sleep(0.25)  # un(e) autre détient -> on patiente


def release() -> None:
    """Libère le navigateur (à appeler par la détentrice à la fin de sa séquence)."""
    global _owner
    _owner = None


def _firefox_binary() -> str:
    for p in ("/snap/firefox/current/usr/lib/firefox/firefox", "/usr/bin/firefox"):
        if os.path.exists(p):
            return p
    import shutil
    return shutil.which("firefox") or "/usr/bin/firefox"   # portable (aligné sur browser.py)


def _new_driver():
    from selenium import webdriver
    from selenium.webdriver.firefox.options import Options
    from selenium.webdriver.firefox.service import Service
    pc.ensure()
    pc.BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
    opt = Options()
    opt.add_argument("-headless")
    opt.add_argument("-profile")
    opt.add_argument(str(pc.BROWSER_PROFILE))
    opt.set_preference("browser.download.folderList", 2)
    opt.set_preference("browser.download.dir", str(pc.DOWNLOADS))
    opt.set_preference("browser.download.useDownloadDir", True)
    opt.set_preference("browser.helperApps.neverAsk.saveToDisk",
                       "application/pdf,application/octet-stream,application/zip,"
                       "image/png,image/jpeg,text/csv,application/vnd.ms-excel")
    opt.set_preference("pdfjs.disabled", True)
    opt.binary_location = _firefox_binary()
    drv = webdriver.Firefox(service=Service(_GECKO), options=opt)
    drv.set_page_load_timeout(45)
    return drv


def _get():
    global _driver
    if _driver is not None:
        try:
            _ = _driver.current_url  # ping : driver toujours vivant ?
            return _driver
        except Exception:  # noqa: BLE001
            try:
                _driver.quit()
            except Exception:  # noqa: BLE001
                pass
            _driver = None
    _driver = _new_driver()
    return _driver


def _run(fn):
    global _last_use
    with _lock:
        _last_use = time.monotonic()   # rafraîchit le bail de la détentrice active
        return fn(_get())


def _xq(s: str) -> str:
    """Littéral de chaîne XPath (gère les apostrophes)."""
    if '"' not in s:
        return f'"{s}"'
    return "concat('" + s.replace("'", "',\"'\",'") + "')"


def _find(d, target: str, clickable: bool):
    from selenium.webdriver.common.by import By
    first = target.split()[0] if target.split() else ""
    if target.startswith(("#", ".", "[")) or first in ("a", "button", "input", "textarea", "select"):
        try:
            return d.find_element(By.CSS_SELECTOR, target)
        except Exception:  # noqa: BLE001
            pass
    q = _xq(target)
    if clickable:
        xp = (f"(//a|//button|//*[@role='button']|//input[@type='submit' or @type='button'])"
              f"[contains(normalize-space(.), {q}) or contains(@value, {q})]")
    else:
        xp = (f"//input[@placeholder={q} or @name={q} or @aria-label={q} or @id={q}] | "
              f"//textarea[@placeholder={q} or @name={q} or @id={q}]")
    return d.find_element(By.XPATH, xp)


# --- ops publiques (synchrones) ---
def open_url(url: str, wait: float = 1.5) -> dict:
    def f(d):
        d.get(url)
        time.sleep(wait)
        return {"url": d.current_url, "title": d.title}
    return _run(f)


def read_text(max_chars: int = 4000) -> str:
    def f(d):
        from selenium.webdriver.common.by import By
        try:
            body = d.find_element(By.TAG_NAME, "body").text
        except Exception:  # noqa: BLE001
            body = ""
        return body[:max_chars]
    return _run(f)


def list_elements(limit: int = 40) -> list[dict]:
    def f(d):
        from selenium.webdriver.common.by import By
        out: list[dict] = []
        els = d.find_elements(By.CSS_SELECTOR,
                              "a, button, input, textarea, select, [role=button]")
        for el in els:
            try:
                if not el.is_displayed():
                    continue
                tag = el.tag_name
                label = (el.text or el.get_attribute("value") or el.get_attribute("placeholder")
                         or el.get_attribute("aria-label") or el.get_attribute("name") or "").strip()
                if not label and tag == "input":
                    label = (el.get_attribute("type") or "input")
                _id, _name = el.get_attribute("id"), el.get_attribute("name")
                sel = f"#{_id}" if _id else (f'{tag}[name="{_name}"]' if _name else None)
                out.append({"i": len(out), "tag": tag, "label": label[:60], "selector": sel})
                if len(out) >= limit:
                    break
            except Exception:  # noqa: BLE001
                continue
        return out
    return _run(f)


def screenshot() -> bytes:
    return _run(lambda d: d.get_screenshot_as_png())


def click(target: str) -> dict:
    def f(d):
        _find(d, target, clickable=True).click()
        time.sleep(1.0)
        return {"url": d.current_url, "title": d.title}
    return _run(f)


def type_into(target: str, text: str, submit: bool = False) -> dict:
    def f(d):
        from selenium.webdriver.common.keys import Keys
        el = _find(d, target, clickable=False)
        el.clear()
        el.send_keys(text)
        if submit:
            el.send_keys(Keys.RETURN)
        time.sleep(0.8 if submit else 0.2)
        return {"url": d.current_url, "title": d.title}
    return _run(f)


def info() -> dict:
    return _run(lambda d: {"url": d.current_url, "title": d.title})


def shutdown() -> None:
    global _driver
    with _lock:
        if _driver is not None:
            try:
                _driver.quit()
            except Exception:  # noqa: BLE001
                pass
            _driver = None
    release()   # plus de session -> plus de détentrice
