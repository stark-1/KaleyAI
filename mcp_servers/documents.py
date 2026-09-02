# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP documents — lit PDF/DOCX/PPTX/XLSX/HTML via MarkItDown.

Convertit un document (local ou URL) en texte Markdown que Kaley peut lire,
résumer, etc. Comble le trou : avant, elle ne pouvait pas lire le contenu
texte d'un PDF/Word/Excel.
"""
from markitdown import MarkItDown
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("documents")
_md = MarkItDown()


@mcp.tool()
def lire_document(chemin_ou_url: str, max_chars: int = 8000) -> str:
    """Lit un document (PDF, Word, PowerPoint, Excel, HTML, csv...) et renvoie
    son contenu texte. Accepte un chemin local ou une URL."""
    try:
        result = _md.convert(chemin_ou_url)
        text = (result.text_content or "").strip()
    except Exception as e:  # noqa: BLE001
        return f"Lecture impossible ({type(e).__name__}). Format non supporté ou fichier introuvable ?"
    if not text:
        return "Document vide ou sans texte extractible."
    return text[:max_chars] + ("…" if len(text) > max_chars else "")


if __name__ == "__main__":
    mcp.run()
