# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils Kaley_Guard — Kaley met des valeurs au coffre et rend compte du pare-feu.

Le coffre est LOCAL (jamais dans le cloud). Ces outils permettent à Kaley de
protéger une valeur dès que Tille le demande (« garde ce numéro pour toi »,
« ça c'est confidentiel »), et de dire l'état du pare-feu.
"""
from __future__ import annotations

from kaley.tools import tool


@tool(name="guard_coffre",
      description="Mettre une valeur au COFFRE de Kaley_Guard : elle sera masquée avant "
                  "d'aller au cloud (elle ne quitte jamais la machine) mais reste utilisable "
                  "pour agir. À utiliser dès que Tille confie un secret (mot de passe, IBAN, "
                  "n° de carte, code, donnée sensible) ou dit « garde ça pour toi / c'est "
                  "confidentiel ». Le 'nom' sert à s'en souvenir sans révéler la valeur.",
      parameters={"type": "object", "properties": {
          "valeur": {"type": "string", "description": "La donnée sensible à protéger."},
          "nom": {"type": "string", "description": "Nom court pour la retrouver (ex « IBAN Boursorama »)."},
          "type": {"type": "string", "description": "Catégorie en MAJUSCULES (IBAN, CARTE, MDP, CODE…), optionnel."}},
          "required": ["valeur"]})
async def guard_coffre(valeur: str, nom: str = "", type: str = "SECRET") -> str:
    from kaley import guard
    if guard.vault_add(valeur, nom, type):
        _degr = ("\n⚠️ ATTENTION : le coffre est en mode DÉGRADÉ (fichier illisible) — "
                 "cette valeur est gardée EN MÉMOIRE et sera perdue au redémarrage. "
                 "Répare/supprime le fichier du coffre pour rétablir la persistance."
                 if guard.vault_degraded() else "")
        # L'avertissement va EN FIN de message : le mettre au milieu donnait
        # « sera perdue au redémarrage … je la garde en local » (audit 27/07).
        return (f"🔐 C'est au coffre (« {nom or 'sans nom'} »). "
                "Cette valeur ne partira jamais au cloud — je la garde en local et je "
                "l'utilise pour agir, mais mon cerveau distant ne la verra plus."
                + _degr)
    return "Valeur trop courte pour être protégée (minimum 3 caractères)."


@tool(name="guard_etat",
      description="État du pare-feu de confidentialité Kaley_Guard : niveau actif et "
                  "contenu du coffre (sans révéler les valeurs). À utiliser si Tille "
                  "demande « où en est ma confidentialité / qu'est-ce qui est protégé ? ».",
      parameters={"type": "object", "properties": {}})
async def guard_etat() -> str:
    from kaley import guard
    lvl = guard.level()
    names = {0: "désactivé", 1: "actif (coffre + IBAN/cartes)"}
    vault = guard.vault_list()
    lines = [f"🛡️ Kaley_Guard : niveau {lvl} — {names.get(lvl, lvl)}."]
    if vault:
        lines.append(f"Coffre ({len(vault)}) :")
        lines += [f"  • {v['label']} [{v['kind']}] {v['apercu']}" for v in vault]
    else:
        lines.append("Coffre vide.")
    lines.append("Tes secrets restent en local ; mon cerveau cloud ne voit que des masques.")
    return "\n".join(lines)
