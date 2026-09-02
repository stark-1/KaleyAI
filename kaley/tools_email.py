# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outil email de Kaley — notifier Tille.

L'écosystème Zoho est désactivé : l'envoi/lecture de mail passe par le compte
Google de Kaley (`gmail_*`, compte configuré). Ce module ne garde que
`email_owner` (notifier Tille), qui envoie **via Google** (Gmail→Gmail = fiable,
plus de spam). Repli SMTP (Zoho) seulement si Google n'est pas configuré.

Pièces jointes : depuis les ARTEFACTS de Kaley (images générées, documents…).
Règle d'honnêteté : si la pièce demandée est introuvable, le mail part quand
même mais le résultat LE DIT — Kaley ne doit jamais affirmer avoir joint un
fichier qui ne l'est pas.
"""
from __future__ import annotations

import asyncio
import hashlib

from kaley import email_client as ec  # repli SMTP si Google absent
from kaley.config import config
from kaley.db import get_db
from kaley.tools import tool


def _dup_key(to: str, subject: str, body: str) -> str:
    h = hashlib.sha256(f"{to}|{subject}|{body}".encode("utf-8")).hexdigest()[:16]
    return f"sent:{h}"


async def _run(fn, *args):
    return await asyncio.to_thread(fn, *args)


def _send_via_gmail(to: str, subject: str, body: str,
                    attachments: list[tuple[str, bytes]] | None = None) -> None:
    import base64
    import logging
    import mimetypes
    from email.message import EmailMessage
    from kaley import google_auth
    m = EmailMessage()
    m["to"], m["subject"] = to, subject
    m.set_content(body)
    for fname, data in (attachments or []):
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    raw = base64.urlsafe_b64encode(m.as_bytes()).decode()
    svc = google_auth.service("gmail", "v1")
    sent = svc.users().messages().send(userId="me", body={"raw": raw}).execute()
    # ⚠️ AUTO-ENVOI (bug vécu 09/08) : quand le compte Google de Kaley EST la boîte
    # du destinataire, Gmail range le message dans « Envoyés » SANS livrer de copie
    # en réception (déduplication même-compte, labels=['SENT'] seulement) → mail
    # invisible pour Tille malgré le ✅. Correctif : on le rétiquette INBOX+UNREAD.
    try:
        me = svc.users().getProfile(userId="me").execute().get("emailAddress", "")
        if me and me.strip().lower() == (to or "").strip().lower():
            svc.users().messages().modify(
                userId="me", id=sent["id"],
                body={"addLabelIds": ["INBOX", "UNREAD"]}).execute()
    except Exception as exc:  # noqa: BLE001 — le mail est parti ; l'étiquetage est un plus
        logging.getLogger("kaley.tools_email").warning(
            "Auto-envoi : rétiquetage INBOX impossible (%s) — le mail est dans Envoyés.", exc)


def _resolve_attachment(ref: str) -> tuple[str, bytes] | None:
    """Résout une pièce jointe depuis les ARTEFACTS de Kaley (images générées,
    documents créés…). `ref` = id numérique, bout de nom/description, ou
    'dernier'/'dernière' = l'artefact le plus récent. None si introuvable."""
    from kaley import artifacts
    ref = (ref or "").strip()
    if not ref:
        return None
    if ref.isdigit():
        return artifacts.load_bytes(int(ref))
    q = "" if ref.lower() in ("dernier", "derniere", "dernière", "last") else ref
    rows = artifacts.listing(query=q, limit=1)
    return artifacts.load_bytes(rows[0]["id"]) if rows else None


@tool(
    name="email_owner",
    description="Envoie directement un email à Tille (sa boîte perso), depuis le "
                "compte Google de Kaley. À utiliser pour la notifier d'un résumé, "
                "d'une info, d'un récap. Pas de confirmation : message vers elle. "
                "PIÈCE JOINTE possible via `piece_jointe` : un artefact de Kaley "
                "(image générée, document créé) — donner 'dernier', un bout de nom, "
                "ou l'id. IMPORTANT : lire le résultat — s'il dit que la pièce est "
                "introuvable, NE PAS affirmer à Tille qu'elle est jointe.",
    parameters={
        "type": "object",
        "properties": {
            "subject": {"type": "string"},
            "body": {"type": "string"},
            "piece_jointe": {"type": "string",
                             "description": "Optionnel : artefact à joindre — 'dernier', "
                                            "un bout de son nom, ou son id numérique."},
        },
        "required": ["subject", "body"],
    },
)
async def email_owner(subject: str, body: str, piece_jointe: str = "") -> str:
    if not config.owner_email:
        return "Adresse de Tille inconnue (KALEY_OWNER_EMAIL absente du .env)."
    if not subject.strip() and not body.strip():
        return "Le mail est vide (ni objet ni corps) — rien à envoyer."
    if not subject.strip():
        # Jamais de mail sans objet (vécu 09/08 : « (aucun objet) » dans la boîte).
        subject = f"{config.assistant_name} — " + (body.strip().splitlines()[0][:60] or "message")

    # Résolution de la pièce jointe AVANT l'envoi : si introuvable, on envoie
    # quand même mais on le DIT (jamais de fausse pièce jointe annoncée).
    att, att_note = None, ""
    if (piece_jointe or "").strip():
        att = await _run(_resolve_attachment, piece_jointe)
        att_note = (f" + pièce jointe « {att[0]} »" if att
                    else f" — ⚠️ SANS la pièce jointe « {piece_jointe} » (artefact introuvable) : "
                         "le dire à Tille, ne pas affirmer qu'elle est jointe")

    db = get_db()
    key = _dup_key(config.owner_email, subject, body + (att[0] if att else ""))
    # Réservation ATOMIQUE (anti-course) : un seul envoi même si 50 appels simultanés.
    if not db.claim_alert(key, within_hours=1):
        return "Ce mail vient d'être envoyé à Tille, je ne le renvoie pas (doublon)."
    try:
        from kaley import google_auth
        if google_auth.is_configured():
            await _run(_send_via_gmail, config.owner_email, subject, body, [att] if att else None)
            voie = "via Google"
        else:
            if att:
                att_note = (" — ⚠️ SANS la pièce jointe (repli SMTP sans support de pièce) : "
                            "le dire à Tille")
            await _run(ec.send, config.owner_email, subject, body)
            voie = "via Zoho (repli)"
    except Exception as exc:  # noqa: BLE001
        db.release_alert(key)   # échec -> on libère pour permettre une vraie reprise
        return f"Envoi à Tille échoué : {exc}"
    return f"Email envoyé à Tille ({config.owner_email}) ✅ ({voie}){att_note}."
