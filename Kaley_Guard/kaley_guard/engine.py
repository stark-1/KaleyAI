# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Le cœur : masquer avant le cloud, démasquer en local au retour.

Round-trip garanti par pseudonymes robustes (`[[KIND_n]]`) que le LLM recopie
tels quels ; si le LLM en paraphrase un, il reste un pseudonyme (aucune fuite,
fonctionnalité dégradée seulement — fallback prévu par la spec § 5.2).
"""
from __future__ import annotations

from kaley_guard.config import GuardConfig
from kaley_guard.detect import dedup_longest, detect, detect_topics
from kaley_guard.mapping import EncryptedMapping, MappingUnreadable
from kaley_guard.vault import Vault, VaultUnreadable

import logging
log = logging.getLogger("kaley_guard.engine")


def _texts_of(content) -> list[str]:
    """Extrait les textes d'un contenu de message OpenAI (str OU liste de parts
    multimodales [{type: text, text: …}, {type: image_url, …}])."""
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [p.get("text") or "" for p in content
                if isinstance(p, dict) and p.get("type") == "text"]
    return []


def _replace_content(content, real_to_ph: dict[str, str]):
    """Applique les remplacements sur un contenu (str ou parts multimodales)."""
    def rep(text: str) -> str:
        for val, ph in real_to_ph.items():
            if val in text:
                text = text.replace(val, ph)
        return text

    if isinstance(content, str):
        return rep(content)
    if isinstance(content, list):
        out = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text" and p.get("text"):
                p = {**p, "text": rep(p["text"])}
            out.append(p)
        return out
    return content


class MaskingIncomplete(RuntimeError):
    """Une valeur détectée n'a pas pu être masquée — ne PAS envoyer."""


class GuardEngine:
    def __init__(self, cfg: GuardConfig | None = None):
        self.cfg = cfg or GuardConfig()
        if not self.cfg.vault_enabled:
            from kaley_guard.vault import NullVault
            self.vault = NullVault()          # détection automatique seule (KG_VAULT=0)
        elif self.cfg.ephemeral:
            from kaley_guard.vault import MemoryVault
            self.vault = MemoryVault()        # coffre de session, rien au repos
        else:
            self.vault = Vault(self.cfg.vault_path, self.cfg.key_path, self.cfg.key_hex)
            try:
                self.vault.migrate_if_clear()     # coffre v1 en clair → chiffré, une fois
            except VaultUnreadable:
                # (audit 27/07) La migration LIT le coffre : sur un fichier abîmé,
                # elle levait DEPUIS le constructeur — donc AVANT toute décision
                # de politique, court-circuitant KG_FAIL=open. On laisse passer :
                # _preflight() tranchera selon KG_FAIL au premier masquage.
                log.error("coffre illisible à l'ouverture — la politique KG_FAIL "
                          "sera appliquée au premier masquage.")
        if self.cfg.ephemeral:
            from kaley_guard.mapping import MemoryMapping
            self.mapping = MemoryMapping()    # table en RAM (KG_EPHEMERAL=1)
        else:
            self.mapping = EncryptedMapping(self.cfg.key_path, self.cfg.map_path,
                                            self.cfg.ttl_days, self.cfg.key_hex)

    def _preflight(self) -> None:
        """Vérifie que coffre ET table sont lisibles AVANT de masquer."""
        self.vault.items()
        self.mapping.table()

    # ---- aller : masquer ----------------------------------------------------

    def mask_messages(self, messages: list[dict]) -> tuple[list[dict], dict[str, str]]:
        """Retourne (messages_masqués, {pseudonyme: valeur} utilisés cette fois).
        No-op (original + {}) si rien de sensible. Ne mute pas l'original.

        Coffre/table indéchiffrables : on N'ENVOIE PAS en silence (audit 26/07).
        KG_FAIL=closed (défaut) → exception, rien ne part ; KG_FAIL=open →
        dégradation explicitement journalisée."""
        if not messages:
            return messages, {}
        try:
            self._preflight()
        except (VaultUnreadable, MappingUnreadable) as exc:
            if self.cfg.fail_closed:
                raise
            # KG_FAIL=open : l'utilisateur a demandé la DISPONIBILITÉ. Se contenter
            # de journaliser ne suffisait pas — les appels suivants (vault.items(),
            # mapping.assign()) relevaient la même exception, et la requête échouait
            # quand même : l'inverse exact de ce qui était demandé, et de ce que le
            # log annonçait (audit 27/07). On bascule sur des substituts EN RAM
            # pour la suite de la session : le masquage par règles continue de
            # fonctionner, seuls le coffre et les pseudonymes stables sont perdus.
            log.error("Guard dégradé (%s) — KG_FAIL=open : coffre/table illisibles "
                      "remplacés en RAM (masquage par règles conservé, pseudonymes "
                      "NON stables pour cette session).", exc)
            from kaley_guard.mapping import MemoryMapping
            from kaley_guard.vault import MemoryVault
            self.vault = MemoryVault()
            self.mapping = MemoryMapping()

        blob = "\n".join(t for m in messages for t in _texts_of(m.get("content")))
        vault_hits: set[str] = set()          # valeurs issues du COFFRE (toutes catégories)
        hits = detect(blob, self.vault.items(), self.cfg.profile, protected_out=vault_hits)
        # Couche NER (entités personnes/lieux/orgs) — optionnelle, dégradation
        # propre : si spaCy/modèle absents, detect_ner renvoie [] et rien ne change.
        if self.cfg.ner != "off":
            from kaley_guard.detect_ner import detect_ner
            hits = hits + detect_ner(blob)
        # Palier 3 — tampon LLM LOCAL (PII contextuelle : codes, secrets dictés,
        # montants…) — optionnel, best-effort, valeurs validées VERBATIM.
        # Enveloppé : une couche opt-in ne doit JAMAIS casser le masquage règles.
        if self.cfg.llm == "on":
            try:
                from kaley_guard.detect_llm import detect_llm
                hits = hits + detect_llm(blob)
            except Exception:  # noqa: BLE001
                pass
        hits = dedup_longest(hits, protected=vault_hits)
        if not hits:
            return messages, {}

        # pseudonymes STABLES via la table chiffrée ; plus longues d'abord.
        # Deux graphies d'une même donnée → même pseudonyme ; la restitution
        # rend la PREMIÈRE graphie rencontrée (setdefault).
        real_to_ph = {val: self.mapping.assign(val, kind) for val, kind in hits}
        used: dict[str, str] = {}
        for val, ph in real_to_ph.items():
            used.setdefault(ph, val)

        masked = []
        for m in messages:
            c = m.get("content")
            nc = _replace_content(c, real_to_ph) if c else c
            masked.append({**m, "content": nc} if nc is not c else m)

        # 🔒 GARDE-FOU (audit 26/07) : la détection tourne sur les messages
        # JOINTS, le remplacement message par message. Une valeur à cheval sur
        # deux messages est donc détectée mais IRREMPLAÇABLE — elle repartait en
        # clair, en deux moitiés. On vérifie que plus aucune valeur détectée ne
        # subsiste dans le résultat ; sinon on applique la politique KG_FAIL.
        # On re-joint EXACTEMENT comme la détection : une valeur à cheval
        # n'apparaît dans aucun message isolé, mais bien dans le texte joint.
        blob_after = "\n".join(t for mm in masked for t in _texts_of(mm.get("content")))
        leaked = [v for v in real_to_ph if v in blob_after]
        # (audit 28/07) « v est-il ENCORE là ? » ne voit RIEN quand v n'y a
        # jamais été : une valeur détectée sous une forme qui n'existe pas
        # verbatim dans le texte (jeton base64 aplati d'un blob MIME) glissait
        # entre les mailles — non remplacée, non signalée, envoyée en clair,
        # KG_FAIL=closed compris. C'est le 3e filet de ce module à tester
        # l'endroit rassurant plutôt que l'endroit qui échoue. On vérifie donc
        # aussi l'ANTÉCÉDENT : toute valeur détectée doit avoir été PRÉSENTE
        # avant masquage, sinon le remplacement était impossible par nature.
        fantomes = [v for v in real_to_ph if v not in blob and v not in blob_after]
        if fantomes:
            m2 = (f"{len(fantomes)} valeur(s) détectée(s) sous une forme absente du "
                  "texte d'origine : remplacement IMPOSSIBLE (détecteur et texte "
                  "désaccordés). La donnée partirait EN CLAIR.")
            if self.cfg.fail_closed:
                raise MaskingIncomplete(m2)
            log.error("%s KG_FAIL=open : envoi malgré tout.", m2)
        if leaked:
            msg = (f"{len(leaked)} valeur(s) sensible(s) détectée(s) mais non "
                   "remplaçable(s) (valeur à cheval sur deux messages).")
            if self.cfg.fail_closed:
                raise MaskingIncomplete(msg)
            log.error("%s KG_FAIL=open : envoi malgré tout.", msg)
        return masked, used

    # ---- retour : démasquer -------------------------------------------------

    def unmask_text(self, text: str, extra: dict[str, str] | None = None) -> str:
        """Restitue les vraies valeurs des pseudonymes émis POUR CET APPEL.

        ⚠️ SÉCURITÉ (audit 2026-07-26) : on n'utilise JAMAIS la table persistée
        complète. Sinon il suffisait de faire écrire « [[IBAN_1]] » au modèle
        pour récupérer la valeur d'une AUTRE conversation — le chiffrement au
        repos était court-circuité par l'API elle-même. `extra` = les seuls
        pseudonymes que CETTE requête a produits."""
        if not text or "[[" not in text:
            return text or ""
        table = dict(extra or {})
        for ph, real in table.items():
            if ph in text:
                text = text.replace(ph, real)
        return text

    def unmask_completion(self, data: dict, extra: dict[str, str] | None = None) -> None:
        """Démasque une réponse OpenAI chat/completions EN PLACE
        (message.content + arguments des tool_calls de chaque choix)."""
        for ch in data.get("choices") or []:
            msg = ch.get("message") or ch.get("delta") or {}
            if isinstance(msg.get("content"), str):
                msg["content"] = self.unmask_text(msg["content"], extra)
            for tc in msg.get("tool_calls") or []:
                fn = (tc or {}).get("function") or {}
                if isinstance(fn.get("arguments"), str):
                    fn["arguments"] = self.unmask_text(fn["arguments"], extra)

    def mask_text(self, text: str) -> tuple[str, dict[str, str]]:
        """Masque un texte NU (ex. champ `input` d'embeddings)."""
        if not text:
            return text or "", {}
        m, used = self.mask_messages([{"role": "user", "content": text}])
        return m[0]["content"], used

    # ---- images (OCR local) : screener/caviarder AVANT le cloud ------------

    def screen_images(self, messages: list[dict], policy: str = "redact") -> tuple[list[dict], dict]:
        """Screene EN LOCAL les images `image_url` (data: base64) des messages :
        OCR → détection → caviardage (rectangles noirs) ou blocage. Renvoie
        (messages, stats). No-op si OCR indisponible (stats['ocr']=False).
        policy : redact | block | off."""
        import base64
        import re
        stats = {"images": 0, "screened": 0, "redacted": 0, "blocked": False, "ocr": False}
        if policy == "off" or not messages:
            return messages, stats
        from kaley_guard import ocr
        if not ocr.available():
            return messages, stats           # sans OCR : images non screenées (honnête)
        stats["ocr"] = True
        rx = re.compile(r"^data:(image/[\w.+-]+);base64,(.+)$", re.DOTALL)
        vitems = self.vault.items()
        use_ner = self.cfg.ner != "off"
        out = []
        for m in messages:
            c = m.get("content")
            if not isinstance(c, list):
                out.append(m)
                continue
            parts = []
            for p in c:
                if not (isinstance(p, dict) and p.get("type") == "image_url"):
                    parts.append(p)
                    continue
                url = ((p.get("image_url") or {}).get("url")) or ""
                mo = rx.match(url.strip())
                if not mo:
                    parts.append(p)              # URL distante : pas screenable en local
                    continue
                stats["images"] += 1
                try:
                    raw = base64.b64decode(mo.group(2))
                except Exception:  # noqa: BLE001
                    parts.append(p)
                    continue
                res = ocr.screen(raw, vitems, self.cfg.profile, use_ner)
                stats["screened"] += 1
                if not res["sensitive"]:
                    parts.append(p)
                    continue
                if policy == "block":
                    stats["blocked"] = True
                    parts.append(p)              # laissé (l'appelant refusera la requête)
                    continue
                red = ocr.redact(raw, [v for v, _ in res["findings"]])
                # (audit 26/07) ocr.redact() renvoie l'image D'ORIGINE en cas
                # d'échec : la compter comme caviardée envoyait le RIB intact
                # avec l'en-tête « images-redacted=1 ». On compare les octets.
                if red == raw:
                    stats["blocked"] = True          # échec → on bloque, pas on ment
                    stats.setdefault("redact_failed", 0)
                    stats["redact_failed"] += 1
                    parts.append(p)
                    continue
                stats["redacted"] += 1
                nurl = f"data:{mo.group(1)};base64," + base64.b64encode(red).decode()
                np = {**p, "image_url": {**(p.get("image_url") or {}), "url": nurl}}
                parts.append(np)
            out.append({**m, "content": parts})
        return out, stats

    # ---- sujets de vie privée (RGPD art. 9) — signalés, PAS masqués ---------

    def topics_of(self, messages: list[dict]) -> list[str]:
        """Catégories sensibles évoquées (sante, religion…) — pour alerte/blocage.
        Le masquage des identifiants coupe le lien identité↔contenu ; ceci
        signale que le CONTENU lui-même est de la vie privée."""
        blob = "\n".join(t for m in (messages or []) for t in _texts_of(m.get("content")))
        return detect_topics(blob)

    # ---- garde-fou sortant --------------------------------------------------

    def contains_vault(self, text: str) -> list[str]:
        """Labels des valeurs du coffre présentes dans `text` (jamais les valeurs)."""
        return self.vault.labels_in(text)
