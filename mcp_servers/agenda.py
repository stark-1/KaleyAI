# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP agenda — CalDAV (Zoho Calendar).

Zoho ne répond pas au REPORT calendar-query standard : pour LIRE, on énumère
les .ics via PROPFIND Depth:1 puis on les récupère un par un. Pour ÉCRIRE, on
PUT un iCalendar complet (via la lib caldav). Identifiants Zoho + URL CalDAV
dans .env (KALEY_CALDAV_URL / KALEY_EMAIL_ADDRESS / _PASSWORD).

Les dates sont parsées de façon robuste (`_parse_dt`) : ISO, « 14h30 » à la
française, « demain/après-demain (+ heure) », « 20/06/2026 14h30 ». L'événement
est stocké en UTC (suffixe Z) → affichage horaire correct quel que soit Zoho.
"""
import datetime as dt
import os
import re
import uuid
from zoneinfo import ZoneInfo

import httpx
from mcp.server.fastmcp import FastMCP

# Dépendances CalDAV OPTIONNELLES (repasse 30/07) : elles étaient importées en
# dur alors qu'elles sont commentées dans requirements.txt → ImportError au
# chargement du serveur. Dégradation propre : sans elles, les outils répondent
# une erreur claire au lieu de planter à l'import. Pour les activer :
# pip install "caldav>=1.3" "icalendar>=5.0"
try:
    import caldav
    from dateutil import parser as duparser
    from icalendar import Calendar as ICalendar
    _CALDAV_OK = True
except ImportError:
    caldav = duparser = ICalendar = None
    _CALDAV_OK = False

mcp = FastMCP("agenda")
_BASE = "https://calendar.zoho.com"

_REL = {
    "après-demain": 2, "apres-demain": 2, "apres demain": 2, "après demain": 2,
    "demain": 1, "aujourd'hui": 0, "aujourdhui": 0, "ce soir": 0, "ce matin": 0,
}


def _unavailable() -> str:
    return ("Serveur agenda indisponible : dépendances CalDAV absentes. "
            "Installe-les : pip install \"caldav>=1.3\" \"icalendar>=5.0\".")


def _conf():
    return (os.environ.get("KALEY_CALDAV_URL", ""),
            os.environ.get("KALEY_EMAIL_ADDRESS", ""),
            os.environ.get("KALEY_EMAIL_PASSWORD", ""))


def _tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("KALEY_TZ", "Europe/Paris"))


def _parse_dt(s: str, tz: ZoneInfo) -> dt.datetime | None:
    """Parse une date/heure flexible → datetime *aware*. None si incompréhensible."""
    s = (s or "").strip()
    if not s:
        return None
    # Heure à la française : « 14h30 » → « 14:30 », « 14h » → « 14:00 ».
    s = re.sub(r"(?<!\d)(\d{1,2})h(\d{2})", r"\1:\2", s)
    s = re.sub(r"(?<!\d)(\d{1,2})h(?!\d)", r"\1:00", s)
    low = s.lower()

    # Mots relatifs : demain / après-demain / aujourd'hui (+ heure optionnelle).
    for kw, delta in _REL.items():
        if low.startswith(kw):
            rest = low[len(kw):].strip().lstrip("à").strip()
            base = dt.datetime.now(tz) + dt.timedelta(days=delta)
            hh, mm = 9, 0
            if "soir" in low:
                hh = 19
            elif "midi" in low:
                hh = 12
            m = re.search(r"(\d{1,2}):(\d{2})", rest)
            if m:
                hh, mm = int(m.group(1)), int(m.group(2))
            elif re.fullmatch(r"\d{1,2}", rest):
                hh = int(rest)
            return base.replace(hour=hh, minute=mm, second=0, microsecond=0)

    # ISO d'abord (rapide, sans surprise).
    try:
        d = dt.datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=tz)
    except ValueError:
        pass
    # Repli dateutil (gère 20/06/2026, dayfirst pour le format FR).
    try:
        d = duparser.parse(s, dayfirst=True, fuzzy=True)
        return d if d.tzinfo else d.replace(tzinfo=tz)
    except (ValueError, OverflowError, TypeError):
        return None


def _as_aware(d) -> dt.datetime:
    if isinstance(d, dt.datetime):
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc)


@mcp.tool()
def prochains_evenements(jours: int = 7) -> str:
    """Liste les événements de l'agenda sur les `jours` prochains jours."""
    if not _CALDAV_OK:
        return _unavailable()
    url, user, pwd = _conf()
    if not url:
        return "Agenda non configuré (KALEY_CALDAV_URL manquant)."
    tz = _tz()
    try:
        r = httpx.request("PROPFIND", url, auth=(user, pwd), timeout=15,
                          headers={"Depth": "1"})
        hrefs = re.findall(r"href>([^<]+\.ics)</", r.text, re.I)
        now = dt.datetime.now(dt.timezone.utc)
        horizon = now + dt.timedelta(days=jours)
        events = []
        with httpx.Client(auth=(user, pwd), timeout=15) as c:
            for h in hrefs:
                full = h if h.startswith("http") else _BASE + h
                cal = ICalendar.from_ical(c.get(full).text)
                for comp in cal.walk("VEVENT"):
                    sdt = _as_aware(comp.get("dtstart").dt)
                    if now <= sdt <= horizon:
                        events.append((sdt, str(comp.get("summary", "(sans titre)"))))
    except Exception as e:  # noqa: BLE001
        return f"Agenda indisponible ({type(e).__name__})."
    if not events:
        return f"Aucun événement dans les {jours} prochains jours."
    events.sort()
    return "\n".join(f"- {s.astimezone(tz).strftime('%a %d/%m à %H:%M')} : {summ}"
                     for s, summ in events[:30])


@mcp.tool()
def creer_evenement(titre: str, debut: str, fin: str = "") -> str:
    """Crée un événement dans l'agenda.

    `debut`/`fin` acceptent : ISO (« 2026-06-20T14:30 »), « 20/06/2026 14h30 »,
    ou relatif « demain 15h » / « après-demain 9h ». Si `fin` est vide, durée 1h.
    Préfère donner une date absolue calculée depuis aujourd'hui.
    """
    if not _CALDAV_OK:
        return _unavailable()
    url, user, pwd = _conf()
    if not url:
        return "Agenda non configuré (KALEY_CALDAV_URL manquant)."
    tz = _tz()
    start = _parse_dt(debut, tz)
    if start is None:
        return (f"Date de début incomprise : « {debut} ». Donne par ex. "
                "« 2026-06-20T14:30 », « 20/06/2026 14h30 » ou « demain 15h ».")
    end = _parse_dt(fin, tz) if fin.strip() else None
    if end is None or end <= start:
        end = start + dt.timedelta(hours=1)
    try:
        su = start.astimezone(dt.timezone.utc)
        eu = end.astimezone(dt.timezone.utc)
        uid = str(uuid.uuid4())
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        # Échappe les caractères iCal sensibles dans le titre.
        t = titre.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
        ical = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Kaley//FR\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\nDTSTAMP:{stamp}\r\n"
            f"DTSTART:{su.strftime('%Y%m%dT%H%M%SZ')}\r\n"
            f"DTEND:{eu.strftime('%Y%m%dT%H%M%SZ')}\r\n"
            f"SUMMARY:{t}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        client = caldav.DAVClient(url=url, username=user, password=pwd)
        client.calendar(url=url).save_event(ical)
    except Exception as e:  # noqa: BLE001
        return f"Création impossible ({type(e).__name__}: {e})."
    return f"Événement créé : « {titre} » le {start.strftime('%A %d/%m à %H:%M')}."


if __name__ == "__main__":
    mcp.run()
