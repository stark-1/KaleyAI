# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Cellule de crise — « mode militaire » de Kaley (COD-like).

Sur événement grave, Kaley active une cellule de crise inspirée d'un Centre
Opérationnel Départemental : Telegram « passe au rouge » (préfixe 🔴 sur tout
message sortant + bannière épinglée), une ÉQUIPE d'agents spécialisés débat
(les meilleurs modèles du marché, un rôle chacun), un CONTRADICTEUR attaque
leurs conclusions, puis la DIRECTION synthétise un plan d'action numéroté.
Tout est documenté dans un dossier dédié (`workspace/crise/<slug>/`) : brief,
transcription du débat, plan d'action, main courante (JOURNAL), RETEX final.

Garde-fous :
- GATE d'activation : un modèle puissant juge GO/NO-GO. Pas assez d'infos →
  questions. Pas justifié → REFUS motivé (Tille peut forcer explicitement).
- UNE seule crise à la fois ; kill-switch `KALEY_CRISE=0`.
- Escalade : niveau grave → SMS ; critique → SMS + appel (quotas notify).
- Suivi : point de situation automatique toutes les `KALEY_CRISE_SUIVI_MIN`
  minutes (déterministe, coût 0) tant que la crise est ouverte.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path

log = logging.getLogger("kaley.crise")

# Panel par défaut : les meilleurs modèles du marché (vérifiés dispo OpenRouter
# 2026-08-07). Surcharge : KALEY_CRISE_MODELS=a,b,c — round-robin sur les rôles.
_DEFAULT_PANEL = ("anthropic/claude-sonnet-4.5,openai/gpt-5.1,"
                  "google/gemini-2.5-pro,x-ai/grok-4.5")

_ROLES = [
    ("SITUATION & RENSEIGNEMENT",
     "Tu es l'officier RENSEIGNEMENT d'une cellule de crise. Établis la situation : "
     "faits AVÉRÉS vs incertains, sources, ce qu'on ignore et comment le savoir, "
     "chronologie. Zéro spéculation non étiquetée."),
    ("OPÉRATIONS",
     "Tu es le chef OPÉRATIONS d'une cellule de crise. Propose les actions "
     "IMMÉDIATES (0-2 h) et court terme (2-24 h), priorisées, avec pour chacune : "
     "qui, quoi, comment, critère de succès. Concret et exécutable par une seule "
     "personne aidée d'une assistante IA."),
    ("MOYENS & LOGISTIQUE",
     "Tu es le chef MOYENS/LOGISTIQUE d'une cellule de crise. Liste les ressources "
     "nécessaires et disponibles : matériel, argent, contacts/organismes à joindre "
     "(avec qui appeler en premier), documents à préparer, délais réalistes."),
    ("ANTICIPATION & RISQUES",
     "Tu es la cellule ANTICIPATION d'une cellule de crise. Décris les scénarios "
     "d'évolution (probable / pire / meilleur) à 24-72 h, les risques de second "
     "ordre, les points de bascule à surveiller et les déclencheurs d'action."),
    ("COMMUNICATION & LIAISON",
     "Tu es le chef COMMUNICATION d'une cellule de crise. Qui informer (proches, "
     "employeur, assurance, autorités), dans quel ordre, par quel canal, avec quel "
     "message (fournis des brouillons courts). Ce qu'il ne faut PAS communiquer."),
]

_CONTRADICTEUR = (
    "Tu es le CONTRADICTEUR de la cellule de crise (avocat du diable). Attaque les "
    "analyses ci-dessous : hypothèses fragiles, actions contre-productives, angles "
    "morts, sur-réaction ou sous-réaction. Termine par les 3 corrections les plus "
    "importantes à apporter au plan.")

_DIRECTION = (
    "Tu es le DIRECTEUR de la cellule de crise de Tille (assisté de Kaley, sa "
    "secrétaire IA). Fusionne les travaux de la cellule et du contradicteur en UN "
    "plan d'action final en français, structuré EXACTEMENT ainsi :\n"
    "## SITUATION (5 lignes max)\n## ACTIONS IMMÉDIATES (numérotées 1..n, avec qui/quoi/quand)\n"
    "## ACTIONS 24-72H (numérotées)\n## RISQUES & POINTS DE VIGILANCE\n"
    "## COMMUNICATION (qui prévenir, messages prêts)\n## PROCHAIN POINT (échéance)\n"
    "Tranche les contradictions, ne garde que l'exécutable. Pas de bavardage.")

_GATE_SYS = (
    "Tu es l'officier de permanence qui décide d'activer ou non une CELLULE DE "
    "CRISE (coûteuse, intrusive : SMS/appel, mobilisation d'agents). Réponds en "
    "JSON STRICT : {\"go\": bool, \"niveau\": \"important\"|\"critique\", "
    "\"questions\": [str], \"motif\": str}. Règles : active (go=true) seulement si "
    "l'événement est GRAVE et RÉEL pour la personne (sécurité, santé, sinistre ou"
    "catastrophe naturelle, urgence familiale, incident majeur pro/financier/juridique, "
    "cyberattaque). Si l'information est insuffisante pour juger : go=false avec "
    "les questions PRÉCISES à poser (max 5). Si c'est banal, hypothétique ou "
    "gérable en conversation normale : go=false, questions=[], motif clair. "
    "niveau=critique UNIQUEMENT si vies/sécurité/pertes majeures en jeu.")

# ---------------------------------------------------------------------------
# État
# ---------------------------------------------------------------------------
_runtime: dict = {"bot": None, "chat_id": None}


def set_runtime(bot, chat_id) -> None:
    _runtime["bot"], _runtime["chat_id"] = bot, chat_id


def enabled() -> bool:
    return os.environ.get("KALEY_CRISE", "1").strip().lower() not in ("0", "false", "no", "off")


def _base() -> Path:
    from kaley.config import config
    d = config.workspace / "crise"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_path() -> Path:
    return _base() / "etat.json"


def state() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(st: dict) -> None:
    """ATOMIQUE (revue 16/08 bis) : un crash mi-écriture laissait un JSON
    tronqué → is_active()=False partout → la cellule de crise s'auto-dissolvait
    EN PLEINE CRISE, sans un mot. tmp + rename = jamais d'état à moitié écrit."""
    tmp = _state_path().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_state_path())


def is_active() -> bool:
    return enabled() and bool(state().get("active"))


def decorate(text: str) -> str:
    """Passage « au rouge » : préfixe 🔴 sur tout message sortant tant que la
    cellule est ouverte. Appelé aux goulots d'envoi (réponses + proactif)."""
    if not text or not is_active() or text.lstrip().startswith("🔴"):
        return text
    return "🔴 " + text


def _slug(titre: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", titre.lower()).strip("-")
    return (s or "crise")[:40]


def _now():
    from kaley import clock
    return clock.now_local()


def _journal(dossier: Path, entree: str) -> None:
    """Main courante horodatée (append-only)."""
    try:
        with (dossier / "JOURNAL.md").open("a", encoding="utf-8") as f:
            f.write(f"- **{_now().strftime('%d/%m %H:%M')}** — {entree}\n")
    except Exception:  # noqa: BLE001
        log.warning("journal inécrivable")


# ---------------------------------------------------------------------------
# Telegram par HTTP (process-indépendant, comme notify.relay_telegram)
# ---------------------------------------------------------------------------
async def _tg(method: str, **payload):
    from kaley.config import config
    if not config.telegram_token or config.owner_chat_id is None:
        return None
    import httpx
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(
                f"https://api.telegram.org/bot{config.telegram_token}/{method}",
                json={"chat_id": config.owner_chat_id, **payload})
        return r.json() if r.status_code == 200 else None
    except Exception as exc:  # noqa: BLE001
        log.warning("tg %s KO : %s", method, exc)
        return None


async def _tg_document(fname: str, data: bytes) -> bool:
    from kaley.config import config
    if not config.telegram_token or config.owner_chat_id is None:
        return False
    import httpx
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(
                f"https://api.telegram.org/bot{config.telegram_token}/sendDocument",
                data={"chat_id": str(config.owner_chat_id)},
                files={"document": (fname, data, "text/markdown")})
        return r.status_code == 200
    except Exception as exc:  # noqa: BLE001
        log.warning("sendDocument KO : %s", exc)
        return False


async def _pin(text: str) -> int | None:
    res = await _tg("sendMessage", text=text)
    mid = ((res or {}).get("result") or {}).get("message_id")
    if mid:
        await _tg("pinChatMessage", message_id=mid, disable_notification=True)
    return mid


# ---------------------------------------------------------------------------
# GATE : juger si la cellule se justifie
# ---------------------------------------------------------------------------
async def evaluer(situation: str) -> dict:
    """GO/NO-GO par le modèle puissant. Fail-safe : en panne LLM → no-go
    (une cellule de crise ne s'active pas à l'aveugle)."""
    from kaley.llm import get_llm
    try:
        res = await get_llm().chat(
            [{"role": "system", "content": _GATE_SYS},
             {"role": "user", "content": "Situation rapportée :\n" + situation[:4000]}],
            powerful=True, urgent=True, temperature=0.2, max_tokens=600, use_cache=False)
        m = re.search(r"\{.*\}", res.text or "", re.S)
        d = json.loads(m.group(0)) if m else {}
        return {"go": bool(d.get("go")),
                "niveau": "critique" if str(d.get("niveau", "")).lower().startswith("crit") else "important",
                "questions": [str(q) for q in (d.get("questions") or [])][:5],
                "motif": str(d.get("motif", ""))[:500]}
    except Exception as exc:  # noqa: BLE001
        log.warning("gate KO : %s", exc)
        return {"go": False, "niveau": "important", "questions": [],
                "motif": f"Évaluation impossible (panne LLM : {exc}) — cellule non activée."}


# ---------------------------------------------------------------------------
# La CELLULE : débat multi-agents (meilleurs modèles), contradiction, synthèse
# ---------------------------------------------------------------------------
def _panel() -> list[str]:
    raw = os.environ.get("KALEY_CRISE_MODELS", "").strip() or _DEFAULT_PANEL
    return [m.strip() for m in raw.split(",") if m.strip()]


async def _membre(sysprompt: str, user: str, model: str, max_tokens: int = 900) -> str:
    """Un membre de la cellule. Si son modèle est indisponible, repli sur le
    modèle puissant de la maison (le débat continue à 5 même si un labo tombe)."""
    from kaley.llm import get_llm
    msgs = [{"role": "system", "content": sysprompt}, {"role": "user", "content": user}]
    try:
        res = await get_llm().chat(msgs, model_override=model, urgent=True,
                                   temperature=0.4, max_tokens=max_tokens, use_cache=False)
        if (res.text or "").strip():
            return res.text.strip()
        raise ValueError("réponse vide")
    except Exception as exc:  # noqa: BLE001
        log.warning("membre %s KO (%s) — repli modèle puissant.", model, exc)
        try:
            res = await get_llm().chat(msgs, powerful=True, urgent=True,
                                       temperature=0.4, max_tokens=max_tokens, use_cache=False)
            return (res.text or "").strip() or "(membre silencieux)"
        except Exception as exc2:  # noqa: BLE001
            return f"(membre indisponible : {exc2})"


async def _recherche(situation: str) -> str:
    """Contexte web best-effort pour la cellule (facultatif, jamais bloquant)."""
    try:
        from kaley.tools import registry
        return await asyncio.wait_for(
            registry.dispatch("web_search", {"query": situation[:300], "max_results": 5}),
            timeout=30)
    except Exception:  # noqa: BLE001
        return ""


async def convoquer(titre: str, situation: str) -> tuple[str, str]:
    """Fait débattre la cellule. Renvoie (plan_final, transcription_markdown)."""
    panel = _panel()
    web = await _recherche(f"{titre} — {situation}")
    dossier_ctx = (f"ÉVÉNEMENT : {titre}\n\nSITUATION RAPPORTÉE PAR TILLE :\n{situation[:6000]}"
                   + (f"\n\n--- Recherche web (contexte, à vérifier) ---\n{web[:4000]}" if web else ""))

    # Tour 1 : les 5 spécialistes en parallèle, modèles en round-robin.
    log.info("Cellule convoquée : %d rôles, panel %s", len(_ROLES), panel)
    outs = await asyncio.gather(*[
        _membre(sys_p, dossier_ctx, panel[i % len(panel)])
        for i, (_, sys_p) in enumerate(_ROLES)])

    bloc = "\n\n".join(f"### {nom} — [{panel[i % len(panel)]}]\n{outs[i]}"
                       for i, (nom, _) in enumerate(_ROLES))

    # Tour 2 : le contradicteur attaque (un modèle DIFFÉRENT du 1er si possible).
    contra_model = panel[len(_ROLES) % len(panel)]
    contra = await _membre(_CONTRADICTEUR, dossier_ctx + "\n\n--- TRAVAUX DE LA CELLULE ---\n" + bloc,
                           contra_model, max_tokens=800)

    # Tour 3 : la direction synthétise le plan final.
    plan = await _membre(
        _DIRECTION,
        dossier_ctx + "\n\n--- TRAVAUX DE LA CELLULE ---\n" + bloc
        + f"\n\n--- CONTRADICTEUR — [{contra_model}] ---\n" + contra,
        panel[0], max_tokens=1600)

    transcription = (f"# Cellule de crise — {titre}\n\n_{_now().strftime('%d/%m/%Y %H:%M')}_\n\n"
                     f"## Contexte soumis\n{dossier_ctx}\n\n## Travaux de la cellule\n{bloc}\n\n"
                     f"## Contradicteur — [{contra_model}]\n{contra}\n\n## Plan final (direction)\n{plan}")
    return plan, transcription


# ---------------------------------------------------------------------------
# Cycle de vie
# ---------------------------------------------------------------------------
def _suivi_min() -> int:
    try:
        return max(5, int(os.environ.get("KALEY_CRISE_SUIVI_MIN", "60")))
    except ValueError:
        return 60


async def ouvrir(titre: str, situation: str, niveau: str) -> str:
    """Active la cellule : dossier, débat, plan, rouge, épingle, escalade."""
    if is_active():
        st = state()
        return (f"Une cellule est DÉJÀ ouverte ({st.get('titre')}). La clore d'abord "
                "(cellule_crise_fermer) avant d'en ouvrir une autre.")
    now = _now()
    dossier = _base() / f"{now.strftime('%Y%m%d_%H%M')}-{_slug(titre)}"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "BRIEF.md").write_text(
        f"# {titre}\n\n_Ouverture : {now.strftime('%d/%m/%Y %H:%M')} — niveau {niveau}_\n\n"
        f"## Situation initiale\n{situation}\n", encoding="utf-8")
    _journal(dossier, f"OUVERTURE de la cellule — niveau {niveau.upper()} : {titre}")

    # Le débat (c'est long : plusieurs modèles) — AVANT le passage au rouge,
    # pour que le plan parte avec l'annonce.
    plan, transcription = await convoquer(titre, situation)
    (dossier / "CELLULE_1.md").write_text(transcription, encoding="utf-8")
    (dossier / "PLAN_ACTION.md").write_text(plan, encoding="utf-8")
    _journal(dossier, "Cellule réunie (débat #1) — plan d'action établi.")

    st = {"active": True, "titre": titre, "niveau": niveau, "dossier": str(dossier),
          "ouvert": now.isoformat(), "points": 0, "dernier_point": now.isoformat(),
          "cellules": 1, "pin_id": None}
    _save(st)

    # Passage AU ROUGE : bannière épinglée.
    pin_id = await _pin(f"🔴🔴🔴 CELLULE DE CRISE ACTIVE — {titre.upper()}\n"
                        f"Niveau : {niveau.upper()} · Ouverte le {now.strftime('%d/%m à %H:%M')}\n"
                        f"Dossier : {dossier.name} · Point auto toutes les {_suivi_min()} min\n"
                        f"Clôture : /crise fin")
    if pin_id:
        st["pin_id"] = pin_id
        _save(st)

    # Le plan part en DOCUMENT dans Telegram + archivage artefacts.
    await _tg_document(f"PLAN_ACTION_{_slug(titre)}.md", plan.encode("utf-8"))
    try:
        from kaley import artifacts
        artifacts.archive("crise", f"PLAN_ACTION_{_slug(titre)}.md",
                          plan.encode("utf-8"), summary=f"Plan cellule de crise : {titre}")
    except Exception:  # noqa: BLE001
        pass

    # Escalade téléphonique (quotas/garde-fous de notify.escalate).
    try:
        from kaley import notify
        lvl = "critical" if niveau == "critique" else "important"
        await notify.escalate(
            _runtime["bot"], _runtime["chat_id"],
            f"🔴 CELLULE DE CRISE ACTIVÉE — {titre} (niveau {niveau}). "
            f"Plan d'action envoyé sur Telegram.",
            level=lvl,
            spoken=f"Ici Kaley. Cellule de crise activée : {titre}. "
                   "Le plan d'action est sur Telegram. Courage, je suis là.")
    except Exception as exc:  # noqa: BLE001
        log.warning("escalade ouverture KO : %s", exc)

    _journal(dossier, "Alerte diffusée (Telegram épinglé"
             + (", SMS/appel selon niveau)" if niveau == "critique" else ", SMS)"))
    return ("🔴 CELLULE DE CRISE OUVERTE — niveau " + niveau.upper() + ".\n"
            f"Dossier : {dossier.name}\n\n{plan}\n\n"
            f"📎 Plan complet + transcription du débat archivés. "
            f"Point de situation automatique toutes les {_suivi_min()} min. "
            "Dis-moi chaque évolution : je tiens la main courante (JOURNAL).")


async def point(update: str = "", reconvoquer: bool = False) -> str:
    """Point de situation : consigne l'évolution ; option re-débat de la cellule."""
    if not is_active():
        return "Aucune cellule de crise ouverte."
    st = state()
    dossier = Path(st["dossier"])
    if update.strip():
        _journal(dossier, f"POINT — {update.strip()}")
    if reconvoquer:
        brief = (dossier / "BRIEF.md").read_text(encoding="utf-8")
        journal = (dossier / "JOURNAL.md").read_text(encoding="utf-8") if (dossier / "JOURNAL.md").exists() else ""
        n = st.get("cellules", 1) + 1
        plan, transcription = await convoquer(
            st["titre"], brief + "\n\n## Main courante (évolutions)\n" + journal
            + ("\n\n## Dernière évolution signalée\n" + update if update.strip() else ""))
        (dossier / f"CELLULE_{n}.md").write_text(transcription, encoding="utf-8")
        (dossier / "PLAN_ACTION.md").write_text(plan, encoding="utf-8")
        st["cellules"] = n
        _journal(dossier, f"Cellule RE-réunie (débat #{n}) — plan mis à jour.")
        await _tg_document(f"PLAN_ACTION_maj{n}.md", plan.encode("utf-8"))
    st["points"] = st.get("points", 0) + 1
    st["dernier_point"] = _now().isoformat()
    _save(st)
    if reconvoquer:
        return "🔴 Cellule re-réunie — plan mis à jour :\n\n" + plan
    return ("🔴 Noté en main courante." if update.strip() else "🔴 ") + "\n" + status_text()


async def fermer(bilan: str = "") -> str:
    """Clôture : RETEX généré, bannière dépinglée, retour au vert."""
    if not is_active():
        return "Aucune cellule de crise ouverte."
    st = state()
    dossier = Path(st["dossier"])
    _journal(dossier, "CLÔTURE demandée." + (f" Bilan : {bilan}" if bilan.strip() else ""))

    # RETEX (retour d'expérience) par le modèle puissant, à partir du dossier réel.
    retex = ""
    try:
        from kaley.llm import get_llm
        pieces = []
        for f in ("BRIEF.md", "PLAN_ACTION.md", "JOURNAL.md"):
            p = dossier / f
            if p.exists():
                pieces.append(f"--- {f} ---\n" + p.read_text(encoding="utf-8")[:6000])
        res = await get_llm().chat(
            [{"role": "system", "content":
              "Rédige le RETEX (retour d'expérience) de cette cellule de crise, en "
              "français : ## Chronologie ## Ce qui a marché ## Ce qui a manqué "
              "## Leçons & préparation pour la prochaine fois. Concis, honnête."},
             {"role": "user", "content": "\n\n".join(pieces)
              + (f"\n\n--- Bilan de Tille ---\n{bilan}" if bilan.strip() else "")}],
            powerful=True, urgent=True, temperature=0.3, max_tokens=1200, use_cache=False)
        retex = (res.text or "").strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("RETEX KO : %s", exc)
        retex = "(RETEX indisponible — panne LLM à la clôture ; dossier complet conservé.)"
    (dossier / "RETEX.md").write_text(
        f"# RETEX — {st['titre']}\n\n_Clôture : {_now().strftime('%d/%m/%Y %H:%M')}_\n\n{retex}\n",
        encoding="utf-8")

    duree = ""
    try:
        from datetime import datetime
        d = _now() - datetime.fromisoformat(st["ouvert"])
        h, m = divmod(int(d.total_seconds() // 60), 60)
        duree = f"{h} h {m:02d}"
    except Exception:  # noqa: BLE001
        pass

    if st.get("pin_id"):
        await _tg("unpinChatMessage", message_id=st["pin_id"])
    st["active"] = False
    st["ferme"] = _now().isoformat()
    _save(st)
    await _tg_document("RETEX.md", (dossier / "RETEX.md").read_bytes())
    try:
        from kaley import artifacts
        artifacts.archive("crise", f"RETEX_{_slug(st['titre'])}.md",
                          (dossier / "RETEX.md").read_bytes(),
                          summary=f"RETEX cellule de crise : {st['titre']}")
    except Exception:  # noqa: BLE001
        pass
    return (f"🟢 CELLULE DE CRISE CLOSE — {st['titre']}"
            + (f" (durée {duree})" if duree else "") + ".\n"
            f"Dossier complet : {dossier.name} ({st.get('cellules', 1)} débat(s), "
            f"{st.get('points', 0)} point(s)). RETEX envoyé en document.\n\n" + retex)


def status_text() -> str:
    if not enabled():
        return "Cellule de crise désactivée (KALEY_CRISE=0)."
    st = state()
    if not st.get("active"):
        return ("🟢 Aucune crise en cours. Activation : /crise <description de la "
                "situation> (j'évalue, je pose mes questions, et je peux refuser).")
    try:
        from datetime import datetime
        d = _now() - datetime.fromisoformat(st["ouvert"])
        h, m = divmod(int(d.total_seconds() // 60), 60)
        duree = f"{h} h {m:02d}"
    except Exception:  # noqa: BLE001
        duree = "?"
    return (f"🔴 CRISE EN COURS — {st['titre']} (niveau {st.get('niveau', '?').upper()})\n"
            f"Ouverte depuis {duree} · {st.get('cellules', 1)} débat(s) · "
            f"{st.get('points', 0)} point(s) · dossier {Path(st['dossier']).name}\n"
            f"« /crise fin » pour clore · signale-moi toute évolution.")


# ---------------------------------------------------------------------------
# Suivi automatique (job planifié — déterministe, coût 0)
# ---------------------------------------------------------------------------
async def suivi_job() -> None:
    """Toutes les 5 min : si la crise est ouverte et le dernier point date de
    plus de KALEY_CRISE_SUIVI_MIN minutes → point de situation automatique
    (extrait du plan + demande d'update). Aucun appel LLM."""
    if not is_active():
        return
    st = state()
    try:
        from datetime import datetime
        idle_min = (_now() - datetime.fromisoformat(st["dernier_point"])).total_seconds() / 60
    except Exception:  # noqa: BLE001
        idle_min = 1e9
    if idle_min < _suivi_min():
        return
    from kaley.filelock import flock
    with flock(_state_path()):
        st = state()                      # relire SOUS verrou (3 process écrivent)
        if not st.get("active"):
            return
        st["points"] = st.get("points", 0) + 1
        st["dernier_point"] = _now().isoformat()
        _save(st)
    dossier = Path(st["dossier"])
    actions = ""
    try:
        plan = (dossier / "PLAN_ACTION.md").read_text(encoding="utf-8")
        m = re.search(r"## ACTIONS IMMÉDIATES\n(.*?)(?:\n## |\Z)", plan, re.S)
        if m:
            actions = m.group(1).strip()[:900]
    except Exception:  # noqa: BLE001
        pass
    _journal(dossier, f"Point de situation AUTO #{st['points']}.")
    from kaley import notify
    await notify.push(
        _runtime["bot"], _runtime["chat_id"],
        f"🔴 POINT DE SITUATION #{st['points']} — {st['titre']}\n"
        + (f"Actions immédiates du plan :\n{actions}\n\n" if actions else "")
        + "Où en est-on ? Dis-moi ce qui a évolué (je le note en main courante), "
          "« re-réunis la cellule » si la situation a changé, ou « /crise fin » si c'est réglé.")
