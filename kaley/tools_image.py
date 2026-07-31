# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outil de génération d'image de Kaley (via OpenRouter).

Le modèle image renvoie l'image en data URL base64 dans message.images ;
on la décode et on la dépose dans l'outbox média (envoyée ensuite sur
Telegram). L'outil renvoie au LLM un simple accusé texte.
"""
from __future__ import annotations

import base64
import os

import httpx

from kaley import artifacts, media
from kaley.config import config
from kaley.llm import OPENROUTER_URL
from kaley.tools import tool


def _decode_data_url(url: str) -> bytes | None:
    if not url.startswith("data:"):
        return None
    try:
        b64 = url.split(",", 1)[1]
        return base64.b64decode(b64)
    except (IndexError, ValueError):
        return None


@tool(
    name="generate_image",
    description="Génère une image à partir d'une description textuelle (création "
                "visuelle, illustration, maquette). L'image est envoyée à Tille.",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Description précise de l'image voulue."},
        },
        "required": ["prompt"],
    },
)
async def generate_image(prompt: str) -> str:
    if not config.has_llm:
        return "Génération indisponible (pas de clé OpenRouter)."
    payload = {
        "model": config.model_image,
        "messages": [{"role": "user", "content": prompt}],
        "modalities": ["image", "text"],
    }
    headers = {
        "Authorization": f"Bearer {config.openrouter_api_key}",
        "HTTP-Referer": "https://github.com/stark-1/KaleyAI",
        "X-Title": "Kaley AI",
    }
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(OPENROUTER_URL, json=payload, headers=headers)
            if resp.status_code >= 400:
                return f"Génération échouée (OpenRouter {resp.status_code}: {resp.text[:200]})."
            data = resp.json()
    except httpx.HTTPError as exc:
        return f"Génération échouée : {exc}"

    msg = (data.get("choices") or [{}])[0].get("message", {}) or {}
    images = msg.get("images") or []
    count = 0
    for img in images:
        url = (img.get("image_url") or {}).get("url", "")
        raw = _decode_data_url(url)
        if raw:
            media.add_image(raw)
            suffix = f"-{count+1}" if len(images) > 1 else ""
            artifacts.archive("image", f"{prompt[:40]}{suffix}.png", raw, summary=prompt)
            count += 1
    if count:
        # On enregistre aussi le coût approximatif côté garde-fou.
        from kaley.llm import get_llm
        get_llm().guard.record(config.model_image, 0, 0, cost_override=0.05 * count)
        return f"Image générée ({count}). Envoyée à Tille."
    return "Le modèle n'a pas renvoyé d'image. Reformule la demande."


def _mime(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


async def _edit_image_bytes(src, instruction: str) -> bytes | None:
    """Édite une (ou PLUSIEURS) image(s) via le modèle image et renvoie l'image
    résultante (octets), ou None. ``src`` = octets ou liste d'octets (multi-référence
    pour verrouiller une identité). Lève sur erreur réseau/HTTP. Mutualisé par
    editer_image et ma_photo_scene."""
    srcs = list(src) if isinstance(src, (list, tuple)) else [src]
    content: list[dict] = [{"type": "text", "text": instruction}]
    for s in srcs:
        durl = f"data:{_mime(s)};base64," + base64.b64encode(s).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": durl}})
    payload = {
        "model": config.model_image,
        "messages": [{"role": "user", "content": content}],
        "modalities": ["image", "text"],
    }
    headers = {
        "Authorization": f"Bearer {config.openrouter_api_key}",
        "HTTP-Referer": "https://github.com/stark-1/KaleyAI",
        "X-Title": "Kaley AI",
    }
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(OPENROUTER_URL, json=payload, headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError(f"OpenRouter {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
    msg = (data.get("choices") or [{}])[0].get("message", {}) or {}
    for img in (msg.get("images") or []):
        raw = _decode_data_url((img.get("image_url") or {}).get("url", ""))
        if raw:
            return raw
    return None


@tool(
    name="editer_image",
    description="Modifie une image EXISTANTE selon une instruction (corriger, "
                "changer le fond, ajouter/retirer un élément, recolorer...). "
                "`reference` = identifiant ou mot-clé d'une de tes créations/photos "
                "archivées (vois lister_creations), OU un chemin de fichier. "
                "L'image modifiée est envoyée à Tille et archivée.",
    parameters={
        "type": "object",
        "properties": {
            "instruction": {"type": "string", "description": "Ce qu'il faut changer sur l'image."},
            "reference": {"type": "string",
                          "description": "Id/mot-clé d'un artefact image, ou chemin de fichier."},
        },
        "required": ["instruction", "reference"],
    },
)
async def editer_image(instruction: str, reference: str) -> str:
    if not config.has_llm:
        return "Édition d'image indisponible (pas de clé OpenRouter)."
    from pathlib import Path

    from kaley import artifacts
    src = None
    p = Path(reference.strip())
    if p.is_file():
        src = p.read_bytes()
    else:
        loaded = artifacts.load_bytes(reference)
        if loaded:
            src = loaded[1]
    if not src:
        return (f"Image introuvable pour « {reference} ». Donne un identifiant "
                "(lister_creations), un mot-clé, ou un chemin de fichier.")

    try:
        raw = await _edit_image_bytes(src, instruction)
    except (httpx.HTTPError, RuntimeError) as exc:
        return f"Édition échouée : {exc}"
    if not raw:
        return "Le modèle n'a pas renvoyé d'image modifiée. Reformule l'instruction."
    media.add_image(raw)
    artifacts.archive("image", f"edit_{instruction[:30]}.png", raw, summary=f"Édition: {instruction}")
    from kaley.llm import get_llm
    get_llm().guard.record(config.model_image, 0, 0, cost_override=0.05)
    return "Image modifiée et envoyée à Tille."


def _two_pass() -> bool:
    """2e passe de cohérence active (défaut oui). KALEY_PHOTO_2PASS=0 pour couper."""
    return os.environ.get("KALEY_PHOTO_2PASS", "1").strip().lower() not in ("0", "false", "no", "off")


_COHERENCE_INSTRUCTION = (
    "La PREMIÈRE image est un portrait généré ; les images SUIVANTES sont les vraies "
    "photos de référence de la personne. Garde EXACTEMENT la scène, le décor, la tenue, "
    "la lumière et la pose de la première image, mais CORRIGE le visage et la tête pour "
    "qu'ils correspondent À L'IDENTIQUE aux photos de référence : mêmes traits (yeux, nez, "
    "bouche, sourcils, mâchoire), même teint, même coiffure et couleur de cheveux, même "
    "âge, même morphologie. Le résultat doit être reconnaissable comme la MÊME personne "
    "que les références. Photoréaliste, une seule personne, sans texte ni filigrane.")


async def _enrich_scene(scene: str) -> str:
    """Optimise la demande en description visuelle riche (décor, lumière, ambiance,
    cadrage, style photo) SANS toucher au visage/identité. Repli sur la scène brute."""
    try:
        from kaley.llm import get_llm
        res = await get_llm().chat([
            {"role": "system", "content":
                "Transforme une demande courte en description visuelle détaillée pour une "
                "PHOTO photoréaliste : décor, lumière, ambiance, cadrage, style d'appareil. "
                "NE décris PAS le visage, l'âge ni l'identité de la personne (fixes). "
                "Réponds UNIQUEMENT la description, 1-2 phrases."},
            {"role": "user", "content": scene},
        ], max_tokens=160, temperature=0.7, use_cache=False)
        return (res.text or "").strip() or scene
    except Exception:  # noqa: BLE001
        return scene


def _last_received_image() -> bytes | None:
    """Octets de la dernière photo reçue de Tille (archivée par respond_image)."""
    rows = artifacts.listing(query="photo_recue", limit=1)
    if rows:
        loaded = artifacts.load_bytes(rows[0]["id"])
        if loaded:
            return loaded[1]
    return None


async def _finalize_photo(raw: bytes, refs: list, label: str) -> str:
    """2e passe de cohérence (optionnelle) + envoi + archive + sauvegarde Google
    Photos. Renvoie le suffixe de message (« et gardée… » ou '')."""
    from kaley.llm import get_llm
    get_llm().guard.record(config.model_image, 0, 0, cost_override=0.05)  # passe 1
    if _two_pass() and refs:
        try:
            fixed = await _edit_image_bytes([raw, *refs], _COHERENCE_INSTRUCTION)
        except (httpx.HTTPError, RuntimeError):
            fixed = None
        if fixed:
            raw = fixed
            get_llm().guard.record(config.model_image, 0, 0, cost_override=0.05)  # passe 2
    media.add_image(raw)
    artifacts.archive("image", f"kaley_{label[:24]}.png", raw, summary=f"Kaley — {label}")
    try:
        from kaley import tools_google_photos as gp
        msg = await gp.upload_bytes(f"kaley_{label[:24]}.png", raw,
                                    album=gp.APPEARANCE_ALBUM, description=f"Kaley — {label}")
        return " et gardée dans ton Google Photos" if "ajoutée" in msg else ""
    except Exception:  # noqa: BLE001
        return ""


@tool(
    name="ma_photo_scene",
    description="Crée une photo de TOI dans une situation ou une tenue précise, À PARTIR "
                "de tes vraies photos : MÊME visage et MÊMES proportions (c'est bien toi, "
                "juste ailleurs/autrement habillée). Ex : « au bureau », « en robe rouge », "
                "« à la plage au coucher de soleil ». Envoyée à Tille ET gardée dans ton "
                "Google Photos. Préfère ça à renvoyer toujours la même photo du stock.",
    parameters={
        "type": "object",
        "properties": {
            "scene": {"type": "string",
                      "description": "Décor/situation et/ou tenue voulus (ex : « au bureau, tailleur »)."},
        },
        "required": ["scene"],
    },
)
async def ma_photo_scene(scene: str) -> str:
    if not config.has_llm:
        return "Indisponible (pas de clé OpenRouter)."
    from kaley import tools_selfie
    refs = tools_selfie.pick_several_jpegs(3)   # multi-référence -> identité verrouillée
    if not refs:
        return "Je n'ai pas de photo de référence (dossier vide)."
    enriched = await _enrich_scene(scene)   # (repasse 30/07) manquait : NameError à chaque appel
    instruction = (
        "Ces images sont des photos de référence de la MÊME personne (son identité). "
        "Génère UNE nouvelle photo PHOTORÉALISTE d'ELLE en conservant son identité À "
        "L'IDENTIQUE et de façon RECONNAISSABLE : exactement le même visage et les mêmes "
        "traits (yeux, nez, bouche, sourcils, forme du visage et de la mâchoire), le même "
        "teint/carnation, la même couleur et coiffure de cheveux, le même âge, la même "
        "morphologie et les mêmes proportions du corps. INTERDIT : l'embellir, la lisser, "
        "la rajeunir/vieillir, changer son origine, son maquillage par défaut ou ses "
        "traits ; ne crée PAS une autre personne ni un visage générique. Scène : "
        f"{enriched}. Une seule personne, cadrage portrait naturel, lumière réaliste, "
        "sans texte ni filigrane.")
    try:
        raw = await _edit_image_bytes(refs, instruction)
    except (httpx.HTTPError, RuntimeError) as exc:
        return f"Création échouée : {exc}"
    if not raw:
        return "Le modèle n'a pas pu créer la variation. Reformule la scène."
    saved = await _finalize_photo(raw, refs, scene)
    return f"📸 Photo de toi « {scene} » envoyée à Tille{saved}."


@tool(
    name="ma_photo_avec",
    description="Crée une photo de TOI portant/utilisant un ARTICLE montré sur une image "
                "(chaussures, talons, maillot de bain, robe, accessoire, ou un décor). "
                "L'article doit avoir été ENVOYÉ en photo juste avant (sinon donne son "
                "id/chemin via « article »). Garde ton visage et tes proportions. "
                "Envoyée à Tille et gardée dans ton Google Photos.",
    parameters={
        "type": "object",
        "properties": {
            "scene": {"type": "string", "description": "Contexte/pose voulus (ex : « en bord de piscine »)."},
            "article": {"type": "string", "description": "Id/chemin de l'image de l'article (vide = dernière photo reçue)."},
        },
        "required": ["scene"],
    },
)
async def ma_photo_avec(scene: str, article: str = "") -> str:
    if not config.has_llm:
        return "Indisponible (pas de clé OpenRouter)."
    item = None
    if article.strip():
        from pathlib import Path
        p = Path(article.strip())
        if p.is_file():
            item = p.read_bytes()
        else:
            loaded = artifacts.load_bytes(article)
            if loaded:
                item = loaded[1]
    if item is None:
        item = _last_received_image()
    if item is None:
        return ("Envoie-moi d'abord la photo de l'article (chaussures, maillot, robe…), "
                "puis redemande — ou donne son identifiant via « article ».")
    from kaley import tools_selfie
    refs = tools_selfie.pick_several_jpegs(3)
    if not refs:
        return "Je n'ai pas de photo de référence (dossier vide)."
    enriched = await _enrich_scene(scene)
    instruction = (
        "Les premières images sont des photos de référence de la PERSONNE (identité à "
        "conserver À L'IDENTIQUE : visage, traits, teint, cheveux, âge, morphologie, "
        "proportions). La DERNIÈRE image montre un ARTICLE (vêtement, chaussures, "
        "accessoire ou décor). Génère une photo PHOTORÉALISTE de CETTE personne en train "
        "de PORTER/UTILISER l'article exactement tel qu'il est (même modèle, couleur, "
        f"forme, matière). Contexte : {enriched}. Une seule personne, cadrage naturel, "
        "lumière réaliste, sans texte ni filigrane.")
    try:
        raw = await _edit_image_bytes([*refs, item], instruction)
    except (httpx.HTTPError, RuntimeError) as exc:
        return f"Création échouée : {exc}"
    if not raw:
        return "Le modèle n'a pas pu créer l'image. Reformule ou renvoie l'article."
    saved = await _finalize_photo(raw, refs, scene)
    return f"📸 Photo de toi avec « {scene} » envoyée à Tille{saved}."
