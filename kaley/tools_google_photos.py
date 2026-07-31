# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils Google Photos de Kaley — SON album à elle.

Limite API Google (depuis 2025) : une app n'accède qu'aux médias QU'ELLE a
créés/téléversés (scopes ``photoslibrary.appendonly`` +
``photoslibrary.readonly.appcreateddata``). C'est exactement le besoin : Kaley
a SES photos (générées ou sauvegardées par elle), pas ta photothèque perso.
Piocher dans TA photothèque demanderait le Picker (interactif) — hors d'un bot.

Flux : (1) elle CRÉE une image/vidéo, (2) ``photos_televerser`` la range dans
son album Google Photos, (3) plus tard ``photos_envoyer`` la renvoie. Si on lui
demande une photo d'elle, elle pioche dans son album OU en crée une nouvelle.

⚠️ Nécessite une ré-autorisation après ajout des scopes : /google reauth.
"""
from __future__ import annotations

import asyncio
import logging
import random
from pathlib import Path

import httpx

from kaley import media
from kaley.tools import tool

log = logging.getLogger("kaley.gphotos")

_API = "https://photoslibrary.googleapis.com/v1"
_UPLOAD = "https://photoslibrary.googleapis.com/v1/uploads"
ALBUM_DEFAULT = "Créations de Kaley"     # ses créations (images/vidéos générées)
APPEARANCE_ALBUM = "Kaley"               # ses VRAIES photos (son apparence)
_album_cache: dict[str, str] = {}


async def _token() -> str | None:
    from kaley import google_auth
    if not google_auth.is_configured():
        return None
    try:
        creds = await asyncio.to_thread(google_auth.get_credentials)
        return creds.token
    except Exception as exc:  # noqa: BLE001
        log.warning("Photos : credentials indisponibles (%s)", exc)
        return None


def _reauth_msg() -> str:
    return ("Accès Google Photos refusé — il faut ré-autoriser avec les nouveaux "
            "droits Photos : tape /google reauth (et vérifie que les scopes Photos "
            "sont cochés sur l'écran de consentement).")


def _mime(name: str, data: bytes) -> str:
    n = name.lower()
    for ext, m in ((".png", "image/png"), (".jpg", "image/jpeg"), (".jpeg", "image/jpeg"),
                   (".webp", "image/webp"), (".gif", "image/gif"),
                   (".mp4", "video/mp4"), (".mov", "video/quicktime"), (".webm", "video/webm")):
        if n.endswith(ext):
            return m
    if data[:8].startswith(b"\x89PNG"):
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return "application/octet-stream"


def _resolve(fichier: str) -> tuple[str, bytes] | None:
    """Trouve le fichier : d'abord une création archivée (id/nom), sinon un
    chemin dans le PC de Kaley, sinon un chemin absolu."""
    from kaley import artifacts, pc
    loaded = artifacts.load_bytes(fichier)
    if loaded:
        return loaded
    try:
        p = pc.resolve(fichier) if hasattr(pc, "resolve") else Path(fichier).expanduser()
    except Exception:  # noqa: BLE001
        p = Path(fichier).expanduser()
    if p.exists() and p.is_file():
        return (p.name, p.read_bytes())
    return None


async def _album_id(client: httpx.AsyncClient, token: str, titre: str) -> str | None:
    """Id de l'album (créé par l'app), créé s'il n'existe pas. Mémoïsé."""
    if titre in _album_cache:
        return _album_cache[titre]
    hdr = {"Authorization": f"Bearer {token}"}
    r = await client.get(f"{_API}/albums", params={"pageSize": 50, "excludeNonAppCreatedData": True}, headers=hdr)
    if r.status_code < 400:
        for a in r.json().get("albums", []):
            if a.get("title") == titre:
                _album_cache[titre] = a["id"]
                return a["id"]
    r = await client.post(f"{_API}/albums", headers=hdr, json={"album": {"title": titre}})
    if r.status_code < 400:
        aid = r.json().get("id")
        if aid:
            _album_cache[titre] = aid
        return aid
    return None


@tool(
    name="photos_televerser",
    description="Sauvegarde une image/vidéo (que tu viens de créer, ou un fichier de "
                "ton PC) dans TON album Google Photos. Utilise-le pour garder tes "
                "créations ou tes photos de toi. Donne l'identifiant/nom de la création "
                "ou un chemin de fichier.",
    parameters={
        "type": "object",
        "properties": {
            "fichier": {"type": "string", "description": "Id/nom d'une création archivée, ou chemin de fichier."},
            "album": {"type": "string", "description": f"Album cible (défaut : « {ALBUM_DEFAULT} »)."},
            "description": {"type": "string", "description": "Légende (optionnel)."},
        },
        "required": ["fichier"],
    },
)
async def upload_bytes(name: str, data: bytes, album: str = ALBUM_DEFAULT, description: str = "") -> str:
    """Téléverse des OCTETS (image/vidéo) dans un album Google Photos. Réutilisable
    (ex. sauvegarder une image générée sans passer par un fichier)."""
    token = await _token()
    if not token:
        return "Google non connecté — tape /google reauth."
    async with httpx.AsyncClient(timeout=90.0) as client:
        up = await client.post(_UPLOAD, content=data, headers={
            "Authorization": f"Bearer {token}",
            "Content-type": "application/octet-stream",
            "X-Goog-Upload-Content-Type": _mime(name, data),
            "X-Goog-Upload-Protocol": "raw",
        })
        if up.status_code in (401, 403):
            return _reauth_msg()
        if up.status_code >= 400:
            return f"Téléversement échoué (upload {up.status_code})."
        upload_token = up.text.strip()
        album_id = await _album_id(client, token, album or ALBUM_DEFAULT)
        body = {"newMediaItems": [{
            "description": (description or name)[:1000],
            "simpleMediaItem": {"uploadToken": upload_token, "fileName": name},
        }]}
        if album_id:
            body["albumId"] = album_id
        cr = await client.post(f"{_API}/mediaItems:batchCreate",
                               headers={"Authorization": f"Bearer {token}"}, json=body)
        if cr.status_code in (401, 403):
            return _reauth_msg()
        if cr.status_code >= 400:
            return f"Enregistrement dans Photos échoué ({cr.status_code}: {cr.text[:120]})."
        res = (cr.json().get("newMediaItemResults") or [{}])[0]
        st = (res.get("status") or {}).get("message", "OK")
        return f"📸 « {name} » ajoutée à ton album Google Photos « {album or ALBUM_DEFAULT} » ({st})."


async def photos_televerser(fichier: str, album: str = ALBUM_DEFAULT, description: str = "") -> str:
    loaded = _resolve(fichier)
    if not loaded:
        return f"Fichier introuvable : « {fichier} »."
    name, data = loaded
    return await upload_bytes(name, data, album, description)


@tool(
    name="photos_lister",
    description="Liste TES photos Google Photos (celles que tu as créées/sauvegardées), "
                "avec leur identifiant. Optionnellement filtrées par album.",
    parameters={
        "type": "object",
        "properties": {
            "album": {"type": "string", "description": "Nom d'album (vide = toutes tes photos)."},
            "max": {"type": "integer", "description": "Nombre max (défaut 15)."},
        },
    },
)
async def photos_lister(album: str = "", max: int = 15) -> str:
    token = await _token()
    if not token:
        return "Google non connecté — tape /google reauth."
    hdr = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        if album:
            aid = await _album_id(client, token, album)
            if not aid:
                return f"Album « {album} » introuvable."
            r = await client.post(f"{_API}/mediaItems:search", headers=hdr,
                                  json={"albumId": aid, "pageSize": min(max, 50)})
        else:
            r = await client.get(f"{_API}/mediaItems", headers=hdr, params={"pageSize": min(max, 50)})
        if r.status_code in (401, 403):
            return _reauth_msg()
        if r.status_code >= 400:
            return f"Lecture Photos échouée ({r.status_code})."
        items = r.json().get("mediaItems", [])
        if not items:
            return "Tu n'as pas encore de photo (de toi) enregistrée."
        # id COMPLET (nécessaire pour photos_retirer / photos_envoyer par id).
        lines = [f"#{i} {it.get('filename', '?')}  (id={it.get('id', '')})"
                 for i, it in enumerate(items)]
        return "📷 Tes photos Google Photos :\n" + "\n".join(lines)


@tool(
    name="photos_envoyer",
    description="Envoie à Tille une de TES photos Google Photos. Par défaut pioche dans "
                "l'album « Kaley » (tes vraies photos) — c'est l'outil pour « une photo "
                "de toi ». Donne un media_id pour une photo précise, ou un autre album.",
    parameters={
        "type": "object",
        "properties": {
            "media_id": {"type": "string", "description": "Id précis (sinon une au hasard de l'album)."},
            "album": {"type": "string", "description": f"Album où piocher (défaut « {APPEARANCE_ALBUM} » = tes vraies photos)."},
        },
    },
)
async def photos_envoyer(media_id: str = "", album: str = APPEARANCE_ALBUM) -> str:
    token = await _token()
    if token:
        try:
            hdr = {"Authorization": f"Bearer {token}"}
            async with httpx.AsyncClient(timeout=60.0) as client:
                item = None
                if media_id:
                    r = await client.get(f"{_API}/mediaItems/{media_id}", headers=hdr)
                    if r.status_code < 400:
                        item = r.json()
                if item is None:
                    aid = await _album_id(client, token, album or APPEARANCE_ALBUM)
                    if aid:
                        r = await client.post(f"{_API}/mediaItems:search", headers=hdr,
                                              json={"albumId": aid, "pageSize": 50})
                    else:
                        r = await client.get(f"{_API}/mediaItems", headers=hdr, params={"pageSize": 50})
                    items = r.json().get("mediaItems", []) if r.status_code < 400 else []
                    if items:
                        item = random.choice(items)
                if item and item.get("baseUrl"):
                    img = await client.get(item["baseUrl"] + "=d")  # =d : fichier d'origine
                    if img.status_code < 400:
                        media.add_image(img.content)
                        return f"📸 Photo envoyée à Tille ({item.get('filename', 'photo')})."
        except Exception as exc:  # noqa: BLE001
            log.warning("Photos envoi (Google) KO, repli local : %s", exc)
    # Secours fiable : photo LOCALE (uniquement pour une photo d'elle, pas une création précise).
    if not media_id and (album or APPEARANCE_ALBUM) == APPEARANCE_ALBUM:
        from kaley import tools_selfie
        return await tools_selfie.envoyer_ma_photo()
    return ("Google non connecté — /google reauth." if not token
            else "Aucune photo trouvée dans cet album.")


@tool(
    name="photos_retirer",
    description="Retire une de TES photos d'un album Google Photos (par son id, obtenu "
                "via photos_lister). Note : ça l'enlève de l'album ; l'API Google ne "
                "permet pas la suppression définitive de la photothèque (seule l'app le fait).",
    parameters={
        "type": "object",
        "properties": {
            "media_id": {"type": "string", "description": "Id de la photo à retirer."},
            "album": {"type": "string", "description": f"Album d'où la retirer (défaut « {ALBUM_DEFAULT} »)."},
        },
        "required": ["media_id"],
    },
)
async def photos_retirer(media_id: str, album: str = ALBUM_DEFAULT) -> str:
    token = await _token()
    if not token:
        return "Google non connecté — /google reauth."
    hdr = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        aid = await _album_id(client, token, album or ALBUM_DEFAULT)
        if not aid:
            return f"Album « {album or ALBUM_DEFAULT} » introuvable."
        r = await client.post(f"{_API}/albums/{aid}:batchRemoveMediaItems",
                              headers=hdr, json={"mediaItemIds": [media_id]})
        if r.status_code in (401, 403):
            return _reauth_msg()
        if r.status_code >= 400:
            return f"Retrait échoué ({r.status_code}: {r.text[:120]})."
        return f"🗑 Photo retirée de l'album « {album or ALBUM_DEFAULT} »."
