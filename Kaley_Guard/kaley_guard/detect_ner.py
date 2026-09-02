# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Détection d'ENTITÉS par NER français (spaCy) — la couche « intelligente ».

Les règles (detect.py) attrapent les IDENTIFIANTS (IBAN, tél…) ; le NER attrape
les ENTITÉS de contexte que la regex ne peut pas voir : **personnes, lieux,
organisations**. « mon banquier Marc Dupont à la Boursorama » → Marc Dupont
(PERSONNE), Boursorama (ORG).

OPTIONNEL et à DÉGRADATION PROPRE : si spaCy ou le modèle FR sont absents, ce
module renvoie [] — le cœur (règles) tourne exactement comme avant. Le modèle
n'est chargé qu'une fois, paresseusement.

Piège n°1 (ne PAS casser la phrase) : spaCy sur-attrape parfois un verbe en tête
(« Rappelle Sophie »). On DÉCOUPE l'entité pour ne garder que son noyau nominal
(on jette verbes/déterminants/prépositions en tête et en queue) → seul « Sophie »
est masqué, « Rappelle » reste. La fonctionnalité est préservée.

Modèle : `fr_core_news_md` (léger, CPU). `md` = meilleure précision si le matériel
suit (KG_NER_MODEL). Longueur bornée (perf). Env : KG_NER=off|on|auto (défaut off (opt-in KG_NER=on)).
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger("kaley_guard.ner")

_NLP = None
_STATE: str | None = None          # None=pas tenté, "ok", "absent"
_MAX = 20_000                      # borne de texte passée au NER (perf)

# Étiquettes spaCy FR → kinds Kaley_Guard (pseudonymes [[PERSONNE_1]]…)
_LABEL_KIND = {"PER": "PERSONNE", "LOC": "LIEU", "GPE": "LIEU", "ORG": "ORG"}

# POS jetés en tête/queue d'entité (tout ce qui n'est pas le noyau d'un nom propre)
_TRIM_POS = {"VERB", "AUX", "DET", "ADP", "PRON", "PUNCT", "SCONJ", "CCONJ",
             "ADV", "INTJ", "NUM", "SYM", "X", "SPACE", "PART", "CONJ"}

# Verbes impératifs/fréquents mé-étiquetés en nom propre quand ils ouvrent une phrase
# (« Vire 500€ », « Rappelle Marc »). Jamais masqués : un verbe n'est pas une identité.
_VERB_STOP = {
    "rappelle", "rappeler", "appelle", "appeler", "vire", "virer", "previens",
    "prevenir", "envoie", "envoyer", "ecris", "ecrire", "contacte", "contacter",
    "reserve", "reserver", "annule", "annuler", "confirme", "confirmer", "demande",
    "demander", "dis", "dire", "relance", "relancer", "paie", "paye", "payer",
    "ajoute", "ajouter", "note", "noter", "cherche", "chercher", "trouve", "trouver",
    "prepare", "preparer", "prends", "prendre", "mets", "mettre", "fais", "faire",
    "verifie", "verifier", "planifie", "organise", "reponds", "repondre", "transfere",
    "transferer", "bloque", "deplace", "valide", "signe", "imprime", "telephone",
    "commande", "achete", "reserve", "invite", "programme", "lance", "ouvre", "ferme",
}


def _model_name() -> str:
    # md = bien meilleure précision POS/NER que sm (le sm mé-tague les majuscules :
    # verbe initial pris pour un nom propre). md tient sur CPU. sm = repli via KG_NER_MODEL.
    return os.environ.get("KG_NER_MODEL", "").strip() or "fr_core_news_md"


def _load():
    """Charge spaCy FR une seule fois. None si indisponible (dégradation propre)."""
    global _NLP, _STATE
    if _STATE is None:
        try:
            import spacy
            # NE PAS désactiver morphologizer/attribute_ruler : ils fournissent le
            # POS, indispensable au découpage de l'entité (jeter le verbe en tête).
            _NLP = spacy.load(_model_name(), disable=["lemmatizer", "parser"])
            _STATE = "ok"
            log.info("NER français chargé (%s)", _model_name())
        except Exception as exc:  # noqa: BLE001 — spaCy/modèle absent = dégradation propre
            _STATE = "absent"
            log.info("NER indisponible (%s) — détection par règles seule", type(exc).__name__)
    return _NLP if _STATE == "ok" else None


def available() -> bool:
    return _load() is not None


def _trim(ent) -> str | None:
    """Réduit l'entité à son noyau nominal : jette les tokens non-nominaux en tête
    ET en queue (verbe « Rappelle », déterminant « la », préposition finale…)."""
    toks = [t for t in ent]
    while toks and toks[0].pos_ in _TRIM_POS:
        toks.pop(0)
    while toks and toks[-1].pos_ in _TRIM_POS:
        toks.pop()
    if not toks:
        return None
    span = ent.doc[toks[0].i: toks[-1].i + 1]
    return span.text


def detect_ner(text: str) -> list[tuple[str, str]]:
    """[(entité, KIND)] pour les personnes/lieux/organisations de `text`.
    [] si NER indisponible ou texte vide."""
    nlp = _load()
    if nlp is None or not text:
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    try:
        doc = nlp(text[:_MAX])
    except Exception as exc:  # noqa: BLE001 — un souci NER ne doit jamais bloquer
        log.warning("NER a échoué (%s) — ignoré", type(exc).__name__)
        return []
    for ent in doc.ents:
        kind = _LABEL_KIND.get(ent.label_)
        if not kind:
            continue
        val = _trim(ent)
        if not val:
            continue
        val = val.strip(" \t'’\"-.,;:")
        # verbe mé-étiqueté en tête de phrase (« Vire », « Rappelle ») → jamais masqué
        light = _light(val)
        if light in _VERB_STOP:
            continue
        # noyau valide : ≥2 caractères, au moins une lettre, une majuscule (nom propre)
        if len(val) >= 2 and any(c.isalpha() for c in val) and any(c.isupper() for c in val) \
                and val not in seen:
            seen.add(val)
            out.append((val, kind))
    return out


def _light(text: str) -> str:
    import unicodedata
    d = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in d if not unicodedata.combining(c))
