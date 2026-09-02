# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP YouTube — récupère la transcription d'une vidéo (pour résumé).

Utilise youtube-transcript-api (gratuit, sans clé). Kaley peut ensuite résumer
le texte récupéré.
"""
import re

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("youtube", log_level="WARNING")


def _video_id(url_or_id: str) -> str:
    url_or_id = url_or_id.strip()
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([A-Za-z0-9_-]{11})", url_or_id)
    if m:
        return m.group(1)
    return url_or_id  # déjà un id


@mcp.tool()
def transcript(url_ou_id: str, langues: str = "fr,en") -> str:
    """Récupère la transcription d'une vidéo YouTube (URL ou id). À résumer ensuite."""
    vid = _video_id(url_ou_id)
    langs = [l.strip() for l in langues.split(",")]
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        api = YouTubeTranscriptApi()
        fetched = api.fetch(vid, languages=langs)
        text = " ".join(snippet.text for snippet in fetched)
    except Exception as e:  # noqa: BLE001
        return f"Transcription indisponible ({type(e).__name__}). Vidéo sans sous-titres ou privée ?"
    if not text.strip():
        return "Transcription vide."
    return text[:8000] + ("…" if len(text) > 8000 else "")


if __name__ == "__main__":
    mcp.run()
