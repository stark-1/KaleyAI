# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Backend email de Kaley — IMAP (lecture) + SMTP (envoi), stdlib uniquement.

Provider-agnostique : fonctionne avec Zoho, Fastmail, Gmail (app password)…
Pas d'OAuth. Identifiants dans .env (adresse + mot de passe d'application).

Backend de REPLI (Google/Gmail via OAuth est la voie principale). Expose
``search`` / ``read`` / ``send`` ; la confirmation d'envoi est gérée en amont
par l'outil appelant, pas ici.
"""
from __future__ import annotations

import email
import imaplib
import smtplib
import ssl
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr

from kaley.config import config


def is_configured() -> bool:
    return config.has_email


# --------------------------------------------------------------------------
# IMAP — lecture / recherche
# --------------------------------------------------------------------------
def _imap() -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(config.imap_host, config.imap_port)
    conn.login(config.email_address, config.email_password)
    return conn


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _imap_query(only_unread: bool, sender: str | None, days: int | None) -> str:
    parts = []
    if only_unread:
        parts.append("UNSEEN")
    if sender:
        parts.append(f'FROM "{sender}"')
    if days:
        from datetime import datetime, timedelta, timezone
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%d-%b-%Y")
        parts.append(f'SINCE {since}')
    return "(" + " ".join(parts) + ")" if parts else "ALL"


def search(only_unread: bool = False, sender: str | None = None,
           days: int | None = None, max_results: int = 10) -> list[dict]:
    conn = _imap()
    try:
        conn.select("INBOX")
        typ, data = conn.search(None, _imap_query(only_unread, sender, days))
        ids = data[0].split()
        ids = ids[-max_results:][::-1]  # les plus récents d'abord
        out = []
        for mid in ids:
            typ, msg_data = conn.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] FLAGS)")
            raw = b"".join(p[1] for p in msg_data if isinstance(p, tuple))
            msg = email.message_from_bytes(raw)
            flags = b" ".join(p[0] for p in msg_data if isinstance(p, tuple))
            out.append({
                "id": mid.decode(),
                "from": _decode(msg.get("From")),
                "subject": _decode(msg.get("Subject")) or "(sans objet)",
                "date": _decode(msg.get("Date")),
                "unread": b"\\Seen" not in flags,
            })
        return out
    finally:
        conn.logout()


def read(message_id: str) -> dict:
    conn = _imap()
    try:
        conn.select("INBOX")
        typ, msg_data = conn.fetch(message_id.encode(), "(RFC822)")
        raw = msg_data[0][1]
        msg = email.message_from_bytes(raw)
        return {
            "id": message_id,
            "from": _decode(msg.get("From")),
            "to": _decode(msg.get("To")),
            "subject": _decode(msg.get("Subject")) or "(sans objet)",
            "date": _decode(msg.get("Date")),
            "body": _body(msg)[:5000],
        }
    finally:
        conn.logout()


def _body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and \
                    "attachment" not in str(part.get("Content-Disposition", "")):
                return _payload(part)
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                return _payload(part)
        return ""
    return _payload(msg)


def _payload(part: email.message.Message) -> str:
    try:
        data = part.get_payload(decode=True)
        if data is None:
            return ""
        charset = part.get_content_charset() or "utf-8"
        return data.decode(charset, errors="replace")
    except Exception:
        return ""


def mark_read(message_id: str) -> None:
    conn = _imap()
    try:
        conn.select("INBOX")
        conn.store(message_id.encode(), "+FLAGS", "\\Seen")
    finally:
        conn.logout()


# --------------------------------------------------------------------------
# SMTP — envoi
# --------------------------------------------------------------------------
def send(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = config.email_address
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    ctx = ssl.create_default_context()
    if config.smtp_port == 465:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, context=ctx) as s:
            s.login(config.email_address, config.email_password)
            s.send_message(msg)
    else:  # 587 STARTTLS
        with smtplib.SMTP(config.smtp_host, config.smtp_port) as s:
            s.starttls(context=ctx)
            s.login(config.email_address, config.email_password)
            s.send_message(msg)


def check_connection() -> tuple[bool, str]:
    """Test rapide IMAP + SMTP (pour le diagnostic au setup)."""
    try:
        conn = _imap()
        conn.select("INBOX")
        conn.logout()
    except Exception as exc:
        return False, f"IMAP KO : {exc}"
    try:
        ctx = ssl.create_default_context()
        if config.smtp_port == 465:
            with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, context=ctx) as s:
                s.login(config.email_address, config.email_password)
        else:
            with smtplib.SMTP(config.smtp_host, config.smtp_port) as s:
                s.starttls(context=ctx)
                s.login(config.email_address, config.email_password)
    except Exception as exc:
        return False, f"SMTP KO : {exc}"
    return True, "IMAP + SMTP OK"
