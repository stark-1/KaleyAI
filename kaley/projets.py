# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""MODE PROJET — Kaley travaille activement sur un projet et ENCHAÎNE les étapes.

Un projet = un objectif + des étapes ordonnées (tables ``projects`` /
``project_steps``). Kaley avance une étape via l'exécuteur de fond (runner) ;
quand l'étape finit, elle ENCHAÎNE seule sur la suivante — sauf si :
  - l'étape est BLOQUÉE (info/décision de Tille manquante) → elle s'arrête et demande ;
  - l'action a des CONSÉQUENCES (tiers, argent, engagement) → l'étape se déclare
    bloquée plutôt que forcer (les garde-fous confirm.ask restent actifs en fond) ;
  - la limite d'enchaînement est atteinte (KALEY_PROJET_MAX_CHAINE, déf. 5) →
    point d'étape et demande « je continue ? » (anti-emballement).
Le compteur d'enchaînement repart à zéro à chaque interaction de Tille sur le
projet. Kill-switch : KALEY_PROJETS=0. Reprise après redémarrage : héritée du
runner (in_progress → pending) + statuts en base.
"""
from __future__ import annotations

import logging
import os

from kaley.tools import tool

log = logging.getLogger("kaley.projets")

_BLOQUE_MARK = "[BLOQUE]"


def enabled() -> bool:
    return os.environ.get("KALEY_PROJETS", "1").strip().lower() not in ("0", "false", "no", "off")


def _tool_si_actif(**kw):
    """Comme @tool, mais N'ENREGISTRE PAS si KALEY_PROJETS=0 (revue 16/08 : un
    simple import — /projets, accueil vocal — contournait le kill-switch en
    ré-enregistrant les outils via les décorateurs). La fonction reste appelable
    en direct ; seuls les schémas envoyés au LLM sont concernés."""
    def deco(fn):
        return tool(**kw)(fn) if enabled() else fn
    return deco


_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


async def _notify_runtime(text: str) -> None:
    if _bot is None or _owner_chat_id is None:
        return
    try:
        from kaley import notify
        await notify.push(_bot, _owner_chat_id, text)
    except Exception as exc:  # noqa: BLE001
        log.warning("notif projets KO : %s", exc)


async def reconcile_steps() -> None:
    """Job périodique du cerveau (revue 16/08 bis) : une étape 'en_cours' dont la
    tâche runner est FINIE (hook interrompu par crash/verrou) ou DISPARUE ne doit
    pas rester figée à vie. On rejoue la fin (completed → on_task_done) ou on
    relance l'étape (tâche perdue)."""
    if not enabled():
        return
    from datetime import datetime, timedelta, timezone
    seuil = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    rows = [dict(r) for r in _db().query(
        "SELECT s.*, t.status AS tstatus, t.result AS tresult FROM project_steps s "
        "LEFT JOIN tasks t ON t.id = s.task_id "
        "WHERE s.status='en_cours' AND coalesce(s.updated_at, s.created_at) < ?", (seuil,))]
    for s in rows:
        if s["tstatus"] in ("pending", "in_progress"):
            continue                      # la tâche vit encore : rien à faire
        if s["tstatus"] == "completed":
            log.warning("Étape #%s figée (hook interrompu) — je rejoue la fin.", s["id"])
            await on_task_done(s["task_id"], s.get("tresult") or "", True,
                               notify=_notify_runtime)
        elif s["tstatus"] == "failed":
            await on_task_done(s["task_id"], s.get("tresult") or "échec", False,
                               notify=_notify_runtime)
        else:                             # tâche annulée/disparue : relancer l'étape
            log.warning("Étape #%s sans tâche — relance.", s["id"])
            p = _find(s["project_id"])
            if p and p["status"] == "actif":
                _step_update(s["id"], status="a_faire", task_id=None)
                _lancer_etape(p, next(x for x in _steps(p["id"]) if x["id"] == s["id"]))
            else:
                _step_update(s["id"], status="a_faire", task_id=None)
    if rows:
        await maj_banniere()


def _max_chaine() -> int:
    try:
        return max(1, int(os.environ.get("KALEY_PROJET_MAX_CHAINE", "5")))
    except ValueError:
        return 5


# ---------------------------------------------------------------------------
# Accès données
# ---------------------------------------------------------------------------
def _db():
    from kaley.db import get_db
    return get_db()


def _find(ref) -> dict | None:
    """Projet par id numérique ou par nom. Sans ref : l'unique projet ACTIF.

    Durci (revue 16/08 bis) : nom EXACT prioritaire (un projet « 2024 » n'est
    plus éclipsé par l'id 2024 — l'id ne joue que si aucun nom exact ne matche),
    et % / _ échappés dans le LIKE (un nom « 100% coton » ne matche plus tout)."""
    db = _db()
    s = str(ref or "").strip()
    if s:
        low = s.lower()
        row = db.query_one("SELECT * FROM projects WHERE lower(nom)=? "
                           "ORDER BY status!='termine' DESC, id DESC", (low,))
        if row:
            return dict(row)
        if s.isdigit():
            row = db.query_one("SELECT * FROM projects WHERE id=?", (int(s),))
            if row:
                return dict(row)
        esc = low.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for extra in ("AND status!='termine' ", ""):
            row = db.query_one(
                "SELECT * FROM projects WHERE lower(nom) LIKE ? ESCAPE '\\' "
                f"{extra}ORDER BY id DESC", (f"%{esc}%",))
            if row:
                return dict(row)
        return None
    actifs = db.query("SELECT * FROM projects WHERE status='actif'")
    return dict(actifs[0]) if len(actifs) == 1 else None


def _steps(pid: int) -> list[dict]:
    return [dict(r) for r in _db().query(
        "SELECT * FROM project_steps WHERE project_id=? ORDER BY ordre, id", (pid,))]


def _touch(pid: int, **cols) -> None:
    from kaley.db import now_iso
    sets = ", ".join(f"{k}=?" for k in cols) + ", updated_at=?"
    _db().execute(f"UPDATE projects SET {sets} WHERE id=?",
                  (*cols.values(), now_iso(), pid))


def _step_update(sid: int, **cols) -> None:
    from kaley.db import now_iso
    sets = ", ".join(f"{k}=?" for k in cols) + ", updated_at=?"
    _db().execute(f"UPDATE project_steps SET {sets} WHERE id=?",
                  (*cols.values(), now_iso(), sid))


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------
_ICO = {"a_faire": "▫️", "en_cours": "🔄", "fait": "✅", "bloque": "🛑", "annule": "✖️"}


def _detail_text(p: dict) -> str:
    steps = _steps(p["id"])
    faits = sum(1 for s in steps if s["status"] == "fait")
    lignes = [f"📁 Projet #{p['id']} — {p['nom']} [{p['status'].upper()}] "
              f"({faits}/{len(steps)} étapes faites)"]
    if p.get("objectif"):
        lignes.append(f"🎯 {p['objectif']}")
    for s in steps:
        lignes.append(f"  {_ICO.get(s['status'], '•')} {s['ordre']}. {s['titre']}"
                      + (f" — {s['resultat'][:80]}" if s["status"] == "fait" and s["resultat"] else "")
                      + (f" — 🛑 {s['resultat'][:120]}" if s["status"] == "bloque" and s["resultat"] else ""))
    if p.get("notes"):
        lignes.append(f"🗒 Notes : {p['notes'][:400]}")
    nxt = next((s for s in _steps(p["id"]) if s["status"] == "a_faire"), None)
    if p["status"] == "actif":
        lignes.append(f"➡️ Prochaine étape : {nxt['titre']}" if nxt
                      else "➡️ Plus d'étape à faire — clôturer ou en ajouter.")
    return "\n".join(lignes)


# ---------------------------------------------------------------------------
# Moteur : lancer une étape, enchaîner à la fin
# ---------------------------------------------------------------------------
def _prompt_etape(p: dict, s: dict) -> str:
    faits = [x for x in _steps(p["id"]) if x["status"] == "fait"]
    ctx = "\n".join(f"- {x['titre']} → {(x['resultat'] or 'fait')[:150]}" for x in faits[-5:])
    return (f"[Étape de projet — exécute-la MAINTENANT]\n"
            f"Projet « {p['nom']} » — objectif : {p['objectif'] or p['nom']}.\n"
            f"Étape {s['ordre']} : {s['titre']}." + (f" Détail : {s['detail']}" if s["detail"] else "")
            + (f"\nDéjà fait :\n{ctx}" if ctx else "")
            + (f"\nNotes du projet : {p['notes'][:300]}" if p.get("notes") else "")
            + "\n\nRÈGLES : si tu es BLOQUÉE (info ou décision de Tille manquante) ou si "
              "l'étape exige une action À CONSÉQUENCES (envoyer quelque chose à un tiers, "
              "dépenser, engager Tille), NE FORCE PAS : commence ta réponse par [BLOQUE] "
              "et dis précisément ce qu'il te faut. Si un outil répond « annulé », "
              "« refus » ou « pas de validation » : l'action N'A PAS eu lieu — commence "
              "aussi par [BLOQUE] et explique. Sinon, fais le travail et rends un "
              "résultat CONCRET (pas un plan).")


def _lancer_etape(p: dict, s: dict) -> None:
    """Met l'étape en file dans le runner (elle s'exécutera en fond)."""
    tid = _db().add_task(f"Projet {p['nom']} · étape {s['ordre']} : {s['titre'][:60]}",
                         level="normal", payload=_prompt_etape(p, s))
    _step_update(s["id"], status="en_cours", task_id=tid)
    log.info("Projet #%s : étape %s lancée (tâche #%s).", p["id"], s["ordre"], tid)


async def on_task_done(task_id: int, result: str, ok: bool, notify=None) -> bool:
    """Appelé par le runner quand une tâche finit. Renvoie True si c'était une
    étape de projet (le runner n'envoie alors PAS sa notification générique)."""
    handled = await _on_task_done_core(task_id, result, ok, notify)
    if handled:
        await maj_banniere()          # info pure : la bannière suit l'état
    return handled


async def _on_task_done_core(task_id: int, result: str, ok: bool, notify=None) -> bool:
    if not enabled():
        return False
    row = _db().query_one("SELECT * FROM project_steps WHERE task_id=?", (task_id,))
    if row is None:
        return False
    s = dict(row)
    if s["status"] != "en_cours":
        return False               # étape déjà tranchée par Tille : ne rien écraser
    p = _find(s["project_id"])
    if p is None:
        return False

    async def _say(text: str) -> None:
        if notify is not None:
            try:
                await notify(text)
            except Exception as exc:  # noqa: BLE001
                log.warning("notif projet KO : %s", exc)

    head = f"📁 {p['nom']} · étape {s['ordre']} ({s['titre']})"
    if not ok:
        _step_update(s["id"], status="bloque", resultat=f"échec technique : {result[:300]}")
        await _say(f"🛑 {head} : échec technique — {result[:200]}\n"
                   "Je n'enchaîne pas. Dis-moi comment tu veux procéder.")
        return True
    if (result or "").lstrip().startswith(_BLOQUE_MARK):
        raison = result.lstrip()[len(_BLOQUE_MARK):].strip()
        _step_update(s["id"], status="bloque", resultat=raison[:500])
        await _say(f"🛑 {head} : BLOQUÉE.\n{raison[:600]}\n"
                   "J'attends ta réponse pour continuer le projet.")
        return True

    _step_update(s["id"], status="fait", resultat=(result or "")[:1000])
    reste = [x for x in _steps(p["id"]) if x["status"] == "a_faire"]
    if not reste:
        await _say(f"✅ {head} : fait.\n{(result or '')[:500]}\n\n"
                   f"🏁 C'était la DERNIÈRE étape du projet « {p['nom']} » ! "
                   "Dis « clôture le projet » pour l'archiver, ou ajoute des étapes.")
        return True

    chaine = (p.get("chaine") or 0) + 1
    _touch(p["id"], chaine=chaine)
    if p["status"] != "actif":
        await _say(f"✅ {head} : fait. (Projet en {p['status']} — je n'enchaîne pas.)")
        return True
    if chaine >= _max_chaine():
        _touch(p["id"], chaine=0)
        await _say(f"✅ {head} : fait.\n{(result or '')[:400]}\n\n"
                   f"⏸ J'ai enchaîné {chaine} étapes d'affilée — je marque une pause "
                   f"volontaire (anti-emballement). Point :\n{_detail_text(_find(p['id']))}\n"
                   "Dis « continue » pour reprendre.")
        return True

    nxt = reste[0]
    _lancer_etape(_find(p["id"]), nxt)
    await _say(f"✅ {head} : fait.\n{(result or '')[:400]}\n\n"
               f"⏩ J'enchaîne : étape {nxt['ordre']} — {nxt['titre']}.")
    return True


# ---------------------------------------------------------------------------
# BANNIÈRE ÉPINGLÉE Telegram — état de TOUS les projets, info PURE (aucun
# effet sur le comportement). Un seul message, épinglé une fois, ÉDITÉ ensuite.
# ---------------------------------------------------------------------------
def _pin_path():
    from kaley.config import config
    return config.workspace / "projets_pin.json"


def _pin_state() -> dict:
    import json
    try:
        return json.loads(_pin_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _pin_save(st: dict) -> None:
    """Écriture ATOMIQUE (tmp + rename, revue 16/08) : un crash mi-écriture
    laissait un JSON tronqué → bannière orpheline jamais rééditée."""
    import json
    try:
        tmp = _pin_path().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(st), encoding="utf-8")
        tmp.replace(_pin_path())
    except Exception:  # noqa: BLE001
        pass


async def _tg(method: str, **payload):
    """API Bot HTTP directe (marche depuis n'importe quel contexte). Best-effort."""
    from kaley.config import config
    if not config.telegram_token or config.owner_chat_id is None:
        return None
    import httpx
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(f"https://api.telegram.org/bot{config.telegram_token}/{method}",
                             json={"chat_id": config.owner_chat_id, **payload})
        return r.json() if r.status_code == 200 else None
    except Exception as exc:  # noqa: BLE001
        log.debug("bannière %s KO : %s", method, exc)
        return None


def _resume_etape(s: dict) -> str:
    if s["status"] == "en_cours":
        return f"🔄 étape {s['ordre']} en cours ({s['titre'][:40]})"
    if s["status"] == "bloque":
        return f"🛑 bloqué étape {s['ordre']} — attend ta réponse"
    return ""


def _banniere_texte() -> str | None:
    """Texte de la bannière : TOUS les projets non clôturés. None si aucun.
    BORNÉ à la limite Telegram (revue 16/08 bis : un texte > 4096 rendait la
    bannière inéditable → état FIGÉ épinglé en tête de chat)."""
    rows = [dict(r) for r in _db().query(
        "SELECT * FROM projects WHERE status!='termine' ORDER BY id")]
    if not rows:
        return None
    lignes = ["📁 PROJETS — où on en est (mis à jour tout seul)"]
    for i, p in enumerate(rows):
        if i >= 10:
            lignes.append(f"… et {len(rows) - 10} autre(s) projet(s) — /projets pour tout voir")
            break
        steps = _steps(p["id"])
        faits = sum(1 for s in steps if s["status"] == "fait")
        vivant = next((_resume_etape(s) for s in steps if _resume_etape(s)), "")
        if p["status"] == "pause":
            vivant = "⏸ en pause"
        elif not vivant:
            nxt = next((s for s in steps if s["status"] == "a_faire"), None)
            vivant = f"➡️ prochaine : {nxt['titre'][:40]}" if nxt else "🏁 tout est fait — à clôturer ?"
        lignes.append(f"• {p['nom'][:60]} : {faits}/{len(steps)} ✅ · {vivant}")
    texte = "\n".join(lignes)
    return texte[:3900] + ("\n… (tronqué — /projets pour le détail)" if len(texte) > 3900 else "")


_banniere_lock = None      # asyncio.Lock créé paresseusement (par process)


async def maj_banniere() -> None:
    """Crée/édite/retire la bannière épinglée. Jamais bloquant, jamais d'exception.

    Durci (revue 16/08) : VERROU par process (deux étapes qui finissent en même
    temps créaient deux bannières), texte inchangé = AUCUN appel réseau, et
    pendant une CRISE active la bannière n'est jamais (ré)épinglée — le rouge
    🔴 garde l'en-tête Telegram."""
    global _banniere_lock
    import asyncio as _aio
    if _banniere_lock is None:
        _banniere_lock = _aio.Lock()
    from kaley.filelock import flock
    async with _banniere_lock:                        # course intra-process
        try:
            with flock(_pin_path()):                  # course INTER-process (3 programmes)
                texte = _banniere_texte()
                st = _pin_state()
                mid = st.get("message_id")
                try:
                    from kaley import crise as _crise
                    crise_active = _crise.is_active()
                except Exception:  # noqa: BLE001
                    crise_active = False
                if texte is None:
                    if mid:                           # plus de projet → on nettoie
                        await _tg("unpinChatMessage", message_id=mid)
                        await _tg("deleteMessage", message_id=mid)
                        _pin_save({})
                    return
                if texte == st.get("texte") and (st.get("pinned") or crise_active):
                    return                            # rien de neuf : zéro appel réseau
                if mid:
                    r = await _tg("editMessageText", message_id=mid, text=texte)
                    if r is not None or texte == st.get("texte"):
                        pinned = bool(st.get("pinned"))
                        if not pinned and not crise_active:
                            # Bannière née PENDANT une crise (non épinglée) : on
                            # l'épingle maintenant que le rouge a rendu l'antenne.
                            await _tg("pinChatMessage", message_id=mid,
                                      disable_notification=True)
                            pinned = True
                        _pin_save({"message_id": mid, "texte": texte, "pinned": pinned})
                        return
                r = await _tg("sendMessage", text=texte, disable_notification=True)
                new_id = ((r or {}).get("result") or {}).get("message_id")
                if new_id:
                    pinned = False
                    if not crise_active:              # le 🔴 de crise garde l'en-tête
                        await _tg("pinChatMessage", message_id=new_id,
                                  disable_notification=True)
                        pinned = True
                    _pin_save({"message_id": new_id, "texte": texte, "pinned": pinned})
        except Exception as exc:  # noqa: BLE001 — la bannière est un bonus, jamais une panne
            log.debug("maj_banniere KO : %s", exc)


def resume_vocal() -> str:
    """Une phrase d'état pour l'accueil téléphonique/vocal. '' si rien en cours."""
    try:
        rows = [dict(r) for r in _db().query(
            "SELECT * FROM projects WHERE status='actif'")]
        if not rows:
            return ""
        bloques = 0
        for p in rows:
            if any(s["status"] == "bloque" for s in _steps(p["id"])):
                bloques += 1
        n = len(rows)
        base = "Un projet en cours" if n == 1 else f"{n} projets en cours"
        if bloques:
            base += f", {'un' if bloques == 1 else bloques} bloqué en attente de ta réponse"
        return base + ". "
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------------------
# Outils exposés au LLM
# ---------------------------------------------------------------------------
@_tool_si_actif(
    name="projet_creer",
    description="Crée un PROJET sur lequel tu vas travailler ACTIVEMENT en fond : un "
                "objectif + des étapes ordonnées. Si la demande de Tille est floue, "
                "découpe D'ABORD les étapes avec lui, puis crée. Ensuite, "
                "projet_avancer lance le travail — tu enchaînes seule d'étape en étape.",
    parameters={"type": "object", "properties": {
        "nom": {"type": "string", "description": "Nom court du projet (ex. « Déménagement »)."},
        "objectif": {"type": "string", "description": "Le résultat final attendu, en une phrase."},
        "etapes": {"type": "array", "items": {"type": "string"},
                   "description": "Les étapes DANS L'ORDRE, chacune concrète et réalisable seule."},
        "lancer": {"type": "boolean", "description": "Commencer tout de suite la 1re étape (défaut true)."}},
        "required": ["nom", "objectif", "etapes"]})
async def projet_creer(nom: str, objectif: str, etapes, lancer: bool = True) -> str:
    if not enabled():
        return "Mode projet désactivé (KALEY_PROJETS=0)."
    from kaley.db import now_iso
    if isinstance(etapes, str):
        # Le modèle envoie parfois la liste en TEXTE (revue : itérée caractère
        # par caractère → 36 « étapes » d'une lettre). On découpe proprement.
        import json as _json, re as _re
        s = etapes.strip()
        if s.startswith("["):
            try:
                etapes = _json.loads(s)
            except _json.JSONDecodeError:
                etapes = None
        if isinstance(etapes, str) or etapes is None:
            etapes = [_re.sub(r"^\s*(?:\d+[.)]|[-•*])\s*", "", l)
                      for l in s.splitlines() if l.strip()]
    etapes = [str(e).strip() for e in (etapes or []) if str(e).strip()]
    nom = nom.strip()[:120]
    if not nom or not etapes:
        return "Il me faut un nom et au moins une étape."
    db = _db()
    cur = db.execute("INSERT INTO projects(created_at, nom, objectif) VALUES (?,?,?)",
                     (now_iso(), nom.strip(), objectif.strip()))
    pid = cur.lastrowid
    for i, e in enumerate(etapes, start=1):
        db.execute("INSERT INTO project_steps(project_id, created_at, ordre, titre) "
                   "VALUES (?,?,?,?)", (pid, now_iso(), i, e[:300]))
    p = _find(pid)
    out = f"📁 Projet #{pid} « {nom} » créé — {len(etapes)} étapes.\n"
    if lancer:
        _lancer_etape(p, _steps(pid)[0])
        out += "🚀 Je commence l'étape 1 en fond ; j'enchaînerai seule (sauf blocage ou conséquence)."
    else:
        out += "En attente — « avance sur le projet » pour démarrer."
    await maj_banniere()
    return out


@_tool_si_actif(
    name="projet_etat",
    description="Où en est un projet (ou tous) : étapes faites/en cours/bloquées, "
                "prochaine étape. Utilise-le dès que Tille demande « où en est… ».",
    parameters={"type": "object", "properties": {
        "projet": {"type": "string", "description": "Nom ou n° du projet (vide = tous les projets)."}},
        "required": []})
async def projet_etat(projet: str = "") -> str:
    if not enabled():
        return "Mode projet désactivé (KALEY_PROJETS=0)."
    if projet.strip():
        p = _find(projet)
        if p is None:
            return f"Projet « {projet} » introuvable."
        return _detail_text(p)
    rows = _db().query("SELECT * FROM projects WHERE status!='termine' ORDER BY id DESC")
    if not rows:
        return "Aucun projet en cours. « Nouveau projet : … » pour en lancer un."
    return "\n\n".join(_detail_text(dict(r)) for r in rows[:5])


@_tool_si_actif(
    name="projet_avancer",
    description="(Re)lance le travail sur un projet : exécute la prochaine étape à "
                "faire, puis tu enchaînes seule. À appeler quand Tille dit « continue », "
                "« avance », « reprends le projet », ou après avoir débloqué une étape.",
    parameters={"type": "object", "properties": {
        "projet": {"type": "string", "description": "Nom ou n° (vide = l'unique projet actif)."}},
        "required": []})
async def projet_avancer(projet: str = "") -> str:
    if not enabled():
        return "Mode projet désactivé (KALEY_PROJETS=0)."
    p = _find(projet)
    if p is None:
        if projet.strip():
            return "Projet introuvable — précise le nom (projet_etat pour la liste)."
        # Sans nom : dire la VÉRITÉ selon le cas (revue 16/08 : on affirmait
        # « plusieurs projets actifs » même quand il y en avait zéro).
        actifs = _db().query_one("SELECT count(*) c FROM projects WHERE status='actif'")["c"]
        if actifs == 0:
            pauses = [r["nom"] for r in _db().query(
                "SELECT nom FROM projects WHERE status='pause' LIMIT 3")]
            return ("Aucun projet actif." + (f" En pause : {', '.join(pauses)} — "
                    "dis-moi lequel reprendre." if pauses else " « Nouveau projet : … » pour en lancer un."))
        return "Plusieurs projets actifs — dis-moi lequel."
    if p["status"] == "termine":
        return f"Le projet « {p['nom']} » est terminé/archivé."
    if p["status"] == "pause":
        _touch(p["id"], status="actif")
        p = _find(p["id"])
        await maj_banniere()
    _touch(p["id"], chaine=0)          # interaction de Tille → compteur remis à zéro
    steps = _steps(p["id"])
    if any(s["status"] == "en_cours" for s in steps):
        return f"Une étape est déjà en cours sur « {p['nom']} » — je te notifie dès qu'elle finit."
    bloquee = next((s for s in steps if s["status"] == "bloque"), None)
    if bloquee:
        return (f"🛑 L'étape {bloquee['ordre']} « {bloquee['titre']} » est bloquée : "
                f"{(bloquee['resultat'] or '')[:300]}\nRéponds-moi, puis je la débloque "
                "(projet_maj action=etape_debloquer).")
    nxt = next((s for s in steps if s["status"] == "a_faire"), None)
    if nxt is None:
        return f"Toutes les étapes de « {p['nom']} » sont faites — clôturer (projet_maj terminer) ?"
    _lancer_etape(p, nxt)
    await maj_banniere()
    return f"🚀 J'avance sur « {p['nom']} » : étape {nxt['ordre']} — {nxt['titre']} (en fond)."


@_tool_si_actif(
    name="projet_maj",
    description="Modifie un projet : note (ajouter une info), etape_ajouter (nouvelle "
                "étape en fin), etape_faite (marquer faite à la main, n° dans `etape`), "
                "etape_debloquer (relancer une étape bloquée avec la réponse de Tille "
                "dans `texte`), pause, terminer (clôture le projet).",
    parameters={"type": "object", "properties": {
        "projet": {"type": "string", "description": "Nom ou n° du projet."},
        "action": {"type": "string",
                   "enum": ["note", "etape_ajouter", "etape_faite", "etape_debloquer",
                            "pause", "terminer"]},
        "texte": {"type": "string", "description": "Contenu (note, titre d'étape, ou réponse de Tille pour débloquer)."},
        "etape": {"type": "integer", "description": "N° d'étape concerné (pour etape_faite/etape_debloquer)."}},
        "required": ["projet", "action"]})
async def projet_maj(projet: str, action: str, texte: str = "", etape: int = 0) -> str:
    if not enabled():
        return "Mode projet désactivé (KALEY_PROJETS=0)."
    from kaley.db import now_iso
    p = _find(projet)
    if p is None:
        return f"Projet « {projet} » introuvable."
    pid = p["id"]
    _touch(pid, chaine=0)              # interaction de Tille
    if action == "note":
        if not texte.strip():
            return "Note vide."
        notes = (p.get("notes") or "").strip()
        from kaley import clock
        _touch(pid, notes=(notes + "\n" if notes else "")
               + f"[{clock.now_local().strftime('%Y-%m-%d')}] {texte.strip()}")
        return f"🗒 Noté sur « {p['nom']} »."
    if action == "etape_ajouter":
        if not texte.strip():
            return "Donne le titre de l'étape."
        ordre = max((s["ordre"] for s in _steps(pid)), default=0) + 1
        _db().execute("INSERT INTO project_steps(project_id, created_at, ordre, titre) "
                      "VALUES (?,?,?,?)", (pid, now_iso(), ordre, texte.strip()[:300]))
        return f"➕ Étape {ordre} ajoutée à « {p['nom']} » : {texte.strip()[:80]}"
    cible = next((s for s in _steps(pid) if s["ordre"] == etape), None) if etape else None
    if action == "etape_faite":
        if cible is None:
            return "Précise le n° d'étape (`etape`)."
        note = ""
        if cible["status"] == "en_cours" and cible.get("task_id"):
            # Neutraliser la tâche runner (revue 16/08 bis) : sinon sa fin
            # écrasait la validation de Tille et ENCHAÎNAIT quand même.
            t = _db().query_one("SELECT status FROM tasks WHERE id=?", (cible["task_id"],))
            if t and t["status"] == "pending":
                _db().execute("UPDATE tasks SET status='cancelled' WHERE id=?",
                              (cible["task_id"],))
                note = " (sa tâche en file est annulée)"
            else:
                note = " (sa tâche en cours finira dans le vide, sans enchaîner)"
        _step_update(cible["id"], status="fait", task_id=None,
                     resultat=texte.strip()[:500] or "fait (validé par Tille)")
        return f"✅ Étape {etape} marquée faite{note}."
    if action == "etape_debloquer":
        # GARDE (revue 16/08) : ne débloquer QUE du bloqué — relancer une étape
        # en_cours écrasait son task_id et la faisait exécuter DEUX fois.
        if cible is not None and cible["status"] != "bloque":
            return (f"L'étape {etape} n'est pas bloquée (elle est "
                    f"« {cible['status']} ») — rien à débloquer.")
        if cible is None:
            cible = next((s for s in _steps(pid) if s["status"] == "bloque"), None)
        if cible is None:
            return "Aucune étape bloquée."
        detail = (cible["detail"] + "\n" if cible["detail"] else "") + \
                 (f"Réponse de Tille : {texte.strip()}" if texte.strip() else "")
        _step_update(cible["id"], status="a_faire", detail=detail[:800], resultat=None, task_id=None)
        _lancer_etape(_find(pid), next(s for s in _steps(pid) if s["id"] == cible["id"]))
        return f"🔓 Étape {cible['ordre']} débloquée et relancée avec ta réponse."
    if action == "pause":
        _touch(pid, status="pause")
        return f"⏸ Projet « {p['nom']} » en pause (les étapes en cours finissent, pas d'enchaînement)."
    if action == "terminer":
        _touch(pid, status="termine")
        faits = sum(1 for s in _steps(pid) if s["status"] == "fait")
        return f"🏁 Projet « {p['nom']} » clôturé — {faits} étape(s) réalisée(s). Bravo !"
    return f"Action inconnue : {action}."
