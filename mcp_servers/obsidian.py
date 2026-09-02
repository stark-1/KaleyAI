# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP Obsidian — gestion d'un vault (dossier de notes Markdown).

Le vault est un simple dossier de fichiers .md ; pas besoin qu'Obsidian tourne.
Chemin dans .env (OBSIDIAN_VAULT_PATH). Toutes les opérations sont confinées
au vault (refus de sortir via « .. »).

Outils : liste_notes, lire_note, creer_note, ajouter_note, chercher_notes,
note_du_jour (journal quotidien YYYY-MM-DD.md).
"""
import datetime as dt
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("obsidian", log_level="WARNING")


def _vault() -> Path | None:
    """Racine du vault, TOUJOURS résolue.

    (audit 27/07) Elle ne l'était pas : `_safe` comparait bien contre
    `vault.resolve()` — la traversée était donc bloquée — mais les appelants
    faisaient `relative_to(_vault())` sur du non-résolu. Vault sur lien
    symbolique (autre disque, dossier synchronisé) = note ÉCRITE puis
    ValueError : l'assistante croyait avoir échoué et réessayait.
    On résout une fois, ici, pour que tout le fichier compare des pommes
    avec des pommes."""
    p = os.environ.get("OBSIDIAN_VAULT_PATH", "").strip()
    if not p:
        return None
    v = Path(p).expanduser()
    try:
        return v.resolve()
    except OSError:          # vault absent/inaccessible : on renvoie le chemin brut
        return v


def _safe(rel: str) -> Path | None:
    """Résout `rel` dans le vault, en ajoutant .md si absent. None si hors vault."""
    vault = _vault()
    if vault is None:
        return None
    rel = rel.strip().lstrip("/")
    if not rel.endswith(".md"):
        rel += ".md"
    target = (vault / rel).resolve()
    try:
        target.relative_to(vault)
    except ValueError:
        return None  # tentative de sortie du vault
    return target


@mcp.tool()
def liste_notes(dossier: str = "") -> str:
    """Liste les notes (.md) du vault, ou d'un sous-dossier si précisé."""
    vault = _vault()
    if vault is None or not vault.exists():
        return "Vault Obsidian non configuré ou introuvable (OBSIDIAN_VAULT_PATH)."
    base = (vault / dossier.strip()).resolve() if dossier.strip() else vault
    try:
        base.relative_to(vault)
    except ValueError:
        return "Dossier hors du vault."
    notes = sorted(str(p.relative_to(vault)) for p in base.rglob("*.md"))
    if not notes:
        return "Aucune note." + (f" (dossier : {dossier})" if dossier.strip() else "")
    extra = ""
    if len(notes) > 100:
        extra = f"\n… +{len(notes) - 100} autres"
        notes = notes[:100]
    return "\n".join(notes) + extra


@mcp.tool()
def lire_note(chemin: str) -> str:
    """Lit le contenu d'une note (chemin relatif au vault, .md optionnel)."""
    target = _safe(chemin)
    if target is None:
        return "Vault non configuré ou chemin invalide."
    if not target.exists():
        return f"Note introuvable : {chemin}"
    txt = target.read_text(encoding="utf-8", errors="replace")
    return txt[:12000] + ("\n…(tronqué)" if len(txt) > 12000 else "")


@mcp.tool()
def creer_note(titre: str, contenu: str = "", dossier: str = "") -> str:
    """Crée une note. `dossier` optionnel (créé si besoin). Refuse d'écraser."""
    rel = f"{dossier.strip()}/{titre.strip()}" if dossier.strip() else titre.strip()
    target = _safe(rel)
    if target is None:
        return "Vault non configuré ou chemin invalide."
    if target.exists():
        return f"La note « {rel} » existe déjà (utilise ajouter_note pour compléter)."
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(contenu, encoding="utf-8")
    return f"Note créée : {target.relative_to(_vault())}"


@mcp.tool()
def ajouter_note(chemin: str, texte: str) -> str:
    """Ajoute du texte à la fin d'une note (la crée si elle n'existe pas)."""
    target = _safe(chemin)
    if target is None:
        return "Vault non configuré ou chemin invalide."
    target.parent.mkdir(parents=True, exist_ok=True)
    prefix = "" if (not target.exists() or target.read_text(encoding="utf-8").endswith("\n")) else "\n"
    with target.open("a", encoding="utf-8") as f:
        f.write(prefix + texte + "\n")
    return f"Ajouté à : {target.relative_to(_vault())}"


@mcp.tool()
def chercher_notes(requete: str) -> str:
    """Recherche plein-texte (insensible à la casse) dans toutes les notes."""
    vault = _vault()
    if vault is None or not vault.exists():
        return "Vault Obsidian non configuré ou introuvable."
    q = requete.strip().lower()
    if not q:
        return "Requête vide."
    hits = []
    for p in sorted(vault.rglob("*.md")):
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:  # noqa: BLE001
            continue
        low = txt.lower()
        if q in low or q in p.name.lower():
            idx = low.find(q)
            snippet = ""
            if idx >= 0:
                start = max(0, idx - 40)
                snippet = " — …" + txt[start:idx + len(q) + 40].replace("\n", " ").strip() + "…"
            hits.append(f"{p.relative_to(vault)}{snippet}")
        if len(hits) >= 30:
            break
    return "\n".join(hits) if hits else f"Aucune note ne contient « {requete} »."


@mcp.tool()
def note_du_jour(texte: str) -> str:
    """Ajoute une ligne horodatée à la note du jour (journal YYYY-MM-DD.md)."""
    now = dt.datetime.now()
    return ajouter_note(now.strftime("%Y-%m-%d"), f"- {now.strftime('%H:%M')} {texte}")


if __name__ == "__main__":
    mcp.run()
