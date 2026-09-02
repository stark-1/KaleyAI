# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Téléphonie vers un TIERS — SMS/appel à quelqu'un d'AUTRE que Tille.

Capacité SENSIBLE, verrouillée par DEUX clés :
  1. OPT-IN : n'est chargée que si `KALEY_TELEPHONY_TIERS=1` (sinon ces outils
     n'existent pas — une IA ne texte pas des inconnus par défaut) ;
  2. DÉROGATION : chaque envoi exige un OUI explicite de Tille (bouton Telegram,
     `confirm.ask`) montrant le destinataire, le numéro RÉSOLU et le message.
     Refus / timeout / bot absent → rien ne part (fail-closed).

L'annonce « IA » légale (AI Act art. 50) est déjà ajoutée en tête d'appel par
`telephony.client.call_and_say`. Journal d'audit : `workspace/telephony_tiers.log`.
"""
from __future__ import annotations

import asyncio
import logging
import os

from kaley.tools import tool

log = logging.getLogger("kaley.tools_telephony_tiers")


def _enabled() -> bool:
    return os.environ.get("KALEY_TELEPHONY_TIERS", "0").strip().lower() in ("1", "true", "yes", "on")


def _ready() -> tuple[bool, str]:
    if not _enabled():
        return False, "Téléphonie vers un tiers désactivée (KALEY_TELEPHONY_TIERS=0)."
    from kaley.telephony import settings
    if not settings.configured():
        return False, "Téléphonie non configurée (secrets Twilio absents)."
    return True, ""


def _audit(kind: str, nom: str, numero: str, message: str) -> None:
    """Trace best-effort de tout envoi vers un tiers — cœur dans contacts.audit_tiers."""
    from kaley.contacts import audit_tiers
    audit_tiers(kind, nom, numero, message)


async def _resolve_or_msg(destinataire: str) -> tuple[str | None, str | None, str]:
    """Résout un destinataire : carnet LOCAL d'abord (rapide), puis repli
    GOOGLE CONTACTS (« Marc » retrouvé sans avoir dicté son numéro). Le numéro
    résolu est ensuite soumis au double contrôle."""
    from kaley import contacts
    nom, numero = contacts.resolve(destinataire)
    if not numero and not contacts._looks_like_number(destinataire):
        # Pas dans le carnet local et ce n'est pas un numéro brut → Google Contacts.
        nom, numero = await asyncio.to_thread(contacts.resolve_google, destinataire)
    if not numero:
        return None, None, (
            f"Destinataire « {destinataire} » introuvable (ni carnet, ni contacts "
            "Google). Donne-moi un numéro au format international (ex. +33XXXXXXXXX) "
            "ou enregistre-le avec contact_ajouter.")
    return nom, numero, ""


def _note_indicatif(saisie: str, numero: str) -> str:
    """Alerte si le numéro a été donné au format NATIONAL (0X…) et donc converti
    avec l'indicatif PAR DÉFAUT — piège classique pour un numéro ÉTRANGER
    (« 0157… » allemand deviendrait +33157…). Vide si contact nommé ou +… ."""
    import re
    s = (saisie or "").strip()
    d = re.sub(r"\D", "", s)
    if s.startswith("+") or not d or not d.startswith("0") or d.startswith("00"):
        return ""
    cc = os.environ.get("TELEPHONY_COUNTRY_CODE", "33").strip().lstrip("+")
    return (f"\n\n⚠️ Donné au format national → indicatif PAR DÉFAUT appliqué (+{cc}). "
            "Si c'est un numéro ÉTRANGER, refuse et redonne-le en +indicatif complet.")


async def _double_controle(intro: str, nom: str, numero: str, message: str,
                           quand: str | None = None, note: str = "") -> bool:
    """DOUBLE CONTRÔLE — deux validations Telegram distinctes. La 1re autorise
    l'intention ; la 2de force la relecture du NUMÉRO (l'élément le plus faillible).
    Il faut OUI aux DEUX. Un seul NON (ou timeout, ou bot absent) → False."""
    from kaley import confirm
    etape1 = await confirm.ask(
        f"🔐 CONTRÔLE 1/2 — {intro}\n\nÀ : {nom} ({numero})"
        + (f"\nQuand : {quand}" if quand else "")
        + f"\nMessage :\n« {message} »")
    if not etape1:
        return False
    etape2 = await confirm.ask(
        f"⚠️ CONTRÔLE 2/2 — vérifie bien le NUMÉRO avant l'envoi définitif :\n\n"
        f"➡️  {numero}\n     ({nom})" + (f" · {quand}" if quand else "")
        + note
        + "\n\nNuméro correct ? Confirme l'envoi.")
    return bool(etape2)


@tool(
    name="envoyer_sms_tiers",
    description="Envoie un SMS à un TIERS (quelqu'un d'AUTRE que Tille) — pour joindre "
                "Tille lui-même, utilise `envoyer_sms`. Le destinataire peut être un "
                "contact enregistré (par son nom) ou un numéro au format international. "
                "⚠️ Tille doit DONNER SA DÉROGATION (bouton Oui/Non) avant l'envoi : "
                "annonce-lui clairement à qui et quoi tu veux envoyer.",
    parameters={"type": "object", "properties": {
        "destinataire": {"type": "string", "description": "Nom d'un contact enregistré, ou numéro « +… »."},
        "message": {"type": "string", "description": "Le texte du SMS (clair, signé si besoin — l'interlocuteur ne sait pas qui écrit)."}},
        "required": ["destinataire", "message"]})
async def envoyer_sms_tiers(destinataire: str, message: str) -> str:
    ok, err = _ready()
    if not ok:
        return err
    if not (message or "").strip():
        return "Message vide — rien à envoyer."
    nom, numero, msg = await _resolve_or_msg(destinataire)
    if not numero:
        return msg
    autorise = await _double_controle("envoyer un SMS à un TIERS ?", nom, numero, message,
                                      note=_note_indicatif(destinataire, numero))
    if not autorise:
        return (f"Pas de validation reçue : SMS à {nom} NON envoyé. Si tu valides les "
                "boutons sur Telegram après coup, redemande-moi et je re-poserai la question.")
    from kaley.telephony import client
    try:
        await asyncio.to_thread(client.send_sms, numero, message)
    except Exception as exc:  # noqa: BLE001
        log.warning("envoyer_sms_tiers KO : %s", exc)
        return f"Échec de l'envoi du SMS à {nom} : {exc}"
    _audit("sms", nom, numero, message)
    log.info("SMS TIERS envoyé (dérogation OK) → %s", numero)
    return f"📲 SMS envoyé à {nom} ({numero}) — avec ta dérogation."


@tool(
    name="appeler_tiers",
    description="Appelle un TIERS (quelqu'un d'AUTRE que Tille) et lui dit un message "
                "vocal — pour appeler Tille lui-même, utilise `appeler`. L'appel commence "
                "par l'annonce légale « assistant IA ». Destinataire = contact enregistré "
                "(par nom) ou numéro international. ⚠️ Tille doit DONNER SA DÉROGATION "
                "(bouton Oui/Non) avant l'appel : dis-lui qui tu appelles et pour dire quoi.",
    parameters={"type": "object", "properties": {
        "destinataire": {"type": "string", "description": "Nom d'un contact enregistré, ou numéro « +… »."},
        "message": {"type": "string", "description": "Le message vocal à dire (court, clair, en français)."}},
        "required": ["destinataire", "message"]})
async def appeler_tiers(destinataire: str, message: str) -> str:
    ok, err = _ready()
    if not ok:
        return err
    if not (message or "").strip():
        return "Message vide — rien à dire."
    nom, numero, msg = await _resolve_or_msg(destinataire)
    if not numero:
        return msg
    autorise = await _double_controle("APPELER un TIERS ? (ça va faire sonner son téléphone)",
                                      nom, numero, message,
                                      note=_note_indicatif(destinataire, numero))
    if not autorise:
        return (f"Pas de validation reçue : {nom} NON appelé. Si tu valides les boutons "
                "sur Telegram après coup, redemande-moi et je re-poserai la question.")
    from kaley.telephony import client
    try:
        await asyncio.to_thread(client.call_and_say, numero, message)
    except Exception as exc:  # noqa: BLE001
        log.warning("appeler_tiers KO : %s", exc)
        return f"Échec de l'appel à {nom} : {exc}"
    _audit("appel", nom, numero, message)
    log.info("APPEL TIERS lancé (dérogation OK) → %s", numero)
    return f"📞 Appel lancé vers {nom} ({numero}) — avec ta dérogation."


@tool(
    name="contact_ajouter",
    description="Enregistre un contact (nom + numéro) dans le carnet, pour pouvoir "
                "ensuite l'appeler/le texter par son nom (toujours avec dérogation de "
                "Tille). N'envoie rien. Le numéro peut être international (+…) ou national.",
    parameters={"type": "object", "properties": {
        "nom": {"type": "string", "description": "Nom du contact (ex. « Marc », « Dr Léa »)."},
        "numero": {"type": "string", "description": "Son numéro de téléphone."}},
        "required": ["nom", "numero"]})
async def contact_ajouter(nom: str, numero: str) -> str:
    if not _enabled():
        return "Carnet de contacts désactivé (KALEY_TELEPHONY_TIERS=0)."
    from kaley import contacts
    ok, detail = contacts.add(nom, numero)
    return f"✅ Contact enregistré : {detail}" if ok else f"❌ {detail}"


@tool(
    name="contact_lister",
    description="Liste les contacts enregistrés dans le carnet (nom + numéro).",
    parameters={"type": "object", "properties": {}, "required": []})
async def contact_lister() -> str:
    if not _enabled():
        return "Carnet de contacts désactivé (KALEY_TELEPHONY_TIERS=0)."
    from kaley import contacts
    rows = contacts.listing()
    if not rows:
        return "Carnet vide. Ajoute un contact avec contact_ajouter."
    return "📇 Contacts :\n" + "\n".join(f"• {e['nom']} — {e['numero']}" for e in rows)


def _est_owner(destinataire: str) -> bool:
    """« moi / Tille / mon numéro » → l'appel/SMS programmé vise le propriétaire."""
    d = (destinataire or "").strip().lower()
    if d in ("moi", "me", "tille", "propriétaire", "proprietaire", "mon numéro", "mon numero"):
        return True
    from kaley import contacts
    from kaley.telephony import settings
    num = contacts.to_e164(destinataire)
    return bool(num) and num == contacts.to_e164(settings.owner_number())


@tool(
    name="planifier_appel_sms",
    description="PROGRAMME un SMS ou un appel pour PLUS TARD (envoi déterministe à "
                "l'heure dite, même si Tille dort). Destinataire = « moi » (Tille), un "
                "contact du carnet, ou un numéro international. Pour un TIERS, un DOUBLE "
                "CONTRÔLE est demandé MAINTENANT (Tille pré-autorise le numéro exact + le "
                "message + l'horaire) ; à l'heure dite l'envoi part tout seul. spec = "
                "datetime ISO (ex '2026-08-09T09:00:00') si recurrent=false, ou expression "
                "cron (ex '0 9 * * 1') si recurrent=true. Pour un simple mémo à voir, "
                "utilise plutôt set_reminder.",
    parameters={"type": "object", "properties": {
        "destinataire": {"type": "string", "description": "« moi », un nom de contact, ou un numéro « +… »."},
        "canal": {"type": "string", "enum": ["sms", "appel"], "description": "Envoyer un SMS ou passer un appel vocal."},
        "message": {"type": "string", "description": "Le texte du SMS / le message vocal (français)."},
        "spec": {"type": "string", "description": "datetime ISO (ponctuel) ou expression cron (récurrent)."},
        "recurrent": {"type": "boolean", "description": "true = spec est une expression cron (répété) ; false = ponctuel."}},
        "required": ["destinataire", "canal", "message", "spec"]})
async def planifier_appel_sms(destinataire: str, canal: str, message: str,
                              spec: str, recurrent: bool = False) -> str:
    canal = "appel" if str(canal).lower().startswith("app") else "sms"
    if not (message or "").strip():
        return "Message vide — rien à programmer."
    from kaley import planning
    from kaley.telephony import settings
    if not settings.configured():
        return "Téléphonie non configurée (secrets Twilio absents)."

    owner = _est_owner(destinataire)
    if owner:
        cible, nom, numero = "owner", "Tille", settings.owner_number()
    else:
        if not _enabled():
            return ("Programmer vers un tiers est désactivé (KALEY_TELEPHONY_TIERS=0). "
                    "Je peux programmer un envoi vers toi (« moi »).")
        cible = "tiers"
        nom, numero, msg = await _resolve_or_msg(destinataire)
        if not numero:
            return msg

    kind = "cron" if recurrent else "date"
    # Valide l'horaire AVANT de demander quoi que ce soit.
    try:
        planning.build_trigger(kind, spec)
    except Exception as exc:  # noqa: BLE001
        return f"Horaire invalide ({exc}). Donne une date ISO, ou une expression cron si récurrent."

    # DOUBLE CONTRÔLE (tiers) — pré-autorisation. Pour soi-même : pas de friction.
    autorise = True
    if cible == "tiers":
        libelle = ("APPELER un TIERS" if canal == "appel" else "envoyer un SMS à un TIERS")
        recap = spec if kind == "cron" else "à l'heure indiquée"
        autorise = await _double_controle(
            f"PROGRAMMER : {libelle} ?", nom, numero, message, quand=recap,
            note=_note_indicatif(destinataire, numero))
        if not autorise:
            return f"Programmation annulée : double contrôle non validé ({nom})."

    try:
        sid, when = planning.create(canal, cible, nom, numero, message, kind, spec, autorise)
    except Exception as exc:  # noqa: BLE001
        return f"Impossible de programmer ({exc})."
    quoi = "Appel" if canal == "appel" else "SMS"
    rec = " (récurrent)" if recurrent else ""
    return (f"🗓️ {quoi} programmé #{sid} → {nom} ({numero}) · {when}{rec}.\n"
            "Je l'enverrai automatiquement. « planifier_lister » pour voir, "
            "« planifier_annuler » pour annuler.")


@tool(
    name="planifier_lister",
    description="Liste les SMS/appels PROGRAMMÉS (à venir), pour Tille ou pour des tiers.",
    parameters={"type": "object", "properties": {}, "required": []})
async def planifier_lister() -> str:
    from kaley import planning
    rows = planning.listing()
    from kaley.db import get_db
    rates = get_db().query("SELECT * FROM scheduled_sends WHERE status IN "
                           "('failed','missed') ORDER BY id DESC LIMIT 3")
    suffixe = ""
    if rates:
        lignes = [f"  #{r['id']} {r['dest_nom']} · {'échec' if r['status']=='failed' else 'manqué'}"
                  for r in rates]
        suffixe = "\n\n⚠️ Récemment non partis (à reprogrammer si besoin) :\n" + "\n".join(lignes)
    if not rows:
        return "Aucun envoi programmé." + suffixe
    out = []
    for r in rows:
        quoi = "📞" if r["canal"] == "appel" else "📲"
        quand = r["spec"] if r["kind"] == "cron" else r["spec"][:16].replace("T", " ")
        flag = "" if r["autorise"] else " ⚠️non autorisé"
        out.append(f"#{r['id']} {quoi} {r['dest_nom']} ({r['numero']}) · {quand}{flag}\n     « {r['message'][:80]} »")
    return "🗓️ Envois programmés :\n" + "\n".join(out) + suffixe


@tool(
    name="planifier_annuler",
    description="Annule un SMS/appel programmé par son numéro (#id de planifier_lister).",
    parameters={"type": "object", "properties": {
        "envoi_id": {"type": "integer", "description": "Le #id de l'envoi programmé à annuler."}},
        "required": ["envoi_id"]})
async def planifier_annuler(envoi_id: int) -> str:
    from kaley import planning
    return (f"🗑️ Envoi programmé #{envoi_id} annulé." if planning.cancel(envoi_id)
            else f"Envoi programmé #{envoi_id} introuvable ou déjà traité.")
