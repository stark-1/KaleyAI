# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Poste de contrôle « centrale » de Kaley — dashboard web LIVE, PRIVÉ (Tailscale).

Sert une page unique (schéma de flux type salle de contrôle) + un endpoint JSON
`/api/status` rafraîchi côté client toutes les quelques secondes. Écoute sur l'IP
Tailscale (jamais le funnel public) : accessible uniquement depuis ton tailnet.

Lancé par `kaley-dashboard.service`. Aucune donnée sensible n'est exposée hors tailnet.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, HTMLResponse
from starlette.routing import Route

log = logging.getLogger("kaley.dashboard")
_HTML = Path(__file__).with_name("dashboard_index.html")
_LIVE = Path(__file__).with_name("live.html")   # page unifiée (téléphone + PC)
_cache: dict = {}
_inflight: set = set()      # clés en cours de rafraîchissement (anti-avalanche)


def _personalized(path) -> str:
    """HTML servi AVEC les noms de l'utilisateur (audit 26/07).

    Le README promet « elle se présente comme Nova partout, dashboard compris » :
    servir le fichier brut démentait cette promesse (titre, marque, « Kaley
    réfléchit… »). On applique la même substitution qu'au prompt système."""
    from kaley.config import personalize, config
    import re as _re
    html = personalize(path.read_text(encoding="utf-8"))
    # KALEY (tout-majuscules) : la regex de personalize est sensible à la casse.
    if config.assistant_name != "Kaley":
        html = _re.sub(r"(?<![\w-])KALEY(?![\w-])", config.assistant_name.upper(), html)
    return html


def _cached(key: str, ttl: float, fn):
    """Cache TTL en STALE-WHILE-REVALIDATE : à l'expiration, on sert l'ancienne
    valeur immédiatement et on rafraîchit en arrière-plan (thread). Évite qu'une
    requête /api/status paie plusieurs fetchs réseau d'affilée (pointes >5 s vues
    en logs quand openrouter+telegram+google+health expiraient ensemble)."""
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]

    def _refresh():
        try:
            val = fn()
        except Exception as e:  # noqa: BLE001
            val = {"error": f"{type(e).__name__}"}
        _cache[key] = (time.time(), val)
        _inflight.discard(key)

    if hit:  # valeur périmée : on la sert, le neuf arrive derrière
        if key not in _inflight:
            _inflight.add(key)
            threading.Thread(target=_refresh, daemon=True,
                             name=f"dash-refresh-{key}").start()
        return hit[1]
    _refresh()          # premier appel : pas le choix, on attend
    return _cache[key][1]


# --- collecteurs (locaux/rapides sauf mention) ---
def _proc_running(needle: str) -> bool:
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        if needle in cmd:
            return True
    return False


def _uptime() -> str:
    try:
        secs = float(Path("/proc/uptime").read_text().split()[0])
    except Exception:  # noqa: BLE001
        return "?"
    d, r = divmod(int(secs), 86400)
    h, r = divmod(r, 3600)
    m, _ = divmod(r, 60)
    return (f"{d}j " if d else "") + f"{h}h {m}min"


def _now_local():
    from kaley.config import config
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo(config.timezone))
    except Exception:  # noqa: BLE001
        n = datetime.now(timezone.utc)
    return n.strftime("%H:%M:%S"), n.strftime("%a %d %b %Y"), config.timezone


def _budget():
    from kaley.config import config
    from kaley.db import get_db
    db = get_db()
    from kaley.budget import _day_start_iso, _month_start_iso
    day = db.query_one("SELECT COALESCE(SUM(cost_usd),0) s FROM costs WHERE ts >= ?",
                       (_day_start_iso(),))["s"]
    month = db.query_one("SELECT COALESCE(SUM(cost_usd),0) s FROM costs WHERE ts >= ?",
                         (_month_start_iso(),))["s"]
    lim_m = float(config.budget.per_month or 0)
    return {"today": round(day, 3), "month": round(month, 3),
            "limit_month": lim_m, "limit_day": float(config.budget.per_day or 0),
            "pct": round(100 * month / lim_m, 1) if lim_m else 0.0}


def _openrouter():
    def _fetch():
        import httpx
        from kaley.config import config
        if not config.has_llm:
            return {"ok": False}
        h = {"Authorization": f"Bearer {config.openrouter_api_key}"}
        with httpx.Client(timeout=12) as c:
            cr = c.get("https://openrouter.ai/api/v1/credits", headers=h).json().get("data", {})
        total = float(cr.get("total_credits") or 0)
        used = float(cr.get("total_usage") or 0)
        return {"ok": True, "total": round(total, 2), "used": round(used, 2), "left": round(total - used, 2)}
    return _cached("openrouter", 90, _fetch)


def _telegram():
    """Joignabilité RÉELLE de l'API Bot Telegram (le canal principal !). Caché 60 s.
    Sans ce check, le monitoring restait VERT pendant une panne Telegram (le process
    cerveau tourne — il réessaie — mais le canal est mort).."""
    def _fetch():
        import httpx
        from kaley.config import config
        if not config.telegram_token:
            return {"ok": None}
        try:
            r = httpx.get(f"https://api.telegram.org/bot{config.telegram_token}/getMe",
                          timeout=5)
            return {"ok": r.status_code == 200}
        except Exception:  # noqa: BLE001
            return {"ok": False}
    return _cached("tgapi", 60, _fetch)


def _google_token():
    # Santé RÉELLE du jeton = est-ce que le refresh marche (status.alive), PAS l'âge.
    # L'ancien seuil « âge < 7 j » était un faux positif (le jeton refresh vit plus longtemps).
    # Caché 150 s : status() peut faire un refresh réseau quand l'access token a expiré.
    def _fetch():
        from kaley import google_auth
        st = google_auth.status()
        if not st.get("configured"):
            from kaley.config import config
            return {"present": (Path(config.workspace) / "google" / "token.json").exists(),
                    "age_days": None, "ok": None}
        age = st.get("age_days")
        return {"present": True, "age_days": round(age, 1) if age is not None else None,
                "ok": bool(st.get("alive"))}
    return _cached("gtoken", 150, _fetch)


def _health_map():
    """Dernier check par (category, connector) depuis la table health_checks."""
    from kaley.db import get_db
    rows = get_db().query(
        "SELECT category, connector, ok, latency_ms, ts FROM health_checks h1 "
        "WHERE ts = (SELECT MAX(ts) FROM health_checks h2 WHERE h2.category=h1.category AND h2.connector=h1.connector) "
        "GROUP BY category, connector")
    out = {}
    for r in rows:
        out[f"{r['category']}:{r['connector']}"] = {"ok": bool(r["ok"]), "ms": r["latency_ms"]}
    return out


def _mcp_status(hm):
    """État MCP restreint aux serveurs RÉELLEMENT configurés (ignore les
    connecteurs fantômes/renommés qui traînent dans health_checks)."""
    from kaley.config import config
    try:
        cfg = json.loads((Path(config.workspace) / "mcp.json").read_text())
        servers = list((cfg.get("mcpServers", cfg) or {}).keys())
    except Exception:  # noqa: BLE001
        servers = []
    total = len(servers) or 15
    checked = [(s, hm.get(f"mcp:{s}")) for s in servers]
    seen = [v for _, v in checked if v is not None]
    ok = sum(1 for v in seen if v["ok"])
    down = [s for s, v in checked if v is not None and not v["ok"]]
    return {"total": total, "ok": ok if seen else None, "down": down}


def _to_local_hm(ts: str) -> str:
    """ISO (UTC en base) -> HH:MM dans le fuseau de Tille (cohérence avec l'horloge)."""
    from kaley.config import config
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(config.timezone)).strftime("%H:%M")
    except Exception:  # noqa: BLE001
        return (ts or "")[11:16]


def _recent():
    from kaley.db import get_db
    rows = get_db().recent_messages(limit=7)
    out = []
    for r in reversed(list(rows)):
        from kaley.config import config as _cfg
        who = _cfg.owner_name if r["role"] == "user" else (
            _cfg.assistant_name if r["role"] == "assistant" else r["role"])
        txt = " ".join(str(r["content"] or "").split())[:70]
        out.append({"who": who, "t": _to_local_hm(r["ts"]), "txt": txt})
    return out[-7:]


def _counts():
    from kaley.db import get_db
    db = get_db()
    msgs = db.query_one("SELECT COUNT(*) n FROM messages")["n"]
    rem = db.query_one("SELECT COUNT(*) n FROM reminders WHERE status='active'")["n"]
    last = db.query_one("SELECT ts FROM messages ORDER BY id DESC LIMIT 1")
    return {"messages": msgs, "reminders": rem, "last_msg": (_to_local_hm(last["ts"]) if last else "—")}


def _tool_system(tool: str):
    t = (tool or "").strip()
    if t.startswith(("gmail", "agenda_google", "taches_google", "drive", "photos", "contacts", "creer_google_doc")):
        return "google"
    if t in ("web_search", "fetch_url", "download_file"):
        return "web"
    if t.startswith(("naviguer", "browse_page", "lire_page", "cliquer", "saisir", "screenshot_page",
                     "capture_navigateur", "elements_page", "fermer_navigateur")):
        return "browser"
    if t in ("recall", "remember", "oublier", "chercher_historique", "note_about_tille", "note_about_owner",
             "enregistrer_preference", "oublier_preference", "lister_preferences"):
        return "memory"
    if t.startswith("mcp_"):
        return "mcp"
    if t == "reflexion_approfondie":
        return "llm"
    return None


_CHANNELS = {"telegram", "sms", "appel"}


def _activity():
    """Activité RÉELLE (bus activity_log) sur une courte fenêtre → pilote les flux.
    Distingue une source CANAL (Tille) d'une source AUTONOME (heartbeat, initiative,
    rappel, brief…). Au repos : rien ne coule."""
    from kaley.db import get_db
    db = get_db()
    win = int(os.environ.get("KALEY_DASH_ACTIVE_WINDOW", "15") or 15)
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=win)).isoformat()
    now = datetime.now(timezone.utc)
    rows = db.query("SELECT source, system, detail, ts FROM activity_log WHERE ts >= ? "
                    "ORDER BY id DESC LIMIT 40", (cutoff,))
    systems, source, feed, last_age = set(), None, [], None
    for r in rows:
        try:
            age = (now - datetime.fromisoformat(r["ts"])).total_seconds()
        except Exception:  # noqa: BLE001
            continue
        if last_age is None:
            last_age = age
        if r["system"]:
            systems.add(r["system"])
        if source is None:
            source = r["source"]
        if len(feed) < 7:
            feed.append({"t": _to_local_hm(r["ts"]), "source": r["source"],
                         "system": r["system"], "detail": (r["detail"] or "")[:40]})
    if last_age is None:  # rien dans la fenêtre : depuis quand au repos ?
        lr = db.query_one("SELECT ts FROM activity_log ORDER BY id DESC LIMIT 1")
        if lr:
            try:
                last_age = (now - datetime.fromisoformat(lr["ts"])).total_seconds()
            except Exception:  # noqa: BLE001
                last_age = None
    active = bool(rows)
    autonomous = bool(source and source not in _CHANNELS)
    return {"active": active, "since": round(last_age) if last_age is not None else None,
            "systems": sorted(s for s in systems if s), "source": source,
            "channel": (source if source in _CHANNELS else None),
            "autonomous": autonomous, "llm": "llm" in systems, "feed": feed}


def _mcp_list(hm):
    from kaley.config import config
    try:
        cfg = json.loads((Path(config.workspace) / "mcp.json").read_text())
        servers = list((cfg.get("mcpServers", cfg) or {}).keys())
    except Exception:  # noqa: BLE001
        servers = []
    out = []
    for s in servers:
        v = hm.get(f"mcp:{s}")
        out.append({"name": s, "ok": (v["ok"] if v else None), "ms": (v["ms"] if v else None)})
    return out


def _apis(hm, orc, tok):
    apis = [
        {"key": "openrouter", "label": "OpenRouter (LLM)", "ok": bool(orc.get("ok")), "detail": (f"{orc.get('left')}$ restant" if orc.get("ok") else "indispo")},
        {"key": "google", "label": "Google OAuth", "ok": (tok.get("ok") is not False), "detail": (f"jeton {tok.get('age_days')} j" if tok.get("age_days") is not None else "présent")},
        {"key": "tavily", "label": "Tavily (web)", "ok": bool(os.environ.get("TAVILY_API_KEY", "").strip()), "detail": "clé OK" if os.environ.get("TAVILY_API_KEY") else "absente"},
    ]
    for k, v in sorted(hm.items()):
        if k.startswith("systeme:"):
            ms = v.get("ms")
            apis.append({"key": k, "label": k.split(":", 1)[1], "ok": v["ok"],
                         "detail": (f"{ms} ms" if ms else "ok")})
    return apis


def _engagements():
    """Engagements (promesses/attentes) pour le poste de contrôle : les OUVERTS
    avec retard éventuel, + compteurs 7 jours. Table absente/vide = bloc vide."""
    from datetime import datetime, timezone as _tz
    from kaley.db import get_db
    try:
        db = get_db()
        rows = db.query(
            "SELECT direction, qui, quoi, due_at, created_at FROM commitments "
            "WHERE status='open' ORDER BY (due_at IS NULL), due_at, id LIMIT 12")
        now = datetime.now(_tz.utc).isoformat()
        items = [{
            "dir": r["direction"], "qui": r["qui"],
            "quoi": " ".join(str(r["quoi"] or "").split())[:70],
            "due": (r["due_at"] or "")[:16].replace("T", " "),
            "late": bool(r["due_at"]) and r["due_at"] < now,
        } for r in rows]
        from datetime import datetime, timedelta, timezone
        il_y_a_7j = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        c = db.query(
            "SELECT SUM(status='open') AS o, "
            "SUM(status='done' AND settled_at >= ?) AS d7 "
            "FROM commitments", (il_y_a_7j,))[0]
        return {"items": items, "open": int(c["o"] or 0), "done7": int(c["d7"] or 0)}
    except Exception:  # noqa: BLE001 — table pas encore créée, etc.
        return {"items": [], "open": 0, "done7": 0}


def _reminders_list():
    from kaley.db import get_db
    rows = get_db().query("SELECT kind, spec, text FROM reminders WHERE status='active' ORDER BY id")
    out = []
    for r in rows:
        when = _to_local_dt(r["spec"]) if r["kind"] == "date" else f"{r['kind']} {r['spec']}"
        out.append({"when": when, "text": " ".join(str(r["text"] or "").split())[:64]})
    return out


def _to_local_dt(spec: str) -> str:
    from kaley.config import config
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.fromisoformat(spec)
        if dt.tzinfo is None:
            # Un spec naïf est LOCAL (même lecture que reminders/planning —
            # revue 16/08 bis : le dashboard le lisait UTC → affichage -4 h).
            from kaley import clock
            dt = dt.replace(tzinfo=clock.tz())
        return dt.astimezone(ZoneInfo(config.timezone)).strftime("%d/%m %H:%M")
    except Exception:  # noqa: BLE001
        return spec[:16]


def _cost_models():
    from kaley.db import get_db
    rows = get_db().query(
        "SELECT model, COUNT(*) n, ROUND(SUM(cost_usd),4) c FROM costs "
        "WHERE ts >= ? GROUP BY model ORDER BY c DESC LIMIT 6", (_ds(),))
    return [{"model": (r["model"] or "?").split("/")[-1][:22], "calls": r["n"], "cost": round(r["c"] or 0, 3)} for r in rows]


def _google_snapshot():
    def _fetch():
        from kaley import google_auth
        g = google_auth.service("gmail", "v1")
        unread = g.users().messages().list(userId="me", q="in:inbox is:unread", maxResults=1).execute().get("resultSizeEstimate", 0)
        nowu = datetime.now(timezone.utc)
        cal = google_auth.service("calendar", "v3")
        evs = cal.events().list(calendarId="primary", timeMin=nowu.isoformat(),
                                singleEvents=True, orderBy="startTime", maxResults=4).execute().get("items", [])
        events = []
        for e in evs:
            dt = e.get("start", {}).get("dateTime", "") or e.get("start", {}).get("date", "")
            events.append({"when": _to_local_dt(dt) if "T" in dt else dt, "summary": (e.get("summary", "?"))[:40]})
        return {"unread": unread, "events": events}
    return _cached("gsnap", 150, _fetch)


def _llm_latency():
    # Cutoff calculé en Python : les ts en base sont au format isoformat() (séparateur
    # 'T' + offset), incomparable en chaîne avec datetime('now') de sqlite (espace).
    from kaley.db import get_db
    cut = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    r = get_db().query_one(
        "SELECT ROUND(AVG(latency_ms)) a, COUNT(*) n FROM activity_log "
        "WHERE system='llm' AND latency_ms IS NOT NULL AND ts >= ?", (cut,))
    return {"avg_ms": (int(r["a"]) if r and r["a"] is not None else None), "n": (r["n"] if r else 0)}


def _cost_24h():
    from kaley.db import get_db
    cut = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    rows = get_db().query(
        "SELECT strftime('%Y-%m-%dT%H', ts) h, SUM(cost_usd) c FROM costs "
        "WHERE ts >= ? GROUP BY h", (cut,))
    by = {r["h"]: (r["c"] or 0) for r in rows}
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return [round(by.get((base - timedelta(hours=i)).strftime("%Y-%m-%dT%H"), 0.0), 4)
            for i in range(23, -1, -1)]


def _ext_nodes():
    """Nœuds distants (intégration optionnelle absente par défaut)."""
    return {"configured": False, "nodes": []}




def _agents():
    """Sous-agents convoqués : en cours (avec durée écoulée) + derniers terminés.
    Lit la table agent_runs alimentée par convoquer_agents (process cerveau)."""
    from kaley.db import get_db
    db = get_db()
    try:
        running = db.query("SELECT task, started_at, source FROM agent_runs "
                           "WHERE status='running' ORDER BY id DESC LIMIT 8")
        recent = db.query("SELECT task, status, finished_at FROM agent_runs "
                          "WHERE status!='running' ORDER BY id DESC LIMIT 5")
    except Exception:  # noqa: BLE001
        return {"active": 0, "running": [], "recent": []}
    now = datetime.now(timezone.utc)
    run = []
    for r in running:
        try:
            el = round((now - datetime.fromisoformat(r["started_at"])).total_seconds())
        except Exception:  # noqa: BLE001
            el = None
        run.append({"task": (r["task"] or "")[:70], "elapsed": el, "source": r["source"]})
    rec = [{"task": (r["task"] or "")[:70], "status": r["status"],
            "t": _to_local_hm(r["finished_at"] or "")} for r in recent]
    return {"active": len(run), "running": run, "recent": rec}


def _live_phone() -> list:
    """État de TOUS les nœuds live (téléphone, pc…) — page ouverte ou non."""
    try:
        from kaley import live_state
        return live_state.all_status()
    except Exception:  # noqa: BLE001
        return []


def build_status() -> dict:
    hm = _cached("health", 20, _health_map)
    if isinstance(hm, dict) and "error" in hm:
        hm = {}
    orc = _openrouter()
    tok = _google_token()
    k_on = _proc_running("kaley.main")
    tel_on = _proc_running("kaley.telephony")
    tclock, tdate, tz = _now_local()
    budget = _budget()
    budget["spark24"] = _cost_24h()
    mcp = _mcp_status(hm)
    from kaley.config import config as _cfg
    from kaley.db import get_db

    # LLM : santé RÉELLE = le vrai test de complétion (diagnostics systeme:llm,
    # rafraîchi /15 min), PAS l'endpoint /credits (qui peut avoir un blip sans que
    # le LLM soit down). Avant le 1er health-check : présence de la clé. orc = solde.
    llm_hc = hm.get("systeme:llm")
    llm_ok = bool(llm_hc["ok"]) if llm_hc is not None else _cfg.has_llm
    # Mémoire : vrai ping DB (au lieu d'un True codé en dur).
    try:
        get_db().query_one("SELECT 1 AS x")
        mem_ok = True
    except Exception:  # noqa: BLE001
        mem_ok = False

    tg = _telegram()
    components = [
        {"key": "llm", "label": "LLM · OpenRouter", "ok": llm_ok},
        {"key": "telegram", "label": "Telegram (canal)",
         "ok": bool(tg.get("ok")) if tg.get("ok") is not None else True},
        {"key": "google", "label": "Google", "ok": bool(tok.get("ok")) if tok.get("ok") is not None else tok.get("present", False)},
        {"key": "web", "label": "Web · Tavily", "ok": _proc_ok_config("tavily")},
        {"key": "mcp", "label": f"MCP {mcp['ok'] if mcp['ok'] is not None else '?'}/{mcp['total']}",
         "ok": (not mcp.get("down")) if mcp["ok"] is not None else True},
        {"key": "browser", "label": "Navigateur", "ok": True},
        {"key": "memory", "label": "Mémoire · Base", "ok": mem_ok},
    ]
    ac_stat = _ext_nodes()
    down = [c for c in components if not c["ok"]] + ([] if k_on else [1]) + ([] if tel_on else [1])
    glob = "ok" if not down else ("warn" if k_on else "down")

    gs = _google_snapshot()  # gère son propre cache (150 s)
    if not isinstance(gs, dict) or "error" in gs:
        gs = {}
    return {
        "clock": tclock, "date": tdate, "tz": tz, "uptime": _uptime(),
        "owner": __import__("kaley.config", fromlist=["config"]).config.owner_name,
        "assistant": __import__("kaley.config", fromlist=["config"]).config.assistant_name,
        "global": glob,
        "services": {"cerveau": k_on, "telephonie": tel_on, "dashboard": True},
        "budget": budget, "openrouter": orc, "google": tok,
        "components": components,
        # telegram = process cerveau UP **ET** API Bot joignable (un process qui
        # réessaie dans le vide n'est pas un canal vivant).
        "channels": {"telegram": k_on and (tg.get("ok") is not False),
                     "sms": tel_on, "appel": tel_on},
        "recent": _recent(), "counts": _counts(),
        "llm_latency": _llm_latency(),
        "activity": _activity(),
        "nodes": ac_stat,
        "live": _live_phone(),
        "agents": _agents(),
        "detail": {
            "mcp": _mcp_list(hm),
            "apis": _apis(hm, orc, tok),
            "reminders": _reminders_list(),
            "engagements": _engagements(),
            "cost_models": _cost_models(),
            "unread": gs.get("unread"),
            "events": gs.get("events", []),
        },
    }


def _proc_ok_config(key: str) -> bool:
    if key == "tavily":
        return bool(os.environ.get("TAVILY_API_KEY", "").strip())
    return True


# --- routes ---
async def page(request):
    try:
        return HTMLResponse(_personalized(_HTML))
    except Exception as e:  # noqa: BLE001
        return HTMLResponse(f"<h1>dashboard indisponible: {e}</h1>", status_code=500)


async def ingest_sensors(request):
    """Ingestion PUSH (télémétrie, réseau privé). Header X-Kaley-Token
    vérifié (défense en profondeur au-delà de Tailscale). Écrit en base ; le cerveau
    lit ensuite la dernière valeur par appareil."""
    from starlette.concurrency import run_in_threadpool
    from kaley import push_ingest
    if not push_ingest.check_token(request.headers.get("X-Kaley-Token")):
        return JSONResponse({"status": "forbidden"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "error", "detail": "JSON invalide"}, status_code=400)
    try:
        res = await run_in_threadpool(push_ingest.store, payload)
    except Exception as e:  # noqa: BLE001
        log.warning("ingest /sensors KO: %s", e)
        return JSONResponse({"status": "error", "detail": type(e).__name__}, status_code=500)
    return JSONResponse(res, status_code=200 if res.get("status") == "ok" else 400)


def _live_node(d: dict) -> str:
    return str(d.get("node") or "telephone")[:20]


async def live_page(request):
    """Page MODE LIVE téléphone (caméra/GPS/micro) — tailnet only."""
    try:
        return HTMLResponse(_personalized(_LIVE))
    except Exception as e:  # noqa: BLE001
        return HTMLResponse(f"<h1>live indisponible: {e}</h1>", status_code=500)


async def live_pc_page(request):
    """Alias PC : même page unifiée (elle détecte /pc → mode PC : écran/caméra/micro)."""
    return await live_page(request)


async def live_frame(request):
    from kaley import push_ingest, live_state
    if not push_ingest.check_token(request.headers.get("X-Kaley-Token")):
        return JSONResponse({"status": "forbidden"}, status_code=403)
    try:
        import base64
        d = await request.json()
        data = base64.b64decode(d.get("jpg_b64") or "")
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "error"}, status_code=400)
    if not data:
        return JSONResponse({"status": "error", "detail": "image vide"}, status_code=400)
    node = _live_node(d)
    await run_in_threadpool(live_state.save_frame, node, data)
    return JSONResponse({"status": "ok", "bytes": len(data)})




async def live_converse(request):
    """Mode CONVERSATION vocale : audio parlé → transcription → réponse de Kaley
    (agent, mémoire + outils natifs). La page joue la réponse en voix (navigateur)."""
    from kaley import push_ingest, voice
    if not push_ingest.check_token(request.headers.get("X-Kaley-Token")):
        return JSONResponse({"status": "forbidden"}, status_code=403)
    try:
        import base64
        audio = base64.b64decode((await request.json()).get("audio_b64") or "")
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "error"}, status_code=400)
    if not audio:
        return JSONResponse({"you": "", "kaley": ""})
    try:
        # LIVE : la latence prime → cloud d'abord (le STT local ~1,6x la durée de
        # l'audio sur ce CPU casserait le tour de parole) ; local en secours.
        text = (await voice.transcribe(audio, filename="live.webm",
                                       prefer_local=False) or "").strip()
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"you": "", "kaley": "", "detail": f"stt:{type(e).__name__}"})
    if not text:
        return JSONResponse({"you": "", "kaley": ""})   # silence → rien
    try:
        from kaley.toolset import ensure_loaded
        ensure_loaded()   # outils natifs (Google, mémoire, rappels…) — PAS de MCP ici
        from kaley.agent import get_agent
        reply = await get_agent().respond(text, channel="live")
    except Exception as e:  # noqa: BLE001
        log.warning("live converse KO: %s", e)
        reply = f"(désolée, erreur : {type(e).__name__})"
    return JSONResponse({"you": text, "kaley": (reply or "").strip()})


async def live_telemetry(request):
    from kaley import push_ingest, live_state
    if not push_ingest.check_token(request.headers.get("X-Kaley-Token")):
        return JSONResponse({"status": "forbidden"}, status_code=403)
    try:
        d = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "error"}, status_code=400)
    pos = d.get("position") or {}
    bat = d.get("battery") or {}
    fields = {}
    if pos.get("latitude") is not None:
        fields["position"] = {"lat": round(float(pos["latitude"]), 5),
                              "lon": round(float(pos["longitude"]), 5),
                              "acc": round(float(pos.get("accuracy") or 0))}
    if bat.get("percentage") is not None:
        fields["battery"] = {"pct": int(bat["percentage"]), "charging": bool(bat.get("charging"))}
    node = _live_node(d)
    await run_in_threadpool(lambda: live_state.touch(node, **fields))
    return JSONResponse({"status": "ok"})


async def live_frame_get(request):
    """Dernière image live d'un nœud (aperçu monitoring).

    ⚠️ Cette route sert une CAPTURE (caméra ou écran) : elle exige le même jeton
    que les routes d'écriture. Sans lui, n'importe qui joignant le port (un
    tailnet peut compter plusieurs personnes) verrait la dernière image.
    Jeton accepté en en-tête X-Kaley-Token ou en query `?k=` (les pages live
    l'ont déjà en localStorage)."""
    from starlette.responses import Response, JSONResponse
    from kaley import live_state, push_ingest
    supplied = (request.headers.get("X-Kaley-Token")
                or request.query_params.get("k")
                or request.query_params.get("token"))
    if not push_ingest.check_token(supplied):
        return JSONResponse({"error": "jeton requis"}, status_code=401)
    node = request.query_params.get("node", "telephone")
    data, _age = await run_in_threadpool(live_state.get_frame, node)
    if not data:
        return Response(b"", status_code=204)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


async def api_status(request):
    # Auth optionnelle : KALEY_DASHBOARD_AUTH=1 exige le jeton (recommandé si le
    # dashboard est exposé sur un réseau partagé). Défaut : ouvert en loopback.
    if os.environ.get("KALEY_DASHBOARD_AUTH", "0").strip() in ("1", "true", "yes", "on"):
        from kaley import push_ingest
        supplied = (request.headers.get("X-Kaley-Token")
                    or request.query_params.get("k")
                    or request.query_params.get("token"))
        if not push_ingest.check_token(supplied):
            return JSONResponse({"error": "jeton requis"}, status_code=401)
    # build_status fait des I/O bloquantes (OpenRouter, Google, sondes réseau) :
    # JAMAIS dans l'event loop → threadpool. Cache 3 s (aligné sur le polling
    # client 4 s) : multi-onglets = un seul build, zéro requête SQL redondante.
    from starlette.concurrency import run_in_threadpool
    try:
        return JSONResponse(await run_in_threadpool(
            _cached, "build_status", 3, build_status))
    except Exception as e:  # noqa: BLE001
        log.warning("status KO: %s", e)
        return JSONResponse({"error": str(e)}, status_code=500)


app = Starlette(routes=[
    Route("/", page, methods=["GET"]),
    Route("/api/status", api_status, methods=["GET"]),
    Route("/sensors", ingest_sensors, methods=["POST"]),   # ingestion push (générique)
    Route("/live", live_page, methods=["GET"]),            # page MODE LIVE téléphone (tailnet)
    Route("/live/pc", live_pc_page, methods=["GET"]),      # page MODE LIVE PC (écran+cam+micro)
    Route("/live/frame", live_frame, methods=["POST"]),    # image (caméra ou écran) en direct
    Route("/live/converse", live_converse, methods=["POST"]),  # conversation vocale bidirectionnelle
    Route("/live/telemetry", live_telemetry, methods=["POST"]),  # position + batterie
    Route("/live/frame.jpg", live_frame_get, methods=["GET"]),   # aperçu monitoring (?node=)
])


def _bind_host() -> str:
    """Repli SÛR sur 127.0.0.1 (loopback). On n'ouvre JAMAIS 0.0.0.0 (toutes
    interfaces) de son propre chef : pour exposer le dashboard sur ton réseau
    privé, pose explicitement KALEY_DASHBOARD_HOST=<ip> (ce que fait le service
    en prod). Défaut = local uniquement, comme l'annonce la doc."""
    return os.environ.get("KALEY_DASHBOARD_HOST") or "127.0.0.1"


def main() -> None:
    import uvicorn
    import kaley.config  # noqa: F401 — charge .env
    logging.basicConfig(level=logging.INFO)
    # On tait les libs bavardes — comme le cerveau (kaley/main.py). SANS ça, httpx
    # loggait chaque appel de santé en INFO, TOKEN Telegram COMPRIS EN CLAIR dans
    # journald (bot<token>/getMe, ~200 fois/jour). kaley.* reste en INFO.
    for _noisy in ("httpx", "httpcore", "telegram.ext.Updater", "telegram.ext.Application",
                   "apscheduler.scheduler", "apscheduler.executors.default"):
        logging.getLogger(_noisy).setLevel(logging.WARNING)
    host = _bind_host()
    port = int(os.environ.get("KALEY_DASHBOARD_PORT", "8090") or 8090)
    log.info("Dashboard Kaley sur http://%s:%d (tailnet privé)", host, port)
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
