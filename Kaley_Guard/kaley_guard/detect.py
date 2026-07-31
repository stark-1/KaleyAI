# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Détection des données sensibles — v2 « démoniaque » : règles + anti-contournement.

Deux familles, deux traitements :
- Les IDENTIFIANTS (IBAN, cartes, téléphones, emails, n° de sécu, adresses…) sont
  DÉTECTÉS PUIS MASQUÉS — même écrits en douce : séparateurs (`06.12.34.56.78`),
  minuscules, tirets, ou planqués dans un blob base64/hex (sondés et décodés).
- Les SUJETS de vie privée (santé, orientation, religion, politique, justice —
  « données sensibles » RGPD art. 9) ne sont PAS masqués (le LLM en a besoin pour
  répondre) : ils sont SIGNALÉS (`topics`) pour alerte ou blocage, pendant que le
  masquage des identifiants COUPE LE LIEN avec la personne.

Profils (`KG_PROFILE`) :
  financier  = coffre + IBAN + cartes (l'historique v1)
  standard   = + téléphones + emails + n° sécu (NIR clé 97) + sondage base64/hex
  parano     = + adresses postales FR + dates de naissance

Pur et sans I/O. Évolution prévue (spec § 3.1) : + NER français (noms, lieux,
organisations) — les motifs stricts resteront : une regex + clé bat un modèle.
"""
from __future__ import annotations

import logging

import base64
import binascii
import re
import unicodedata

PROFILES = ("financier", "standard", "parano")

# séparateurs jetés par la normalisation « chiffres » (PAS la virgule : décimales FR)
# \n et \r INCLUS (audit 26/07) : un IBAN collé depuis un PDF ou un mail est
# coupé par un retour à la ligne — il passait alors EN CLAIR, alors que le
# copier-coller d'un RIB est le cas d'usage le plus courant du produit.
log = logging.getLogger("kaley_guard.detect")


_SEP = set(" \t\n\r\f\v.·-_–—/\\()'’ ")


def canon(text: str) -> str:
    """Forme canonique d'une valeur (minuscules, accents et séparateurs ôtés) —
    sert de clé de table : « 06.12.34.56.78 » et « 0612345678 » = même pseudonyme."""
    return normalize(text)[0]


def normalize(text: str) -> tuple[str, list[int]]:
    """(texte_normalisé, index) — index[i] = position dans l'original du i-ème
    caractère normalisé, pour remonter d'un motif détecté à la valeur d'origine.
    Les séparateurs ne sont AVALÉS qu'au contact d'un chiffre (« 06.12 » → 0612)
    — entre deux mots ils deviennent UN espace, pour garder les frontières
    (« iban fr76… » ne doit pas se coller en « ibanfr76… »)."""
    out: list[str] = []
    idx: list[int] = []
    n = len(text)
    i = 0
    while i < n:
        d = unicodedata.normalize("NFKD", text[i])
        c2 = (d[0] if d else text[i]).lower()
        if c2 not in _SEP:
            out.append(c2)
            idx.append(i)
            i += 1
            continue
        j = i + 1                                   # fin de la série de séparateurs
        while j < n:
            nd = unicodedata.normalize("NFKD", text[j])
            if (nd[0] if nd else text[j]).lower() not in _SEP:
                break
            j += 1
        prev_digit = bool(out) and out[-1].isdigit()
        next_digit = j < n and text[j].isdigit()
        if not (prev_digit or next_digit):          # contexte mots : espace unique
            out.append(" ")
            idx.append(i)
        i = j
    return "".join(out), idx


def luhn_ok(digits: str) -> bool:
    ds = [int(c) for c in digits if c.isdigit()]
    if not (13 <= len(ds) <= 19):
        return False
    s, alt = 0, False
    for d in reversed(ds):
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        s += d
        alt = not alt
    return s % 10 == 0


def nir_ok(digits: str) -> bool:
    """N° de sécurité sociale FR (NIR, 15 chiffres) : clé = 97 − (n % 97)."""
    if len(digits) != 15 or not digits.isdigit() or digits[0] not in "12":
        return False
    return int(digits[13:]) == 97 - (int(digits[:13]) % 97)


# IBAN : longueur EXACTE par pays + VALIDATION mod-97 (zéro faux positif :
# « au0612345678… » ne sera jamais pris pour un IBAN australien — ça n'existe pas).
_IBAN_LEN = {"ad": 24, "at": 20, "be": 16, "bg": 22, "ch": 21, "cy": 28, "cz": 24,
             "de": 22, "dk": 18, "ee": 20, "es": 24, "fi": 18, "fr": 27, "gb": 22,
             "gr": 27, "hr": 21, "hu": 28, "ie": 22, "is": 26, "it": 27, "li": 21,
             "lt": 20, "lu": 20, "lv": 21, "mc": 27, "mt": 31, "nl": 18, "no": 15,
             "pl": 28, "pt": 25, "ro": 24, "se": 24, "si": 19, "sk": 24, "sm": 27}
_IBAN_ANCHOR = re.compile(r"[a-z]{2}\d{2}")


def iban_ok(s: str) -> bool:
    """Validation IBAN officielle : réarrangement + conversion lettres → mod 97 = 1."""
    r = s[4:] + s[:4]
    try:
        return int("".join(str(int(c, 36)) for c in r)) % 97 == 1
    except ValueError:
        return False


# ---- motifs sur texte NORMALISÉ (minuscules, chiffres décollés) -------------
_N_CARD = re.compile(r"(?<!\d)\d{13,19}(?!\d)")
_N_NIR = re.compile(r"(?<!\d)[12]\d{14}(?!\d)")
_N_TEL_FR = re.compile(r"(?<![\d+])(?:\+33|0033)[1-9]\d{8}(?!\d)|(?<![\d+])0[1-9]\d{8}(?!\d)")
_N_TEL_INTL = re.compile(r"(?<![\d+])\+\d{10,14}(?!\d)")

# ---- motifs sur texte ORIGINAL ----------------------------------------------
# email, y compris légèrement obscurci : « jean @ example . com », « (at) », « arobase »
# ⚠️ (audit 26/07) L'ancienne version « [\w.+-]+ » non ancrée était QUADRATIQUE :
# sur un long jeton sans espace (JWT, data-URI, hash), le moteur repartait de
# chaque position → 25 s pour 30 000 caractères, soit un gel du proxy. On ancre
# sur une frontière et on borne la partie locale (RFC 5321 : 64 caractères max).
_RE_EMAIL = re.compile(
    # (audit 28/07) « (dot) »/« [dot] » manquaient — alors que le README anglais
    # donne « jean (at) example (dot) com » en exemple. La documentation
    # promettait une détection que le code n'avait pas.
    r"(?<![\w.+-])[\w.+-]{1,64}\s*(?:@|\(at\)|\[at\]|\barobase\b)\s*[\w-]{1,63}"
    r"(?:\s*(?:\.|\(point\)|\[point\]|\(dot\)|\[dot\])\s*[\w-]{2,63}){1,8}",
    re.IGNORECASE)
_RE_ADDR = re.compile(
    r"\b\d{1,4}\s*(?:bis|ter)?\s*,?\s+(?:rue|avenue|av\.|boulevard|bd|chemin|all[ée]e|"
    r"impasse|place|route|quai|cours|square|lotissement|r[ée]sidence)\s+[^,\n.;:!?]{3,60}",
    re.IGNORECASE)
_RE_BIRTH = re.compile(
    r"n[ée]e?\s+le\s+(\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{2,4})", re.IGNORECASE)
# blobs candidats au sondage (contrebande encodée)
# \s* toléré À L'INTÉRIEUR du blob : le format MIME coupe tous les 64/76
# caractères — sans ça, un simple retour à la ligne contournait la sonde.
# Alphabet standard ET url-safe (RFC 4648 §5 : - et _). Un blob « pur » (sans blanc
# interne) — la sonde retire ELLE-MÊME les retours à la ligne MIME du texte avant de
# matcher (cf _probe_encoded). ⚠️ NE PAS tolérer les blancs DANS la regex : l'ancienne
# version « (car|blancs){22,} » avait un backtracking catastrophique (ReDoS, gel du
# proxy sur ~90 caractères forgés). Ce motif-ci est linéaire.
_RE_B64 = re.compile(r"[A-Za-z0-9+/_-]{24,}={0,2}")
_RE_HEX = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}){12,}(?![0-9a-fA-F])")



def _strip_all(text: str) -> tuple[str, list[int]]:
    """(texte sans AUCUN séparateur, index) — plus agressif que normalize(), qui
    conserve les frontières de mots. Réservé au COFFRE : « Mon.Mot.De.Passe » et
    « MonMotDePasse » doivent donner le même masque (audit 26/07)."""
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(text):
        d = unicodedata.normalize("NFKD", ch)
        c = (d[0] if d else ch).lower()
        if c in _SEP or c.isspace():
            continue
        out.append(c)
        idx.append(i)
    return "".join(out), idx


_RE_MIME_BREAK = re.compile(r"[ \t]*\n[ \t]*")


def _flatten_mime(text: str) -> tuple[str, list[int]]:
    """(texte sans les coupures de ligne MIME, index vers le texte d'ORIGINE).

    Pendant indexé de `re.sub(_RE_MIME_BREAK, "", text)` : `idx[i]` donne la
    position, dans `text`, du i-ème caractère conservé. Indispensable pour
    rendre au remplaceur une sous-chaîne qui EXISTE vraiment dans le texte.
    """
    out: list[str] = []
    idx: list[int] = []
    pos = 0
    for m in _RE_MIME_BREAK.finditer(text):
        for i in range(pos, m.start()):
            out.append(text[i]); idx.append(i)
        pos = m.end()
    for i in range(pos, len(text)):
        out.append(text[i]); idx.append(i)
    return "".join(out), idx


def _norm_hits(text: str) -> list[tuple[str, str]]:
    """Motifs numériques sur le texte normalisé, remontés aux valeurs d'ORIGINE."""
    norm, idx = normalize(text)
    hits: list[tuple[str, str]] = []

    def orig(a: int, b: int) -> str:
        return text[idx[a]: idx[b - 1] + 1]

    for m in _IBAN_ANCHOR.finditer(norm):
        a = m.start()
        length = _IBAN_LEN.get(norm[a:a + 2])
        if length and a + length <= len(norm):
            cand = norm[a:a + length]
            if cand.isalnum() and iban_ok(cand):
                hits.append((orig(a, a + length), "IBAN"))
    for m in _N_NIR.finditer(norm):
        if nir_ok(m.group(0)):
            hits.append((orig(*m.span()), "NIR"))
    for m in _N_CARD.finditer(norm):
        if luhn_ok(m.group(0)):
            hits.append((orig(*m.span()), "CARTE"))
    for m in _N_TEL_FR.finditer(norm):
        hits.append((orig(*m.span()), "TEL"))
    for m in _N_TEL_INTL.finditer(norm):
        hits.append((orig(*m.span()), "TEL"))
    return hits


def _probe_encoded(text: str, vault_items: list[dict]) -> list[tuple[str, str]]:
    """Sonde les blobs base64/hex : décode et re-détecte DEDANS. Si un blob cache
    une donnée sensible, c'est le BLOB ENTIER qui est masqué (kind ENCODE)."""
    # Le format MIME coupe le base64 tous les 64/76 caractères : on retire les
    # blancs AVANT de sonder (la regex, elle, reste linéaire — pas de ReDoS).
    # INDEXÉ (audit 28/07) : on renvoyait le jeton APLATI, qui n'existe pas tel
    # quel dans le texte d'origine. Le remplaceur ne le trouvait donc jamais et
    # le garde-fou `leaked` ne se déclenchait pas non plus (il testait « v est-il
    # encore là ? » alors que v n'y avait jamais été). Un RIB collé au format
    # MIME était DÉTECTÉ puis envoyé EN CLAIR, en silence, KG_FAIL=closed compris.
    # On indexe donc l'aplatissement, comme normalize(), pour remonter à la
    # sous-chaîne RÉELLE — celle que le remplaceur saura trouver.
    text_flat, _fidx = _flatten_mime(text)

    def _orig_span(a: int, b: int) -> str:
        """Sous-chaîne d'ORIGINE (retours à la ligne compris) pour [a, b) aplati."""
        return text[_fidx[a]: _fidx[b - 1] + 1]
    hits: list[tuple[str, str]] = []
    def _suspect(s: str) -> bool:
        return bool(_norm_hits(s) or _RE_EMAIL.search(s)
                    or any(i.get("value") and i["value"] in s for i in vault_items))

    def _b64any(s: str) -> bytes:
        """Décode base64 standard OU url-safe (RFC 4648 §5)."""
        pad = "=" * (-len(s) % 4)
        try:
            return base64.b64decode(s + pad)
        except Exception:  # noqa: BLE001
            return base64.urlsafe_b64decode(s + pad)

    for kind, rx, dec in (("b64", _RE_B64, _b64any),
                          ("hex", _RE_HEX, bytes.fromhex)):
        seen: set[str] = set()   # par sonde : un blob hex ressemble aussi à du base64
        for m in rx.finditer(text_flat):
            tok = m.group(0)                       # jeton APLATI : sert à décoder
            tok_orig = _orig_span(m.start(), m.end())   # ce qui est VRAIMENT dans le texte
            # Limite RELEVÉE (audit 26/07 : > 10 000 caractères passait sans
            # contrôle — il suffisait de rallonger le blob).
            if tok in seen:
                continue
            # Borne de TRAVAIL (audit 27/07) : 2 Mo de base64 = plusieurs secondes
            # de CPU offertes à l'appelant. 64 ko couvre tous les usages légitimes
            # (un RIB, une capture) ; au-delà on écarte EN LE DISANT.
            if len(tok) > 65_536:
                log.warning("blob encodé de %d car. écarté de la sonde (> 64 ko).", len(tok))
                continue
            seen.add(tok)
            # (audit 28/07 — agents) l'ancien correctif MIME (aplatir au décodage)
            # vivait encore ici sous le nouveau (aplatir AVANT le match) : no-op,
            # le jeton ne peut plus contenir de blanc. Retiré.
            try:
                decoded = dec(tok).decode("utf-8")
            except (ValueError, binascii.Error, UnicodeDecodeError):
                continue
            if _suspect(decoded):
                hits.append((tok_orig, "ENCODE")); continue
            # DOUBLE ENCODAGE (audit 26/07) : on re-sonde une fois le contenu décodé.
            inner = "".join(decoded.split())
            if len(inner) >= 24:
                try:
                    if _suspect(dec(inner).decode("utf-8")):
                        hits.append((tok_orig, "ENCODE"))
                except (ValueError, binascii.Error, UnicodeDecodeError):
                    pass
    return hits


def detect(text: str, vault_items: list[dict], profile: str = "standard",
           protected_out: set | None = None) -> list[tuple[str, str]]:
    """Renvoie [(valeur_sensible_d_origine, KIND)] trouvées dans `text`."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(val: str, kind: str) -> None:
        val = val.strip()
        if len(val) >= 3 and val not in seen:
            seen.add(val)
            found.append((val, kind))

    # 1) le coffre — TOUJOURS, quel que soit le profil (c'est le cœur).
    #    Correspondance EXACTE **puis** CANONIQUE (audit 26/07 : « MonSecret »
    #    était masqué mais pas « monsecret » ni « Mon.Secret » — or le coffre
    #    est présenté comme le chemin de garantie).
    _norm_txt, _idx = normalize(text)
    # (audit 27/07) _strip_all(text) ne dépend PAS de l'entrée du coffre : le
    # recalculer à chaque entrée rendait detect() linéaire en (taille du coffre ×
    # taille du texte) — 525 ms pour 100 entrées et 18 ko. Calculé à la demande,
    # une seule fois.
    _st_cache: list = [None]
    for i in vault_items:
        v = i.get("value")
        if not v:
            continue
        kind = i.get("kind") or "SECRET"
        if v in text:
            add(v, kind)
            if protected_out is not None:
                protected_out.add(v)
            continue
        cv = canon(v)
        if cv and len(cv) >= 4:
            start = _norm_txt.find(cv)
            while start != -1:
                a, b = _idx[start], _idx[start + len(cv) - 1] + 1
                add(text[a:b], kind)      # la forme RÉELLEMENT écrite est masquée
                if protected_out is not None:
                    protected_out.add(text[a:b])
                start = _norm_txt.find(cv, start + 1)
        # passe ULTRA-canonique : séparateurs semés dans la valeur
        sv, _ = _strip_all(v)
        if sv and len(sv) >= 6:
            if _st_cache[0] is None:      # calculé UNE fois pour tout le coffre
                _st_cache[0] = _strip_all(text)
            st_txt, st_idx = _st_cache[0]
            start = st_txt.find(sv)
            while start != -1:
                a, b = st_idx[start], st_idx[start + len(sv) - 1] + 1
                add(text[a:b], kind)
                if protected_out is not None:
                    protected_out.add(text[a:b])
                start = st_txt.find(sv, start + 1)

    # 2) motifs financiers (tous profils) + identifiants (standard/parano)
    for val, kind in _norm_hits(text):
        if kind in ("IBAN", "CARTE") or profile in ("standard", "parano"):
            add(val, kind)

    if profile in ("standard", "parano"):
        for m in _RE_EMAIL.finditer(text):
            add(m.group(0), "EMAIL")
        for val, kind in _probe_encoded(text, vault_items):
            add(val, kind)

    if profile == "parano":
        for m in _RE_ADDR.finditer(text):
            add(m.group(0).rstrip(), "ADRESSE")
        for m in _RE_BIRTH.finditer(text):
            add(m.group(1), "NAISSANCE")
    return found


def dedup_longest(hits: list[tuple[str, str]],
                  protected: set | None = None) -> list[tuple[str, str]]:
    """Les plus longues d'abord ; jette toute valeur incluse dans une plus
    longue déjà retenue (ex. un bout d'IBAN détecté aussi comme « carte »).

    ⚠️ EXCEPTION COFFRE : une valeur du COFFRE n'est JAMAIS jetée. Sinon un code
    court (« 1234 ») disparaissait dès qu'il apparaissait aussi dans une valeur
    plus longue détectée ailleurs — et repartait EN CLAIR là où il comptait.

    `protected` = valeurs issues du coffre, transmises par detect(protected_out=).
    ⚠️ On ne se fie PAS au nom du type (audit 27/07) : le coffre accepte n'importe
    quel `kind` (« MDP », « CODE », « IBAN »…), donc tester kind == "SECRET" ne
    protégeait qu'une entrée sur N. L'origine est la seule information fiable."""
    protected = protected or set()
    hits = sorted(hits, key=lambda x: len(x[0]), reverse=True)
    kept: list[tuple[str, str]] = []
    for val, kind in hits:
        if val in protected or kind == "SECRET" or not any(val in k for k, _ in kept):
            if (val, kind) not in kept:
                kept.append((val, kind))
    return kept


# ---- sujets de vie privée (RGPD art. 9) — signalés, PAS masqués -------------
_TOPICS: dict[str, tuple[str, ...]] = {
    "sante": ("cancer", "seropositif", "vih", "sida", "depression", "depressif",
              "bipolaire", "schizophren", "diabet", "chimio", "ordonnance",
              "psychiatre", "psycholog", "hospitalis", "handicap", "ivg",
              "antidepresseur", "anxiolytique", "neuroleptique", "insuline",
              "chimiotherapie", "radiotherapie", "dialyse", "arret maladie",
              "avortement", "grossesse", "maladie", "traitement medical"),
    "orientation": ("homosexuel", "lesbien", "bisexuel", "transgenre", "asexuel",
                    # formulations courantes (audit 26/07 : 2/4 seulement avant)
                    "je suis gay", "suis gay", "je suis trans", "suis trans",
                    "je suis queer", "non binaire", "mon orientation sexuelle",
                    "coming out", "homophobe"),
    "religion": ("musulman", "chretien", "catholique", "juif", "juive", "bouddhiste",
                 "athee", "mosquee", "eglise", "synagogue", "coran", "bible",
                 "pratiquant", "ramadan", "kippa", "voile", "bapteme"),
    "politique": ("syndicat", "syndique", "vote pour", "parti politique", "greve",
                  "militant",
                  # audit 26/07 : 1/7 avant — le vocabulaire réel manquait
                  "je vote", "opinions politiques", "opinion politique",
                  "parti socialiste", "melenchon", "rassemblement national",
                  "de gauche", "de droite", "extreme droite", "extreme gauche",
                  "manifestation", "engagement politique", "adherent"),
    "justice": ("casier judiciaire", "condamne", "garde a vue", "mise en examen",
                "incarcere", "detention provisoire", "plainte contre",
                # audit 26/07 : 3/7 avant
                "mon proces", "au tribunal", "correctionnelle", "prud",
                "mon avocat", "avocat de la defense", "consulter un avocat",
                "en prison", "porte plainte", "porter plainte", "juge d",
                "sursis", "amende penale", "comparution"),
}


def _light(text: str) -> str:
    d = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in d if not unicodedata.combining(c))


def detect_topics(text: str) -> list[str]:
    """Catégories RGPD art. 9 évoquées dans `text` (insensible casse/accents)."""
    lt = _light(text)
    out = []
    for topic, words in _TOPICS.items():
        if any(re.search(rf"\b{re.escape(w)}", lt) for w in words):
            out.append(topic)
    return sorted(out)
