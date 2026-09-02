# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils Google de Kaley (compte configuré) — Gmail, Agenda, Drive, Contacts, Tâches.

Elle agit dans SON compte « comme un humain ». Les actes **conséquents**
(envoi de mail, suppression) passent par le portail de confirmation Telegram ;
le reste (lire, lister, créer, brouillon) est libre.
"""
from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone

from kaley import confirm
from kaley import google_auth as G
from kaley.tools import tool


def _svc(api, ver):
    return G.service(api, ver)


def _main_folder_id():
    """Id du dossier principal de Kaley (def. « Secretariat », partagé avec Tille).
    Réglable via KALEY_DRIVE_FOLDER. None si introuvable."""
    import os
    name = os.environ.get("KALEY_DRIVE_FOLDER", "Secretariat").replace("\\", "\\\\").replace("'", "\\'")
    res = _svc("drive", "v3").files().list(
        q=f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false",
        fields="files(id)", pageSize=1).execute().get("files", [])
    return res[0]["id"] if res else None


def _err(exc: Exception) -> str:
    msg = str(exc)
    if "has not been used" in msg or "accessNotConfigured" in msg:
        return "API Google non activée dans le projet."
    if "invalid_grant" in msg or "RefreshError" in msg or "401" in msg:
        return "Jeton Google expiré — /google reauth (ou .venv/bin/python -m kaley.google_auth)"
    return f"{type(exc).__name__}: {msg[:140]}"


# ─────────────────────────── Gmail ───────────────────────────
def _gmail_body(payload) -> str:
    def walk(p, want):
        if p.get("mimeType") == want and p.get("body", {}).get("data"):
            return base64.urlsafe_b64decode(p["body"]["data"]).decode("utf-8", "replace")
        for sub in p.get("parts", []) or []:
            if (r := walk(sub, want)):
                return r
        return ""
    payload = payload or {}
    txt = walk(payload, "text/plain")
    if txt:
        return txt
    # Repli : mail HTML-seul -> on dé-balise grossièrement pour ne pas renvoyer vide.
    html = walk(payload, "text/html")
    if html:
        import re
        return re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html))
    return ""


def _gmail_attachments(payload) -> list[dict]:
    """Liste les pièces jointes d'un mail : [{filename, id, mime}]."""
    out = []

    def walk(p):
        fn = p.get("filename")
        body = p.get("body", {}) or {}
        if fn and body.get("attachmentId"):
            out.append({"filename": fn, "id": body["attachmentId"], "mime": p.get("mimeType", "")})
        for sub in p.get("parts", []) or []:
            walk(sub)
    walk(payload or {})
    return out


@tool(name="gmail_lister",
      description="Liste/recherche les mails du compte Google de Kaley. "
                  "query = recherche Gmail (ex. 'is:unread', 'from:paul', vide=récents).",
      parameters={"type": "object", "properties": {
          "query": {"type": "string", "default": ""}, "max": {"type": "integer", "default": 8}}})
async def gmail_lister(query: str = "", max: int = 8) -> str:
    def _do():
        s = _svc("gmail", "v1")
        ids = s.users().messages().list(userId="me", q=query, maxResults=max).execute().get("messages", [])
        out = []
        for m in ids:
            msg = s.users().messages().get(userId="me", id=m["id"], format="metadata",
                                           metadataHeaders=["From", "Subject", "Date"]).execute()
            h = {x["name"]: x["value"] for x in msg.get("payload", {}).get("headers", [])}
            out.append(f"#{m['id']} · {h.get('From','?')[:35]} — {h.get('Subject','(sans objet)')[:50]}"
                       f"\n   {msg.get('snippet','')[:80]}")
        return "\n".join(out) or "(aucun mail)"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_lire", description="Lit le contenu complet d'un mail (par son id).",
      parameters={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
async def gmail_lire(id: str) -> str:
    def _do():
        s = _svc("gmail", "v1")
        msg = s.users().messages().get(userId="me", id=id, format="full").execute()
        h = {x["name"]: x["value"] for x in msg.get("payload", {}).get("headers", [])}
        body = _gmail_body(msg.get("payload", {}))[:3000]
        atts = _gmail_attachments(msg.get("payload", {}))
        extra = ("\n\n📎 Pièces jointes : " + ", ".join(a["filename"] for a in atts)
                 + "\n(utilise gmail_piece_jointe pour en télécharger une)") if atts else ""
        return f"De : {h.get('From','?')}\nObjet : {h.get('Subject','')}\nDate : {h.get('Date','')}\n\n{body}{extra}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_piece_jointe",
      description="Télécharge une PIÈCE JOINTE d'un mail (par id du mail + nom de la pièce, "
                  "ou vide pour la première) et l'envoie à Tille. Vois d'abord gmail_lire "
                  "pour connaître les pièces jointes.",
      parameters={"type": "object", "properties": {
          "mail_id": {"type": "string", "description": "Id du mail."},
          "nom": {"type": "string", "description": "Nom (ou bout de nom) de la pièce ; vide = la première."}},
          "required": ["mail_id"]})
async def gmail_piece_jointe(mail_id: str, nom: str = "") -> str:
    def _do():
        s = _svc("gmail", "v1")
        m = s.users().messages().get(userId="me", id=mail_id, format="full").execute()
        atts = _gmail_attachments(m.get("payload", {}))
        if not atts:
            return None
        chosen = None
        if nom.strip():
            chosen = next((a for a in atts if nom.strip().lower() in a["filename"].lower()), None)
        chosen = chosen or atts[0]
        data = s.users().messages().attachments().get(
            userId="me", messageId=mail_id, id=chosen["id"]).execute()
        return chosen["filename"], base64.urlsafe_b64decode(data["data"])
    try:
        res = await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    if not res:
        return "Aucune pièce jointe dans ce mail."
    fn, raw = res
    from kaley import media
    media.add_document(fn, raw)
    return f"📎 « {fn} » téléchargée et envoyée à Tille ({len(raw) // 1024} Ko)."


def _label_id(s, name: str) -> str:
    """Id d'un label Gmail par son nom (hiérarchie « Kaley/X » possible), créé au besoin."""
    name = name.strip()
    for l in s.users().labels().list(userId="me").execute().get("labels", []):
        if l.get("name", "").lower() == name.lower():
            return l["id"]
    created = s.users().labels().create(userId="me", body={
        "name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show",
    }).execute()
    return created["id"]


@tool(name="gmail_etiqueter",
      description="Applique une étiquette (label, créée si besoin) à un mail de Kaley, "
                  "pour le classer. Par id de mail.",
      parameters={"type": "object", "properties": {
          "id": {"type": "string"}, "etiquette": {"type": "string", "description": "Nom du label."}},
          "required": ["id", "etiquette"]})
async def gmail_etiqueter(id: str, etiquette: str) -> str:
    def _do():
        s = _svc("gmail", "v1")
        lid = _label_id(s, etiquette)
        s.users().messages().modify(userId="me", id=id, body={"addLabelIds": [lid]}).execute()
        return f"🏷 Mail étiqueté « {etiquette} »."
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_archiver",
      description="Archive un mail de Kaley : le retire de la boîte de réception SANS le "
                  "supprimer (réversible, reste dans « Tous les messages »). Par id.",
      parameters={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
async def gmail_archiver(id: str) -> str:
    def _do():
        _svc("gmail", "v1").users().messages().modify(
            userId="me", id=id, body={"removeLabelIds": ["INBOX"]}).execute()
        return "📥 Mail archivé (réversible)."
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_marquer_lu",
      description="Marque un mail de Kaley comme lu. Par id.",
      parameters={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
async def gmail_marquer_lu(id: str) -> str:
    def _do():
        _svc("gmail", "v1").users().messages().modify(
            userId="me", id=id, body={"removeLabelIds": ["UNREAD"]}).execute()
        return "✓ Marqué comme lu."
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


async def draft_reply(id: str, consigne: str = "") -> str:
    """Prépare un BROUILLON de réponse threadé à un mail (ne l'envoie pas). Réutilisé
    par l'outil gmail_repondre et par le tri proactif."""
    def _fetch():
        s = _svc("gmail", "v1")
        m = s.users().messages().get(userId="me", id=id, format="full").execute()
        h = {x["name"]: x["value"] for x in m.get("payload", {}).get("headers", [])}
        return m, h
    try:
        m, h = await asyncio.to_thread(_fetch)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    frm, subj = h.get("From", ""), h.get("Subject", "")
    body = _gmail_body(m.get("payload", {}))[:4000]
    from kaley.llm import get_llm, LLMError
    sysmsg = ("Tu es Kaley, l'assistante de Tille. Rédige une RÉPONSE à ce mail, en "
              "français, courtoise, claire et concise (assistante pro). Pas de blabla ni "
              "de placeholders. Termine par « Kaley »."
              + (f" Consigne : {consigne}." if consigne.strip() else ""))
    try:
        res = await get_llm().chat(
            [{"role": "system", "content": sysmsg},
             {"role": "user", "content": f"Mail de {frm}\nObjet : {subj}\n\n{body}"}],
            max_tokens=900, use_cache=False)
        reply = (res.text or "").strip()
    except LLMError as exc:
        return f"Brouillon impossible : {exc}"
    if not reply:
        return "Le modèle n'a pas rédigé de réponse."

    def _create():
        from email.mime.text import MIMEText
        s2 = _svc("gmail", "v1")
        msg = MIMEText(reply, "plain", "utf-8")
        msg["To"] = frm
        msg["Subject"] = subj if subj.lower().startswith("re:") else f"Re: {subj}"
        if h.get("Message-ID"):
            msg["In-Reply-To"] = h["Message-ID"]
            msg["References"] = (h.get("References", "") + " " + h["Message-ID"]).strip()
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        s2.users().drafts().create(userId="me", body={
            "message": {"raw": raw, "threadId": m.get("threadId")}}).execute()
    try:
        await asyncio.to_thread(_create)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
    short = (frm.split("<")[0] or frm).strip()[:30]
    return f"✍️ Brouillon de réponse prêt pour {short} (objet « {subj[:40]} »). Je l'envoie ?"


@tool(name="gmail_repondre",
      description="Prépare un BROUILLON de réponse à un mail (par id), dans le bon fil. "
                  "Ne l'envoie PAS — Tille relit/valide d'abord. 'consigne' oriente le ton "
                  "ou le fond (ex. « accepte poliment », « demande un délai »).",
      parameters={"type": "object", "properties": {
          "id": {"type": "string"}, "consigne": {"type": "string", "description": "Orientation (optionnel)."}},
          "required": ["id"]})
async def gmail_repondre(id: str, consigne: str = "") -> str:
    return await draft_reply(id, consigne)


def _payload_text(payload: dict) -> str:
    """Texte d'un payload Gmail (parts text/* décodées, récursif)."""
    out: list[str] = []

    def walk(p: dict) -> None:
        data = (p.get("body") or {}).get("data")
        if data and p.get("mimeType", "").startswith("text/"):
            try:
                out.append(base64.urlsafe_b64decode(data.encode()).decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001
                pass
        for sp in p.get("parts") or []:
            walk(sp)

    walk(payload or {})
    return "\n".join(out)


def _load_attachments(piece_jointe: str):
    """Charge les créations à joindre. Renvoie (liste (nom, octets), erreur|None)."""
    from kaley import artifacts
    loaded = []
    for ref in [r.strip() for r in (piece_jointe or "").replace(";", ",").split(",") if r.strip()]:
        lb = artifacts.load_bytes(ref)
        if lb is None:
            return None, f"Pièce jointe introuvable : « {ref} ». Vérifie le nom/id de la création."
        loaded.append(lb)
    return loaded, None


def _build_email_raw(destinataire: str, sujet: str, corps: str, loaded: list) -> str:
    """Construit un message MIME (multipart si pièces jointes) -> raw base64url."""
    from email.mime.text import MIMEText
    if loaded:
        import mimetypes
        from email import encoders
        from email.mime.base import MIMEBase
        from email.mime.multipart import MIMEMultipart
        m = MIMEMultipart()
        m["to"], m["subject"] = destinataire, sujet
        m.attach(MIMEText(corps, _charset="utf-8"))
        for fn, data in loaded:
            ctype = mimetypes.guess_type(fn)[0] or "application/octet-stream"
            maintype, subtype = ctype.split("/", 1)
            part = MIMEBase(maintype, subtype)
            part.set_payload(data)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=fn)
            m.attach(part)
    else:
        m = MIMEText(corps, _charset="utf-8")
        m["to"], m["subject"] = destinataire, sujet
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


@tool(name="gmail_envoyer",
      description="Envoie un mail depuis le compte de Kaley. Optionnel : 'piece_jointe' = "
                  "référence(s) de CRÉATION(S) à joindre (nom de fichier ou id ; PLUSIEURS "
                  "séparés par des virgules, ex. « rapport.pdf, chiffres.xlsx »). Demande "
                  "confirmation à Tille avant l'envoi, SAUF si le mail lui est adressé.",
      parameters={"type": "object", "properties": {
          "destinataire": {"type": "string"}, "sujet": {"type": "string"}, "corps": {"type": "string"},
          "piece_jointe": {"type": "string", "description": "Réf(s) de création(s) à joindre (nom/id ; virgules pour plusieurs), optionnel."}},
          "required": ["destinataire", "sujet", "corps"]})
async def gmail_envoyer(destinataire: str, sujet: str, corps: str, piece_jointe: str = "") -> str:
    # Charge les pièces jointes AVANT (échoue clairement si l'une est absente).
    loaded, err = _load_attachments(piece_jointe)
    if err:
        return err

    # Confirmation requise, SAUF si l'UNIQUE destinataire est Tille elle-même.
    from email.utils import getaddresses
    from kaley.config import config
    owner = (config.owner_email or "").strip().lower()
    recips = [a.strip().lower() for _, a in getaddresses([destinataire]) if a.strip()]
    exempt = bool(owner) and bool(recips) and all(r == owner for r in recips)
    if not exempt:
        pj = ("\nPièces jointes : " + ", ".join(fn for fn, _ in loaded)) if loaded else ""
        # Garde-fou Kaley_Guard : si le mail contient des valeurs du COFFRE,
        # Tille le voit DANS la demande de confirmation (labels, jamais les valeurs).
        from kaley import guard
        secrets = guard.contains_vault(f"{sujet}\n{corps}")
        alerte = (f"\n🔐 ATTENTION : contient des valeurs du coffre → {', '.join(secrets)}"
                  if secrets else "")
        if not await confirm.ask(f"📧 Envoyer ce mail ?\nÀ : {destinataire}\nObjet : {sujet}{pj}{alerte}\n\n{corps[:300]}"):
            return "Refusé par Tille — mail non envoyé."

    def _do():
        raw = _build_email_raw(destinataire, sujet, corps, loaded)
        r = _svc("gmail", "v1").users().messages().send(userId="me", body={"raw": raw}).execute()
        pj = f" avec {len(loaded)} pièce(s) jointe(s)" if loaded else ""
        return f"✅ Mail envoyé à {destinataire}{pj} (id {r.get('id')})."
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_brouillon", description="Crée un BROUILLON de mail (pas d'envoi). Sans confirmation. "
                                          "Optionnel : 'piece_jointe' = réf(s) de création(s) à joindre "
                                          "(nom/id ; virgules pour plusieurs).",
      parameters={"type": "object", "properties": {
          "destinataire": {"type": "string"}, "sujet": {"type": "string"}, "corps": {"type": "string"},
          "piece_jointe": {"type": "string", "description": "Réf(s) de création(s) à joindre, optionnel."}},
          "required": ["destinataire", "sujet", "corps"]})
async def gmail_brouillon(destinataire: str, sujet: str, corps: str, piece_jointe: str = "") -> str:
    loaded, err = _load_attachments(piece_jointe)
    if err:
        return err

    def _do():
        raw = _build_email_raw(destinataire, sujet, corps, loaded)
        _svc("gmail", "v1").users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
        pj = f" ({len(loaded)} PJ)" if loaded else ""
        return f"✅ Brouillon créé pour {destinataire}{pj}."
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_lister_brouillons",
      description="Liste les brouillons Gmail en attente (destinataire, objet, id). Utile "
                  "pour retrouver un brouillon (créé par toi ou par le tri auto) avant de l'envoyer.",
      parameters={"type": "object", "properties": {"max": {"type": "integer", "default": 10}}})
async def gmail_lister_brouillons(max: int = 10) -> str:
    def _do():
        g = _svc("gmail", "v1")
        drafts = g.users().drafts().list(userId="me", maxResults=max).execute().get("drafts", [])
        if not drafts:
            return "(aucun brouillon en attente)"
        out = []
        for d in drafts:
            full = g.users().drafts().get(userId="me", id=d["id"], format="metadata").execute()
            hdrs = {h["name"]: h["value"] for h in full.get("message", {}).get("payload", {}).get("headers", [])}
            out.append(f"#{d['id']} · À : {hdrs.get('To', '?')} — {hdrs.get('Subject', '(sans objet)')}")
        return "\n".join(out)
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="gmail_envoyer_brouillon",
      description="Envoie un brouillon Gmail existant, identifié par son id (via "
                  "gmail_lister_brouillons). Demande confirmation à Tille avant l'envoi, SAUF "
                  "si le brouillon lui est adressé à elle.",
      parameters={"type": "object", "properties": {"brouillon_id": {"type": "string"}},
                  "required": ["brouillon_id"]})
async def gmail_envoyer_brouillon(brouillon_id: str) -> str:
    from email.utils import getaddresses
    from kaley.config import config

    def _meta():
        g = _svc("gmail", "v1")
        full = g.users().drafts().get(userId="me", id=brouillon_id, format="full").execute()
        payload = full.get("message", {}).get("payload", {})
        hdrs = {h["name"]: h["value"] for h in payload.get("headers", [])}
        return hdrs.get("To", ""), hdrs.get("Subject", "(sans objet)"), _payload_text(payload)
    try:
        to, subject, body_text = await asyncio.to_thread(_meta)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)

    owner = (config.owner_email or "").strip().lower()
    recips = [a.strip().lower() for _, a in getaddresses([to]) if a.strip()]
    exempt = bool(owner) and bool(recips) and all(r == owner for r in recips)
    if not exempt:
        # Garde-fou Kaley_Guard : le CONTENU du brouillon est relu avant l'envoi —
        # une valeur du coffre dedans → Tille le voit dans la confirmation (labels).
        from kaley import guard
        secrets = guard.contains_vault(f"{subject}\n{body_text}")
        alerte = (f"\n🔐 ATTENTION : contient des valeurs du coffre → {', '.join(secrets)}"
                  if secrets else "")
        if not await confirm.ask(f"📧 Envoyer ce brouillon ?\nÀ : {to}\nObjet : {subject}{alerte}"):
            return "Refusé par Tille — brouillon non envoyé."

    def _send():
        r = _svc("gmail", "v1").users().drafts().send(userId="me", body={"id": brouillon_id}).execute()
        return f"✅ Brouillon envoyé à {to} (id {r.get('id')})."
    try:
        return await asyncio.to_thread(_send)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# ─────────────────────────── Agenda ──────────────────────────
@tool(name="agenda_google_lister", description="Liste les prochains événements de l'agenda Google de Kaley.",
      parameters={"type": "object", "properties": {"max": {"type": "integer", "default": 10}}})
async def agenda_google_lister(max: int = 10) -> str:
    def _do():
        now = datetime.now(timezone.utc).isoformat()
        ev = _svc("calendar", "v3").events().list(
            calendarId="primary", timeMin=now, maxResults=max,
            singleEvents=True, orderBy="startTime").execute().get("items", [])
        out = []
        for e in ev:
            start = e.get("start", {}).get("dateTime") or e.get("start", {}).get("date", "?")
            out.append(f"#{e['id'][:12]} · {start} — {e.get('summary','(sans titre)')}")
        return "\n".join(out) or "(aucun événement à venir)"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="agenda_google_creer",
      description="Crée un événement dans l'agenda Google. début/fin en ISO "
                  "(ex. 2026-06-27T15:00:00). Sans confirmation (facilement annulable).",
      parameters={"type": "object", "properties": {
          "titre": {"type": "string"}, "debut": {"type": "string"}, "fin": {"type": "string"},
          "description": {"type": "string"}}, "required": ["titre", "debut", "fin"]})
async def agenda_google_creer(titre: str, debut: str, fin: str, description: str = "") -> str:
    def _do():
        from kaley.config import config
        tz = config.timezone or "Europe/Paris"
        body = {"summary": titre, "description": description,
                "start": {"dateTime": debut, "timeZone": tz}, "end": {"dateTime": fin, "timeZone": tz}}
        e = _svc("calendar", "v3").events().insert(calendarId="primary", body=body).execute()
        return f"✅ Événement créé : {titre} (id {e['id'][:12]})."
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="agenda_google_supprimer",
      description="Supprime un événement de l'agenda (par id).",
      parameters={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
async def agenda_google_supprimer(id: str) -> str:
    try:
        await asyncio.to_thread(
            lambda: _svc("calendar", "v3").events().delete(
                calendarId="primary", eventId=id, sendUpdates="none").execute())
        return "✅ Événement supprimé."
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# ─────────────────────────── Drive ───────────────────────────
@tool(name="drive_chercher",
      description="Cherche des fichiers dans le Drive de Kaley (par nom). Renvoie nom + id + lien.",
      parameters={"type": "object", "properties": {
          "nom": {"type": "string"}, "max": {"type": "integer", "default": 10}}, "required": ["nom"]})
async def drive_chercher(nom: str, max: int = 10) -> str:
    def _do():
        safe = nom.replace("\\", "\\\\").replace("'", "\\'")
        q = f"name contains '{safe}' and trashed=false"
        files = _svc("drive", "v3").files().list(
            q=q, pageSize=max, fields="files(id,name,mimeType,webViewLink)").execute().get("files", [])
        return "\n".join(f"#{f['id']} · {f['name']} ({f.get('mimeType','?').split('.')[-1]})"
                         for f in files) or "(aucun fichier)"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="drive_televerser",
      description="Téléverse un fichier local (ex. depuis ~/Kaley_PC) dans le Drive de Kaley "
                  "(dossier « Secretariat », partagé avec Tille). Optionnel : 'dossier' = "
                  "sous-dossier de classement, imbriqué possible avec « / » (créé au besoin).",
      parameters={"type": "object", "properties": {
          "chemin": {"type": "string"},
          "dossier": {"type": "string", "description": "Sous-dossier (« / » pour imbriquer), optionnel."}},
          "required": ["chemin"]})
async def drive_televerser(chemin: str, dossier: str = "") -> str:
    def _do():
        from pathlib import Path
        from googleapiclient.http import MediaFileUpload
        p = Path(chemin).expanduser()
        if not p.exists():
            return f"Fichier introuvable : {p}"
        parent = _main_folder_id()
        for part in [x.strip() for x in dossier.split("/") if x.strip()]:
            parent = _find_or_create_folder(part, parent)
        media = MediaFileUpload(str(p), resumable=False)
        body = {"name": p.name}
        if parent:
            body["parents"] = [parent]
        f = _svc("drive", "v3").files().create(
            body=body, media_body=media, fields="id,webViewLink").execute()
        dest = dossier.strip() or ("Secretariat" if parent else "racine Drive")
        return f"✅ Téléversé dans {dest} : {p.name} → {f.get('webViewLink','(drive)')}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


def _find_or_create_folder(name: str, parent_id: str | None) -> str:
    """Renvoie l'id d'un sous-dossier Drive (le crée sous parent_id s'il n'existe pas)."""
    svc = _svc("drive", "v3")
    esc = name.replace("\\", "\\\\").replace("'", "\\'")
    q = (f"name='{esc}' and mimeType='application/vnd.google-apps.folder' and trashed=false")
    if parent_id:
        q += f" and '{parent_id}' in parents"
    found = svc.files().list(q=q, fields="files(id)").execute().get("files", [])
    if found:
        return found[0]["id"]
    body = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        body["parents"] = [parent_id]
    return svc.files().create(body=body, fields="id").execute()["id"]


@tool(name="creer_google_doc",
      description="Crée un VRAI Google Doc (natif, éditable en ligne) dans le Drive à partir "
                  "d'un texte. Optionnel : 'dossier' = chemin de classement, imbriqué possible "
                  "avec des « / » (ex. « Projets/Mon Dossier ») — chaque niveau "
                  "est créé s'il n'existe pas. Renvoie le lien du document.",
      parameters={"type": "object", "properties": {
          "titre": {"type": "string"}, "contenu": {"type": "string"},
          "dossier": {"type": "string", "description": "Chemin de classement, « / » pour imbriquer (optionnel)."}},
          "required": ["titre", "contenu"]})
async def creer_google_doc(titre: str, contenu: str, dossier: str = "") -> str:
    def _do():
        from googleapiclient.http import MediaInMemoryUpload
        svc = _svc("drive", "v3")
        parent = _main_folder_id()
        for part in [p.strip() for p in dossier.split("/") if p.strip()]:
            parent = _find_or_create_folder(part, parent)
        body = {"name": titre[:120], "mimeType": "application/vnd.google-apps.document"}
        if parent:
            body["parents"] = [parent]
        media = MediaInMemoryUpload(contenu.encode("utf-8"), mimetype="text/plain", resumable=False)
        f = svc.files().create(body=body, media_body=media,
                               fields="id,name,webViewLink").execute()
        loc = f" dans « {dossier} »" if dossier.strip() else " (Secretariat)"
        return f"📄 Google Doc « {f.get('name')} » créé{loc} : {f.get('webViewLink')}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# ────────────────────────── Contacts ─────────────────────────
@tool(name="contacts_chercher", description="Cherche un contact Google (nom → email/téléphone).",
      parameters={"type": "object", "properties": {"nom": {"type": "string"}}, "required": ["nom"]})
async def contacts_chercher(nom: str) -> str:
    def _do():
        s = _svc("people", "v1")
        res = s.people().searchContacts(query=nom, readMask="names,emailAddresses,phoneNumbers").execute()
        out = []
        for r in res.get("results", [])[:5]:
            p = r.get("person", {})
            name = (p.get("names", [{}])[0].get("displayName", "?"))
            mail = ", ".join(e.get("value", "") for e in p.get("emailAddresses", []))
            tel = ", ".join(t.get("value", "") for t in p.get("phoneNumbers", []))
            out.append(f"{name} — {mail or '—'}{(' · ' + tel) if tel else ''}")
        return "\n".join(out) or "(aucun contact trouvé)"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


# ─────────────────────────── Tâches ──────────────────────────
@tool(name="taches_google_lister", description="Liste les tâches Google de Kaley.",
      parameters={"type": "object", "properties": {}})
async def taches_google_lister() -> str:
    def _do():
        s = _svc("tasks", "v1")
        items = s.tasks().list(tasklist="@default", showCompleted=False).execute().get("items", [])
        return "\n".join(f"• {t.get('title','(sans titre)')}" for t in items) or "(aucune tâche)"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="taches_google_ajouter", description="Ajoute une tâche dans Google Tasks.",
      parameters={"type": "object", "properties": {"titre": {"type": "string"}}, "required": ["titre"]})
async def taches_google_ajouter(titre: str) -> str:
    try:
        await asyncio.to_thread(
            lambda: _svc("tasks", "v1").tasks().insert(tasklist="@default", body={"title": titre}).execute())
        return f"✅ Tâche ajoutée : {titre}"
    except Exception as exc:  # noqa: BLE001
        return _err(exc)


@tool(name="taches_google_terminer",
      description="Clôture (marque comme faite) ou supprime une tâche Google, retrouvée par "
                  "son titre (correspondance partielle, insensible à la casse). Mets "
                  "supprimer=true pour l'effacer complètement au lieu de la cocher.",
      parameters={"type": "object", "properties": {
          "titre": {"type": "string"},
          "supprimer": {"type": "boolean", "default": False}}, "required": ["titre"]})
async def taches_google_terminer(titre: str, supprimer: bool = False) -> str:
    def _do():
        s = _svc("tasks", "v1")
        items = s.tasks().list(tasklist="@default", showCompleted=False).execute().get("items", [])
        needle = titre.strip().lower()
        match = next((t for t in items if needle in (t.get("title", "") or "").lower()), None)
        if not match:
            return f"Aucune tâche en cours ne correspond à « {titre} »."
        tid, ttl = match["id"], match.get("title", "(sans titre)")
        if supprimer:
            s.tasks().delete(tasklist="@default", task=tid).execute()
            return f"🗑️ Tâche supprimée : {ttl}"
        s.tasks().patch(tasklist="@default", task=tid, body={"status": "completed"}).execute()
        return f"✅ Tâche clôturée : {ttl}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return _err(exc)
