# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils mémoire de Kaley : mémoriser et retrouver des faits durables."""
from __future__ import annotations

from kaley.tools import tool


@tool(
    name="remember",
    description="Mémorise un fait durable sur Tille ou une préférence (à utiliser "
                "quand Tille partage une info qui resservira : goûts, contacts, "
                "habitudes, décisions). Pas pour les détails jetables.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Le fait à retenir, formulé clairement."},
            "kind": {"type": "string", "enum": ["fact", "profile", "learning"],
                     "description": "fact=info, profile=préférence/trait, learning=leçon."},
        },
        "required": ["text"],
    },
)
async def remember(text: str, kind: str = "fact") -> str:
    from kaley.memory import get_memory
    get_memory().remember(text, kind=kind)
    return f"Noté ({kind}) : {text}"


@tool(
    name="note_about_owner",   # ex-note_about_tille (généralisation)
    description="Inscrit DURABLEMENT un trait, une préférence ou une habitude de Tille "
                "dans ton IDENTITY (section « Ce que je sais sur Tille »). À utiliser pour "
                "ce qui doit faire partie de qui tu es vis-à-vis de Tille sur le long terme. "
                "Pour un fait ponctuel, utilise plutôt remember.",
    parameters={
        "type": "object",
        "properties": {"fact": {"type": "string", "description": "Le trait/préférence à graver."}},
        "required": ["fact"],
    },
)
async def note_about_owner(fact: str) -> str:
    from kaley.config import config
    path = config.identity_md
    text = path.read_text(encoding="utf-8")
    marker = "## Ce que je sais sur Tille"
    bullet = f"- {fact.strip()}"
    if bullet in text:
        return "Déjà noté."
    if marker in text:
        # Insère juste après le titre de section.
        idx = text.index(marker) + len(marker)
        # Saute une éventuelle ligne « _(se remplit…)_ ».
        text = text[:idx] + "\n" + bullet + text[idx:]
    else:
        text = text.rstrip() + f"\n\n{marker}\n{bullet}\n"
    path.write_text(text, encoding="utf-8")
    # Et aussi en mémoire long terme.
    from kaley.memory import get_memory
    get_memory().remember(fact, kind="profile")
    return f"Noté dans mon IDENTITY : {fact}"


@tool(
    name="recall",
    description="Cherche dans la mémoire long terme des faits déjà mémorisés sur Tille.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Ce qu'on cherche."},
        },
        "required": ["query"],
    },
)
async def recall(query: str) -> str:
    # On distingue « rien trouvé » (fait certain) d'un « échec de la recherche »
    # (ne PAS affirmer qu'il n'y a rien si la mémoire n'a pas pu être interrogée).
    from kaley.db import get_db
    try:
        rows = get_db().search_memory(query, limit=5)
    except Exception as exc:  # noqa: BLE001
        return f"Je n'ai pas pu interroger ma mémoire ({type(exc).__name__}) — réessaie."
    if not rows:
        return "Rien en mémoire là-dessus."
    return "\n".join(f"- [{r['kind']}] {r['text']}" for r in rows)


@tool(
    name="oublier",
    description="Oublie un souvenir devenu FAUX ou obsolète (symétrique de remember). À "
                "utiliser quand tu réalises qu'un fait mémorisé est erroné, périmé ou n'a "
                "plus lieu d'être (ex. une tâche annulée, une info corrigée par Tille). "
                "Supprime le souvenir le PLUS proche du sujet donné.",
    parameters={
        "type": "object",
        "properties": {"sujet": {"type": "string", "description": "Le souvenir faux/obsolète à effacer."}},
        "required": ["sujet"],
    },
)
async def oublier(sujet: str) -> str:
    from kaley.db import get_db
    db = get_db()
    rows = db.search_memory(sujet, limit=5)
    if not rows:
        return f"Rien en mémoire ne correspond à « {sujet} »."
    top = rows[0]
    db.delete_memory(top["id"])
    extra = (f" ({len(rows) - 1} autre(s) souvenir(s) proche(s) laissés — reprécise si "
             "besoin)") if len(rows) > 1 else ""
    return f"🧠 Oublié : « {top['text']} »{extra}"


@tool(
    name="chercher_historique",
    description="Cherche dans TOUT l'historique de la conversation (au-delà des "
                "messages récents) une phrase ou un sujet déjà évoqué. À utiliser "
                "quand Tille fait référence à quelque chose dit il y a longtemps "
                "(« comme je t'avais dit la semaine dernière… »).",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Mots-clés à retrouver dans le fil."},
            "limit": {"type": "integer", "description": "Nombre max de résultats (défaut 10)."},
        },
        "required": ["query"],
    },
)
async def chercher_historique(query: str, limit: int = 10) -> str:
    from kaley.db import get_db
    rows = get_db().search_messages(query, limit=limit)
    if not rows:
        return f"Rien trouvé dans l'historique pour « {query} »."
    out = []
    for r in rows:
        who = "Tille" if r["role"] == "user" else "moi"
        # Heure LOCALE (revue 16/08 bis : l'UTC brut faisait décaler de 4 h les
        # « à la même heure que ce message » du LLM).
        try:
            from datetime import datetime as _dt
            from kaley import clock
            when = _dt.fromisoformat(r["ts"]).astimezone(clock.tz()).strftime("%Y-%m-%d %H:%M")
        except Exception:  # noqa: BLE001
            when = r["ts"][:16].replace("T", " ")
        txt = " ".join(r["content"].split())
        out.append(f"{when} ({who}) : {txt[:200]}")
    return "\n".join(out)


@tool(
    name="enregistrer_preference",
    description="Mémorise une PRÉFÉRENCE de Tille sur la façon dont tu dois organiser/agir "
                "de façon autonome (tri des mails, classement, ce qu'il faut garder ou "
                "archiver, ne pas faire…). À utiliser dès que Tille exprime une règle de ce "
                "genre. Ex : « garde les mails de sécurité visibles », « classe les factures "
                "dans Finance/Factures », « n'archive jamais la banque ».",
    parameters={"type": "object", "properties": {
        "preference": {"type": "string", "description": "La règle à retenir, formulée clairement."}},
        "required": ["preference"]})
async def enregistrer_preference(preference: str) -> str:
    from kaley import preferences
    p = preferences.add(preference)
    return f"✅ Noté, je l'appliquerai : « {p} »." if p else "Préférence vide."


@tool(
    name="lister_preferences",
    description="Liste les préférences de Tille déjà enregistrées (ses règles de comportement autonome).",
    parameters={"type": "object", "properties": {}})
async def lister_preferences() -> str:
    from kaley import preferences
    t = preferences.text()
    return ("Tes préférences enregistrées :\n" + t) if t else "Aucune préférence enregistrée pour l'instant."


@tool(
    name="oublier_preference",
    description="Retire une préférence enregistrée (par mot-clé contenu dedans).",
    parameters={"type": "object", "properties": {
        "motcle": {"type": "string", "description": "Mot-clé identifiant la préférence à retirer."}},
        "required": ["motcle"]})
async def oublier_preference(motcle: str) -> str:
    from kaley import preferences
    n = preferences.remove(motcle)
    return f"🗑 {n} préférence(s) retirée(s)." if n else "Aucune préférence correspondante."
