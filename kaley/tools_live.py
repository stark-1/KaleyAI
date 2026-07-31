# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils MODE LIVE (téléphone ET PC, pages web tailnet). Kaley LIT ces flux ; elle
ne pilote pas. Les flux ne sont pas analysés en
continu : Kaley regarde/écoute À LA DEMANDE la dernière image/le dernier clip.

- Téléphone (page /live) : caméra + position + micro.
- PC (page /live/pc) : écran (ou caméra) + micro.
"""
from __future__ import annotations

import base64

from kaley.tools import tool

_VISION_SYS = (
    "Tu analyses une image d'un flux LIVE de Tille (sa {quoi}). Décris fidèlement et "
    "utilement la scène — objets, texte lisible, ce qui se passe. S'il y a un visage : décris "
    "l'EXPRESSION apparente sans JAMAIS affirmer l'émotion réelle (hypothèse incertaine). Sois "
    "honnête sur ce que tu ne distingues pas.")


async def _voir(node: str, quoi: str, question: str) -> str:
    from kaley import live_state
    data, age = live_state.get_frame(node)
    if not data:
        return (f"Le mode live ({quoi}) n'est pas actif. Demande à Tille d'ouvrir la page Live "
                f"({'/live' if node == 'telephone' else '/live/pc'}) et de démarrer.")
    if age is not None and age > 30:
        return (f"La dernière image ({quoi}) date de {int(age)} s — le live semble arrêté. "
                f"Demande à Tille de rouvrir/relancer la page Live.")
    try:
        from kaley import media
        media.add_document(f"live_{node}.jpg", data)   # Tille voit aussi
    except Exception:  # noqa: BLE001
        pass
    try:
        from kaley.config import config
        from kaley.llm import get_llm
        msgs = [{"role": "system", "content": _VISION_SYS.format(quoi=quoi)},
                {"role": "user", "content": [
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {
                        "url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")}}]}]
        out = await get_llm().chat(msgs, model_override=config.model_vision, use_cache=False, max_tokens=700)
        return (getattr(out, "text", "") or "").strip() or "Image reçue mais description vide."
    except Exception as e:  # noqa: BLE001
        return f"Image reçue mais analyse impossible ({type(e).__name__})."


@tool(name="telephone_voir",
      description="Regarde la DERNIÈRE image de la caméra du TÉLÉPHONE en mode live (page /live "
                  "ouverte). Pour ce que Tille te montre avec son tel. Ne marche que si le live est actif.",
      parameters={"type": "object", "properties": {
          "question": {"type": "string", "description": "Ce que tu cherches à voir."}}})
async def telephone_voir(question: str = "Décris la scène : objets, lieu, action, texte.") -> str:
    return await _voir("telephone", "caméra du téléphone", question)


@tool(name="ecran_voir",
      description="Regarde la DERNIÈRE image du PC en mode live (page /live/pc ouverte) : l'ÉCRAN "
                  "partagé ou la caméra du PC. Pour voir ce qui est affiché sur l'ordinateur de Tille. "
                  "Lecture seule.",
      parameters={"type": "object", "properties": {
          "question": {"type": "string", "description": "Ce que tu cherches à voir sur l'écran."}}})
async def ecran_voir(question: str = "Décris ce qui est affiché à l'écran (fenêtres, texte, contenu).") -> str:
    return await _voir("pc", "écran du PC", question)


@tool(name="live_etat",
      description="État des flux LIVE (téléphone, PC) : en ligne, position, batterie, fraîcheur "
                  "image/audio. Lecture seule.",
      parameters={"type": "object", "properties": {}})
async def live_etat() -> str:
    from kaley import live_state
    sts = live_state.all_status()
    online = [s for s in sts if s["online"]]
    if not online:
        return "Aucun flux live actif (aucune page Live ouverte)."
    out = []
    for s in online:
        parts = [f"📱 {s['node']} EN LIGNE" if s['node'] == 'telephone' else f"💻 {s['node']} EN LIGNE"]
        if s.get("position"):
            p = s["position"]; parts.append(f"position {p.get('lat')},{p.get('lon')} (±{p.get('acc')}m)")
        if s.get("battery"):
            b = s["battery"]; parts.append(f"batterie {b.get('pct')}%" + (" ⚡" if b.get("charging") else ""))
        if s.get("frame_age_s") is not None:
            parts.append(f"image {int(s['frame_age_s'])}s")
        if s.get("audio_age_s") is not None:
            parts.append(f"audio {int(s['audio_age_s'])}s")
        out.append(" · ".join(parts))
    return "\n".join(out)
