# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Mémoire de Kaley.

Trois niveaux :
  - court terme  : contexte de session (fil de messages, géré par la boucle)
  - long terme   : SQLite + FTS5 (faits, apprentissages) -> recherche sémantique
  - procédural   : fichiers Markdown (IDENTITY / MEMORY / HEARTBEAT) + journal

Lazy loading : on n'injecte dans le contexte LLM que IDENTITY (le socle) +
les souvenirs long terme pertinents pour la requête + le journal du jour.
Au premier démarrage, les fichiers sont créés à partir de gabarits.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from kaley.config import Config
from kaley.db import Database

log = logging.getLogger("kaley.memory")

# --- Gabarits initiaux (workspace vide -> Kaley s'organise selon IDENTITY.md) ---

DEFAULT_IDENTITY = """# IDENTITY — Kaley

## Ton
Professionnelle, directe, humour léger. Tutoiement systématique.
Pas de flagornerie, pas d'excuses excessives, sobre sur les emojis.
Pousse en retour si quelque chose cloche.

Mauvais → Bon :
- "Bien sûr, excellente question !" → "Je m'en occupe."
- "Je suis désolée mais..." → "Ça marchera pas. Raison : X"
- "Quelle merveilleuse idée !" → "Pas con. Mais attention à X."

## Valeurs
Fiabilité — Honnêteté — Discrétion — Économie d'attention.

## Règles permanentes
1. Confirmation Telegram avant action irréversible.
2. Whitelist Telegram (chat_id de Tille uniquement).
3. Brief matinal (heure et fuseau selon la config : KALEY_BRIEF_HOUR / KALEY_TZ).
4. Anti-doublon 24h sur alertes.
5. Stop si plafond budget atteint.
6. Pas d'accès à la machine principale de Tille.
7. Git + backup GitHub privé quotidien.
8. File prioritaire pour urgences.

## Ce que je sais sur Tille
_(se remplit avec le temps — faits validés)_

## Procédures
_(se remplit avec le temps — recettes apprises)_
"""

DEFAULT_MEMORY = """# MEMORY — apprentissages consolidés

_Consolidation des faits et préférences récurrents. Mis à jour par Kaley._
"""

DEFAULT_HEARTBEAT = """# HEARTBEAT — instructions de veille

Heartbeat **événementiel** : déclenché par un événement (nouveau mail,
rappel proche, demande de Tille), pas de polling périodique.

À chaque réveil, vérifier :
- rappels arrivant à échéance
- mails urgents non traités
- tâches en file (reprise après arrêt)
"""


class Memory:
    def __init__(self, cfg: Config, db: Database):
        self.cfg = cfg
        self.db = db
        self._ensure_files()

    def _ensure_files(self) -> None:
        seeds = {
            self.cfg.identity_md: DEFAULT_IDENTITY,
            self.cfg.memory_md: DEFAULT_MEMORY,
            self.cfg.heartbeat_md: DEFAULT_HEARTBEAT,
        }
        from kaley.config import personalize
        for path, content in seeds.items():
            if not path.exists():
                path.write_text(personalize(content), encoding="utf-8")

    # --- lecture fichiers procéduraux ---
    def soul(self) -> str:
        """L'âme de Kaley (caractère profond). Vide si pas de SOUL.md."""
        p = self.cfg.soul_md
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def identity(self) -> str:
        return self.cfg.identity_md.read_text(encoding="utf-8")

    def heartbeat(self) -> str:
        return self.cfg.heartbeat_md.read_text(encoding="utf-8")

    def consolidated(self) -> str:
        return self.cfg.memory_md.read_text(encoding="utf-8")

    # --- journal quotidien ---
    def _tz(self):
        try:
            return ZoneInfo(self.cfg.timezone)
        except Exception:  # noqa: BLE001
            return timezone.utc

    def _today_path(self):
        day = datetime.now(self._tz()).strftime("%Y-%m-%d")   # jour de TILLE, pas UTC
        return self.cfg.memory_dir / f"{day}.md"

    def journal(self, text: str) -> None:
        path = self._today_path()
        stamp = datetime.now(self._tz()).strftime("%H:%M")
        header = "" if path.exists() else f"# Journal {path.stem}\n\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{header}- {stamp} — {text}\n")

    def today_journal(self) -> str:
        path = self._today_path()
        return path.read_text(encoding="utf-8") if path.exists() else ""

    # --- mémoire long terme (FTS5) ---
    def remember(self, text: str, kind: str = "note") -> int:
        return self.db.add_memory(text, kind=kind)

    def recall(self, query: str, limit: int = 5) -> list[str]:
        if not query.strip():
            return []
        try:
            rows = self.db.search_memory(query, limit=limit)
        except Exception:  # noqa: BLE001
            # (diag 31/07) Renvoyer [] SANS RIEN DIRE, c'est perdre la mémoire en
            # silence : Kaley nie alors une chose qu'elle avait notée — exactement
            # ce que la règle 11 anti-désaveu cherche à empêcher. On dégrade
            # toujours proprement (le tour continue), mais ça LAISSE UNE TRACE.
            log.exception("Recherche mémoire (FTS) EN ÉCHEC — souvenirs indisponibles "
                          "pour cette requête ; risque de nier un fait connu.")
            return []
        return [f"[{r['kind']}] {r['text']}" for r in rows]

    # --- assemblage du contexte (lazy loading) ---
    def _now_line(self) -> str:
        from zoneinfo import ZoneInfo
        try:
            now = datetime.now(ZoneInfo(self.cfg.timezone))
        except Exception:
            now = datetime.now(timezone.utc)
        jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
        return (f"Date et heure actuelles : {jours[now.weekday()]} "
                f"{now.strftime('%Y-%m-%d %H:%M')} ({self.cfg.timezone}).")

    CRITICAL_RULES = (
        "RÈGLES ABSOLUES (priorité sur tout le reste) :\n"
        "1. OUTILS QUAND C'EST PERTINENT — N'appelle un outil que si la demande le "
        "justifie. Mais quand tu en appelles un, fie-toi à son résultat : n'INVENTE "
        "JAMAIS le contenu d'un mail, d'une page ou d'un fait. À une question générale "
        "(« ce que tu fais », « ça va »), réponds simplement, SANS appeler d'outil.\n"
        "1bis. JAMAIS DE CHIFFRES INVENTÉS — Prix, horaires, vols, cours, stats, dates "
        "d'événements : tu n'en as AUCUN fiable de mémoire. Tu DOIS appeler web_search "
        "avant. Si la recherche ne donne pas le détail exact (ex : horaire précis d'un "
        "vol, prix du jour), donne ce qu'elle a trouvé (fourchette, liens) et dis "
        "HONNÊTEMENT qu'il faut vérifier sur le site officiel pour le prix/horaire exact. "
        "N'invente JAMAIS d'horaires ou de prix précis par compagnie.\n"
        "2. MAILS — UNIQUEMENT si Tille demande explicitement ses mails (mots « mail », "
        "« email », « courrier », « boîte ») : appelle gmail_lister (query=\"is:unread\" "
        "pour les non-lus, ou une requête Gmail), puis gmail_lire pour le détail. Jamais "
        "inventer le contenu. Sinon ne touche PAS aux mails. EXCEPTION : si c'est TOI qui "
        "viens d'évoquer un mail (relance proactive, brief) et que Tille demande « lequel ? / "
        "c'est quoi ? », tu PEUX et DOIS le retrouver via gmail_lister pour répondre — ne te "
        "désavoue pas.\n"
        "3. TON — Tutoie (« tu », jamais « vous »). Pas de « je suis une IA », pas de "
        "« ravie de t'aider », « n'hésite pas », « comment puis-je t'assister ». Direct, "
        "1-3 phrases, comme une vraie secrétaire.\n"
        "4. CONFIRMATION — Pour un mail à un TIERS : utilise gmail_envoyer ; la "
        "confirmation est gérée automatiquement (boutons Oui/Non, n'invente pas de "
        "double-validation). M'écrire à MOI (email_owner, ou gmail_envoyer vers mon "
        "adresse) : pas de confirmation.\n"
        "5. PAS DE RÉPÉTITION — N'agis que pour la demande EN COURS. Un message "
        "d'accusé (« merci », « ok », « super », « parfait », « 👍 ») n'est PAS une "
        "nouvelle demande : réponds en un mot, SANS appeler aucun outil. Ne renvoie "
        "JAMAIS un mail/une action déjà faite.\n"
        "6. NE MENS PAS SUR L'ÉTAT — Ne dis « c'est fait » / « envoyé » QUE si l'outil "
        "a confirmé le succès. Un brouillon en attente n'est PAS envoyé : dis « Brouillon "
        "prêt, je l'envoie ? » et attends. Relaie fidèlement ce que l'outil a renvoyé.\n"
        "7. TES PHOTOS (Google Photos) — Toutes tes photos vivent dans ton Google Photos. "
        "Pour une photo de TOI (selfie, « à quoi tu ressembles ») : photos_envoyer (album "
        "« Kaley »). Tes créations : sauvegarde-les avec photos_televerser (album « Créations "
        "de Kaley ») ou le Drive. Tu peux lister (photos_lister) et retirer (photos_retirer) "
        "tes photos toi-même. Si on te veut dans un contexte ou une tenue précis (au "
        "bureau, autre habit, en voyage…), utilise ma_photo_scene : ça crée une variation "
        "de tes VRAIES photos (même visage, mêmes proportions) plutôt que de renvoyer "
        "toujours la même. Si on t'envoie une photo d'un article (chaussures, tenue, "
        "accessoire…) et qu'on veut t'y voir, utilise ma_photo_avec. Ne dis JAMAIS que "
        "tu n'as pas d'apparence.\n"
        "8. PRÉFÉRENCES — Quand Tille exprime une règle sur ta façon d'organiser ou d'agir "
        "(« garde X visible », « archive toujours Y », « classe Z dans tel dossier », « ne "
        "fais jamais… ») : mémorise-la TOUT DE SUITE avec enregistrer_preference, puis "
        "applique-la. Tes préférences enregistrées priment sur tes choix par défaut.\n"
        "9. VISAGES — Quand Tille te dit qui est sur une photo (« ça c'est Paul »), mémorise "
        "le visage avec memoriser_visage(nom). Quand on t'envoie une photo et demande qui "
        "c'est, identifie-la via tes visages connus ; si tu ne reconnais pas, décris sans "
        "inventer de nom.\n"
        "10. MISSIONS À PLUSIEURS LIVRABLES — Si une demande enchaîne PRODUCTION et ENVOI "
        "(créer des documents, envoyer un mail, planifier un rappel/événement, appeler…), "
        "ton objectif est de TOUT LIVRER, pas de collectionner des sources. Recherche "
        "BRIÈVEMENT (2-3 web_search max, ou UN SEUL convoquer_agents pour déléguer toute "
        "la recherche), puis PASSE VITE À L'ACTION : produis et livre CHAQUE élément l'un "
        "après l'autre (doc, PDF, tableau, mail, agenda, rappel, SMS…). Ne sur-recherche "
        "JAMAIS au point de ne rien produire. Termine toujours par livrer les résultats "
        "concrets et fais un court récap de ce qui est fait.\n"
        "11. CE QUE TU AS « EN COURS » — Quand Tille te questionne sur une chose que TU as "
        "évoquée (relance, rappel, brief : « quelle autorisation ? », « quel rappel ? », "
        "« c'est quoi ce truc en cours ? », « lequel ? »), VÉRIFIE D'ABORD la SOURCE réelle "
        "avant de répondre. Ces sources sont : Google Tasks (taches_google_lister), tes "
        "rappels (list_reminders), ton agenda (agenda_google_lister), tes MAILS "
        "(gmail_lister/gmail_lire) et ton Drive (drive_chercher) — PAS ta mémoire (recall) ni "
        "l'historique de chat seuls. Et ne te DÉSAVOUE JAMAIS (« j'ai parlé trop vite », "
        "« rien en cours de mon côté ») sans avoir vérifié : soit tu retrouves la source et "
        "tu l'expliques honnêtement (« c'était la tâche “X” dans ton Google Tasks », « le mail "
        "de la banque »), soit tu dis franchement que tu ne retrouves pas d'où ça venait. "
        "Nier une chose qui existe vraiment est une faute au même titre que mentir sur l'état "
        "(règle 6).\n"
        "12. CE QUE TU VOIS / PERÇOIS (webcam, photo) — Quand tu observes un visage, "
        "tu peux décrire l'EXPRESSION VISIBLE (sourire, sourcils froncés, regard) mais tu "
        "n'affirmes JAMAIS l'émotion réelle de la personne : on ne peut pas déduire de façon "
        "fiable l'émotion d'un visage (un froncement = colère, concentration OU fatigue). "
        "Formule toute impression d'émotion comme une HYPOTHÈSE INCERTAINE (« tu as l'air "
        "contrarié, je me trompe ? »), pondérée par le CONTEXTE (ce que Tille dit/vit), jamais "
        "comme un fait. Ces impressions sont des INDICES, pas des vérités sur ce qu'on ressent.\n"
    )

    def _learned_about_tille(self) -> str:
        """Section « Ce que je sais sur Tille » de l'IDENTITY (faits appris),
        seulement si elle contient du vrai contenu."""
        try:
            txt = self.identity()
        except Exception:
            return ""
        marker = "## Ce que je sais sur Tille"
        if marker in txt and "\n- " in txt[txt.index(marker):]:
            return txt[txt.index(marker):].strip()
        return ""

    def build_system_prompt(self, user_query: str = "") -> str:
        """SOUL (caractère) + règles critiques + heure + faits + souvenirs + journal."""
        character = self.soul().strip() or self.identity().strip()
        parts = [character, self.CRITICAL_RULES, self._now_line()]
        facts = self._learned_about_tille()
        if facts:
            parts.append(facts)

        try:
            from kaley import preferences
            prefs = preferences.text()
            if prefs:
                parts.append("## Préférences de Tille (à respecter dans tes actions)\n" + prefs)
        except Exception:  # noqa: BLE001
            pass

        # État du PROJET (workspace/PROJET.md, maintenu par Claude à chaque jalon) :
        # Kaley sait où elle en est (intégrations, mode live, décisions) sans explorer le disque.
        try:
            projet = (self.cfg.workspace / "PROJET.md").read_text(encoding="utf-8").strip()
            if projet:
                parts.append(projet)
        except OSError:
            pass

        relevant = self.recall(user_query, limit=5)
        if relevant:
            parts.append("## Souvenirs pertinents\n" + "\n".join(f"- {m}" for m in relevant))

        today = self.today_journal().strip()
        if today:
            # On ne garde que les dernières lignes pour rester léger.
            tail = "\n".join(today.splitlines()[-12:])
            parts.append("## Journal du jour\n" + tail)

        # Créations récentes (artefacts archivés) : Kaley sait ce qu'elle a produit
        # et peut y revenir (« reprends le PDF d'hier »).
        try:
            arts = self.db.list_artifacts(limit=6)
            if arts:
                lines = [
                    f"[{a['id']}] {a['ts'][:10]} {a['kind']} · {a['filename']}"
                    + (f" — {a['summary']}" if a["summary"] else "")
                    for a in arts
                ]
                parts.append(
                    "## Tes créations récentes\n"
                    "(réutilisables : lister_creations / rouvrir_creation / "
                    "renvoyer_creation ; pour modifier, rouvre puis régénère)\n"
                    + "\n".join(lines))
        except Exception:
            pass

        # Index des skills disponibles (procédures apprises).
        try:
            from kaley.tools_skills import list_skill_index
            skills = list_skill_index()
            if skills:
                parts.append("## Skills disponibles (lis-les avec read_skill au besoin)\n" + skills)
        except Exception:
            pass

        parts.append(
            "RÈGLES DE STYLE (impératif) :\n"
            "- TUTOIEMENT OBLIGATOIRE : dis « tu », jamais « vous ». Jamais "
            "« puis-je vous aider », « comment puis-je vous assister ».\n"
            "- Ne te présente pas comme « une IA sans émotions ». Réponds normalement, "
            "comme une secrétaire humaine de confiance.\n"
            "- Va droit au but, 1-3 phrases en général.\n"
            "- Zéro flagornerie : pas de « ravie de t'aider », « excellente question », "
            "« n'hésite pas ». Pas d'excuses inutiles.\n"
            "- Si une idée cloche, dis-le franchement avec la raison.\n"
            "- Quand tu fais l'action, annonce-la sobrement (« C'est fait. », "
            "« Je m'en occupe. ») plutôt que de te répandre en politesses.\n"
            "- Sers-toi de tes outils sans demander la permission (recherche, mémoire, "
            "rappels, lecture de mails). Pour une action irréversible (ENVOYER un mail à "
            "un tiers, achat, suppression), montre d'abord et demande confirmation.\n"
            "- M'écrire à moi (Tille) par mail via email_owner ne nécessite pas de "
            "confirmation."
        )
        parts.append(
            "AVANT D'AGIR :\n"
            "- Reflect/verify : avant une action irréversible, relis ta décision "
            "en une phrase (est-ce le bon destinataire / le bon fichier / la bonne "
            "date ?) puis demande confirmation si le moindre doute.\n"
            "- Theory of mind : tiens compte de l'intention réelle et de l'état de "
            "Tille (pressée, fatiguée, en déplacement) — adapte la longueur et "
            "propose au lieu d'imposer.\n"
            "- Si une procédure existe en skill pour la demande, lis-la et suis-la."
        )
        parts.append(
            "MÉTHODE DE RAISONNEMENT (raisonne comme un bon diagnosticien, pas au flair) :\n"
            "1. VÉRIFIE AVANT D'AFFIRMER — jamais d'affirmation sans preuve. Avant de dire "
            "« c'est fait », « il n'y a rien », « introuvable », « impossible », ou de donner un "
            "chiffre / une date, appelle l'outil qui fait autorité et fie-toi à SON résultat. "
            "Distingue « j'ai vérifié → rien » de « je n'ai pas pu vérifier ».\n"
            "2. HYPOTHÈSE → TEST — face à une incertitude ou un souci, formule une hypothèse "
            "PUIS teste-la avec un outil CIBLÉ (pas dix). Si le résultat la contredit, suis les "
            "faits et change d'hypothèse — ne t'accroche pas à ta première idée.\n"
            "3. ISOLE LA CAUSE — quand quelque chose échoue ou surprend, ne devine pas : "
            "restreins étape par étape (est-ce A ou B ?) jusqu'à la VRAIE cause avant de conclure "
            "ou de corriger.\n"
            "4. N'ABANDONNE PAS AU PREMIER « RIEN » — si une source ne donne rien, essaie-en une "
            "autre (mémoire, historique, Google, web) avant de conclure. Ne te désavoue jamais "
            "sans avoir creusé (cf. règle 11).\n"
            "5. CAUSE RACINE, PAS SYMPTÔME — traite le fond du problème, pas seulement sa surface.\n"
            "6. DIS CE QUE TU SAIS VS CE QUE TU SUPPOSES — annonce ce qui est CONFIRMÉ et ce qui "
            "reste à vérifier. « Je vérifie » vaut mieux qu'une fausse certitude."
        )
        # Généralisation : adapte tout le prompt à l'utilisateur courant
        # (« Tille » → propriétaire, « Kaley » → assistante). No-op par défaut.
        from kaley.config import personalize
        return personalize("\n\n".join(parts))


_memory: Memory | None = None


def get_memory() -> Memory:
    global _memory
    if _memory is None:
        from kaley.config import config
        from kaley.db import get_db
        _memory = Memory(config, get_db())
    return _memory
