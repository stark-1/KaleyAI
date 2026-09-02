# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Bot Telegram de Kaley — canal principal.

- Whitelist stricte : seul ``owner_chat_id`` peut parler. En mode setup
  (owner non défini), le premier ``/start`` capture le chat_id et l'affiche
  pour qu'on le copie dans .env.
- Fil unique persistant (toutes les conversations vont dans le même fil SQLite,
  comme un contact humain).
- Commandes de pilotage : /status /now /costs /recent /pause /resume /help.
- Message automatique « Kaley en ligne — [date] » au démarrage.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime, timezone

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from kaley.agent import Agent
from kaley.budget import BudgetGuard
from kaley.config import Config
from kaley.db import Database

log = logging.getLogger("kaley.telegram")

TG_LIMIT = 4000  # marge sous la limite Telegram de 4096


def split_message(text: str, limit: int = TG_LIMIT) -> list[str]:
    """Découpe un texte trop long en morceaux, de préférence sur des sauts de ligne."""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            chunks.append(current)
        current = ""

    for line in text.split("\n"):
        # Ligne unique trop longue : on vide l'accumulé puis on la débite.
        while len(line) > limit:
            flush()
            chunks.append(line[:limit])
            line = line[limit:]
        if not current:
            current = line
        elif len(current) + 1 + len(line) <= limit:
            current = f"{current}\n{line}"
        else:
            flush()
            current = line
    flush()
    return [c for c in chunks if c]


class KaleyBot:
    def __init__(self, cfg: Config, db: Database, agent: Agent, guard: BudgetGuard):
        self.cfg = cfg
        self.db = db
        self.agent = agent
        self.guard = guard
        self.owner_chat_id = cfg.owner_chat_id
        self.paused = False
        self.voice_reply = False   # réponse vocale sur les messages texte (toggle /voice)
        self.app: Application | None = None
        # Sérialise le RAISONNEMENT (respond*) : les updates sont traités en
        # parallèle (concurrent_updates) pour que commandes et boutons de
        # confirmation répondent tout de suite, mais une seule réflexion à la
        # fois -> fil cohérent, pas de course sur la session/DB/outbox média.
        self._respond_lock = asyncio.Lock()

    # --- contrôle d'accès ---
    def _authorized(self, chat_id: int) -> bool:
        return self.owner_chat_id is not None and chat_id == self.owner_chat_id

    async def _deny(self, update: Update) -> None:
        log.warning("Accès refusé chat_id=%s", update.effective_chat.id)
        await update.message.reply_text("Accès refusé.")

    # --- handlers ---
    async def cmd_start(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        if self.owner_chat_id is None:
            # ⚠️ APPROPRIATION AU PREMIER CONTACT — OPT-IN EXPLICITE (audit 26/07).
            # Sans ce garde-fou, le premier inconnu qui trouvait le bot devenait
            # propriétaire d'un agent capable d'exécuter du code, de piloter un
            # navigateur, de lire Gmail et de téléphoner. Les bots Telegram sont
            # trouvables par nom d'utilisateur : c'est un risque réel, pas théorique.
            import os as _os
            if _os.environ.get("KALEY_TELEGRAM_CLAIM", "0").strip().lower() \
                    not in ("1", "true", "yes", "on"):
                await update.message.reply_text(
                    "🔒 Ce bot n'a pas encore de propriétaire, et l'appropriation "
                    "automatique est **désactivée** (sécurité).\n\n"
                    f"Ton chat_id : `{chat_id}`\n\n"
                    "Mets-le dans `.env` → `TELEGRAM_OWNER_CHAT_ID`, puis relance.\n"
                    "_(Ou, pour une première configuration : relance avec "
                    "`KALEY_TELEGRAM_CLAIM=1`.)_",
                    parse_mode="Markdown")
                log.warning("Tentative d'appropriation refusée (chat_id=%s) — "
                            "KALEY_TELEGRAM_CLAIM absent.", chat_id)
                return
            log.warning("APPROPRIATION du bot par chat_id=%s (KALEY_TELEGRAM_CLAIM=1).", chat_id)
            self.owner_chat_id = chat_id
            await update.message.reply_text(
                "Mode setup. Ton chat_id est :\n"
                f"`{chat_id}`\n\n"
                "Mets-le dans .env (TELEGRAM_OWNER_CHAT_ID) puis relance pour "
                "verrouiller la whitelist.",
                parse_mode="Markdown",
            )
            return
        if not self._authorized(chat_id):
            return await self._deny(update)
        await update.message.reply_text("Je suis là. /help pour les commandes.")

    async def cmd_help(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        await update.message.reply_text(
            "Commandes :\n"
            "/status — état global\n"
            "/now — ce que je fais\n"
            "/costs — budget consommé\n"
            "/recent — 10 dernières actions\n"
            "/reminders — rappels actifs\n"
            "/diag — diagnostic (mails, LLM, vocal…)\n"
            "/sante — disponibilité des connecteurs (MCP + sous-systèmes)\n"
            "/triage — trier la boîte Gmail maintenant (auto toutes les 6 h)\n"
            "/agents t1 | t2 | t3 — lancer une équipe de sous-agents en parallèle\n"
            "/ollama — switch d'urgence vers un modèle Ollama local\n"
            "/google — connexion Google (statut / reauth)\n"
            "/sites — sites de confiance du navigateur (sans confirmation)\n"
            "/nouveau [titre] — nouvelle session (repart à zéro)\n"
            "/sessions — liste des sessions · /reprendre <n> — en rouvrir une\n"
            "/lecture — mode lecture seule (je n'agis pas) · /pause_alertes — couper mes notifs\n"
            "/voice — activer/couper mes réponses vocales\n"
            "/maj — mise à jour du code (/maj go pour appliquer)\n"
            "/pause /resume — suspendre/reprendre\n"
            "!<cmd> — pilotage direct shell (sans LLM) · !py <code> — Python direct\n"
            "/help — cette liste"
        )

    async def cmd_reminders(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley.reminders import list_reminders
        await update.message.reply_text(await list_reminders())

    async def cmd_diag(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        await ctx.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
        from kaley.diagnostics import run_diagnostics
        scheduler = ctx.application.bot_data.get("scheduler")
        report = await run_diagnostics(scheduler)
        await self._reply(update.message, report)

    async def cmd_sante(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        import sante
        await self._reply(update.message, sante.summary_text())

    async def cmd_triage(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Lance le tri Gmail maintenant (sinon automatique toutes les 6 h)."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        await ctx.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
        from kaley import triage
        res = await triage.run_once()
        if res.get("skipped"):
            return await update.message.reply_text(f"Tri non lancé : {res['skipped']}.")
        if res.get("error"):
            return await update.message.reply_text(f"Souci de tri : {res['error']}.")
        if not res.get("étiquetés"):
            return await update.message.reply_text("Rien de nouveau à trier (boîte à jour). 👌")
        await self._reply(update.message, triage.digest_text(res))

    async def cmd_agents(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Lance DIRECTEMENT une équipe de sous-agents en parallèle (façon Claude Code),
        sans passer par le jugement de Kaley. Usage :
        /agents <tâche1> | <tâche2> | <tâche3>  (2 à 5 sous-tâches autonomes, séparées par « | »)."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        parts = (update.message.text or "").split(None, 1)
        body = parts[1].strip() if len(parts) > 1 else ""
        taches = [t.strip() for t in body.split("|") if t.strip()]
        if not taches:
            return await update.message.reply_text(
                "🤖 *Équipe de sous-agents* (parallèle, façon Claude Code)\n"
                "`/agents <tâche1> | <tâche2> | <tâche3>`\n"
                "Ex : `/agents météo demain Paris | actus de mon secteur | idées cadeau`\n"
                "2 à 5 sous-tâches *autonomes* séparées par « | ». Je te rends la synthèse.",
                parse_mode="Markdown")
        if len(taches) > 5:   # borne coût : la docstring promet 2-5, on la tient
            taches = taches[:5]
            await update.message.reply_text("⚠️ Maximum 5 sous-tâches — je garde les 5 premières.")
        await update.message.reply_text(f"🤖 Je lance {len(taches)} sous-agent(s) en parallèle…")
        await ctx.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
        from kaley.tools_agents import convoquer_agents
        out = await convoquer_agents(taches, synthese=True)
        await self._reply(update.message, out)

    async def cmd_pilot(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Pilotage direct « ! » façon Claude Code : exécute du shell ou du
        Python DIRECTEMENT (bac à sable bwrap), sans passer par le LLM — donc
        instantané, déterministe, sans coût. Owner-only, bloqué en /lecture.
        La sortie n'entre PAS dans l'historique de conversation (canal pilote)."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        raw = update.message.text or ""
        body = raw[1:].strip() if raw.startswith("!") else raw.strip()
        if not body:
            return await update.message.reply_text(
                "🛠 Pilotage direct (sans LLM, sandbox) :\n"
                "!<commande>   — shell (ex. !df -h · !systemctl --user status kaley)\n"
                "!py <code>    — Python (ex. !py print(2**10))")
        from kaley import modes
        if modes.lecture_on():
            return await update.message.reply_text(
                "👁️ Mode lecture seule actif — pilotage bloqué. /lecture pour réactiver l'action.")
        await ctx.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
        from kaley.tools_code import run_python, run_shell
        # « py » suivi d'un espace OU d'un saut de ligne (code multi-ligne) -> Python.
        is_py = body[:2].lower() == "py" and (len(body) == 2 or body[2:3].isspace())
        if is_py:
            code = body[2:].strip()
            if not code:
                return await update.message.reply_text("Usage : !py <code Python>")
            head = "🐍 !py"
            out = await run_python(code, timeout=120)
        else:
            head = "⌨️ !"
            out = await run_shell(body, timeout=120)
        log.info("Pilote direct %s %s", head, body[:120])
        await self._reply(update.message, f"{head} {body[:80]}\n{out}")

    async def cmd_maj(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Mise à jour du code : /maj = état, /maj go = pull + restart propre."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import maj
        if not maj.enabled():
            return await update.message.reply_text("La mise à jour par /maj est désactivée (KALEY_MAJ=0).")
        go = bool(ctx.args) and ctx.args[0].lower() in ("go", "oui", "yes")
        await update.message.reply_text("🔎 Je vérifie ce qui attend…")
        st = await asyncio.to_thread(maj.check)
        if st.get("error"):
            return await update.message.reply_text(f"❌ {st['error']}")
        if not st["behind"]:
            return await update.message.reply_text(
                f"✅ Déjà à jour (branche {st['branch']}). Rien à appliquer.")
        commits = "\n".join(f"  • {c}" for c in st["commits"])
        head = (f"⬇️ {st['behind']} commit(s) en attente sur {st['branch']} :\n{commits}"
                + ("\n📦 requirements.txt modifié → pip install inclus." if st["requirements"] else ""))
        if not go:
            return await update.message.reply_text(
                head + "\n\nPour appliquer et me redémarrer proprement : /maj go")
        rep = await asyncio.to_thread(maj.apply, st["files"])
        if not rep["ok"]:
            return await update.message.reply_text(
                f"❌ Échec à l'étape « {rep['step']} » :\n{rep['detail']}\nRien n'a été redémarré.")
        await update.message.reply_text(
            f"✅ Mise à jour appliquée ({st['behind']} commit(s))."
            + (" 📦 pip OK." if rep["pip"] else "")
            + f"\n🔄 Redémarrage dans 5 s : {', '.join(rep['services'])}. À tout de suite.")

    async def cmd_ollama(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Switch d'urgence manuel vers Ollama local. Inactif par défaut."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import llm_override
        args = ctx.args or []
        st = llm_override.get()
        if not args:
            reachable, models = await llm_override.probe()
            etat = f"🟢 ACTIF — modèle « {st['model']} »" if st["active"] else "⚪ inactif (cloud OpenRouter)"
            disp = (", ".join(models) if models else "(aucun)") if reachable else "Ollama injoignable"
            return await update.message.reply_text(
                f"🔌 Switch Ollama : {etat}\n"
                f"Endpoint : {st['url']}\n"
                f"Modèles locaux : {disp}\n\n"
                "Usage :\n"
                "/ollama on <modèle> — bascule en local\n"
                "/ollama off — repasse en cloud\n"
                "/ollama models — liste les modèles locaux"
            )
        sub = args[0].lower()
        if sub == "off":
            llm_override.deactivate()
            return await update.message.reply_text("⚪ Repassée en cloud (OpenRouter).")
        if sub == "models":
            reachable, models = await llm_override.probe()
            if not reachable:
                return await update.message.reply_text("Ollama injoignable (pas installé / pas démarré ?).")
            return await update.message.reply_text(
                "Modèles Ollama :\n" + ("\n".join(f"• {m}" for m in models) or "(aucun)"))
        if sub == "on":
            model = args[1] if len(args) > 1 else st["model"]
            if not model:
                return await update.message.reply_text(
                    "Précise le modèle : /ollama on <modèle>  (ex. /ollama on llama3.1:8b)")
            reachable, models = await llm_override.probe()
            llm_override.activate(model)
            warn = "" if (reachable and model in models) else \
                "\n⚠️ Ollama injoignable ou modèle absent — vérifie, sinon /ollama off."
            return await update.message.reply_text(
                f"🟢 SWITCH LOCAL ACTIVÉ — tout le raisonnement passe par Ollama « {model} ».\n"
                f"(Voix & images restent en cloud.) /ollama off pour revenir.{warn}")
        return await update.message.reply_text(
            "Sous-commande inconnue. /ollama (statut) · on <modèle> · off · models")

    async def cmd_google(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Connexion au compte Google de Kaley : statut / ré-autorisation."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import google_auth as GA
        args = ctx.args or []
        sub = args[0].lower() if args else "status"
        if sub == "status":
            st = GA.status()
            if not st["configured"]:
                return await update.message.reply_text("Google non connecté. Tape /google reauth.")
            left = st["days_left"]
            etat = "✅ connectée" if st["alive"] else "❌ jeton expiré → /google reauth"
            reste = f" · expire dans ~{left:.0f} j" if left is not None else ""
            return await update.message.reply_text(f"🔗 Google : {etat}{reste}")
        if sub == "reauth":
            try:
                url = await asyncio.to_thread(GA.auth_url)
            except Exception as exc:  # noqa: BLE001
                return await update.message.reply_text(f"Impossible : {exc}")
            return await update.message.reply_text(
                "🔑 Reconnexion Google :\n"
                "1) Ouvre ce lien (connecté au compte de l'assistante), autorise tout :\n\n" + url +
                "\n\n2) Tu seras redirigé vers une page http://localhost:8765/… qui n'affiche rien.\n"
                "3) Renvoie-moi : /google code <colle l'URL complète ici>")
        if sub == "code":
            resp = " ".join(args[1:]).strip()
            if not resp:
                return await update.message.reply_text("Usage : /google code <url de redirection>")
            try:
                email = await asyncio.to_thread(GA.exchange, resp)
            except Exception as exc:  # noqa: BLE001
                return await update.message.reply_text(f"❌ Échec de l'échange : {str(exc)[:150]}")
            return await update.message.reply_text(f"✅ Google reconnecté ({email}).")
        return await update.message.reply_text("Sous-commande : /google (statut) · reauth · code <url>")

    async def cmd_sites(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Liste blanche des sites où Kaley agit sans confirmation (navigateur)."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import browser_allow
        args = ctx.args or []
        if not args:
            d = browser_allow.domains()
            corps = ("\n".join(f"• {x}" for x in d) if d else
                     "(aucun — elle demande confirmation partout)")
            return await update.message.reply_text(
                f"🌐 Sites de confiance (clic/saisie sans confirmation) :\n{corps}\n\n"
                "/sites add <domaine> — ajouter\n/sites remove <domaine> — retirer")
        sub = args[0].lower()
        if sub == "add" and len(args) > 1:
            browser_allow.add(args[1])
            return await update.message.reply_text(
                f"✅ « {args[1]} » ajouté. Kaley y agira sans te demander (sous-domaines inclus).")
        if sub in ("remove", "rm", "del") and len(args) > 1:
            browser_allow.remove(args[1])
            return await update.message.reply_text(f"✅ « {args[1]} » retiré (elle redemandera dessus).")
        return await update.message.reply_text(
            "Usage : /sites · /sites add <domaine> · /sites remove <domaine>")

    async def cmd_nouveau(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import sessions
        titre = " ".join(ctx.args or [])
        sid = sessions.new_session(self.db, titre)
        t = f" « {titre} »" if titre.strip() else ""
        await update.message.reply_text(
            f"🆕 Nouvelle session{t} (#{sid}). On repart à zéro — je garde ce que je sais de toi.")

    async def cmd_sessions(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import sessions
        lst = sessions.list_sessions(self.db, 10)
        if not lst:
            return await update.message.reply_text("Aucune session pour l'instant.")
        lines = []
        for s in lst:
            mark = "▶️ " if s["current"] else "   "
            when = (s["last"] or "")[:16].replace("T", " ")
            lines.append(f"{mark}#{s['id']} · {s['title']} ({s['count']} msg · {when})")
        await update.message.reply_text(
            "🗂 Sessions :\n" + "\n".join(lines) + "\n\n/reprendre <n> pour en rouvrir une.")

    async def cmd_reprendre(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import sessions
        args = ctx.args or []
        if not args or not args[0].lstrip("#").isdigit():
            return await update.message.reply_text("Usage : /reprendre <numéro> (vois /sessions).")
        sid = int(args[0].lstrip("#"))
        if sessions.resume(self.db, sid):
            await update.message.reply_text(f"↩️ Session #{sid} reprise — je rebranche son contexte.")
        else:
            await update.message.reply_text(f"Session #{sid} introuvable.")

    async def cmd_lecture(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import modes
        if modes.toggle_lecture():
            await update.message.reply_text(
                "👁️ Mode LECTURE SEULE activé — je lis, cherche, résume, mais je "
                "n'agis pas (0 envoi/écriture/suppression). /lecture pour revenir.")
        else:
            await update.message.reply_text("✅ Lecture seule désactivée — je peux agir à nouveau.")

    async def cmd_pause_alertes(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import modes
        if modes.toggle_dnd():
            await update.message.reply_text(
                "🤫 Alertes proactives EN PAUSE (plus de notif mails/événements). "
                "/pause_alertes pour réactiver.")
        else:
            await update.message.reply_text("🔔 Alertes proactives réactivées.")

    async def cmd_voice(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley.voice import has_voice
        if not has_voice():
            return await update.message.reply_text(
                "Vocal indisponible (OpenRouter non configuré)."
            )
        self.voice_reply = not self.voice_reply
        state = "activées" if self.voice_reply else "coupées"
        await update.message.reply_text(
            f"Réponses vocales {state}. (Je réponds toujours en vocal si tu m'écris en vocal.)"
        )

    async def cmd_status(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        s = self.guard.summary()
        pending = self.db.pending_tasks()
        state = "en pause" if self.paused else "en ligne"
        from kaley import llm_override, modes, sessions
        ov = llm_override.get()
        local = f"\n⚠️ Mode LOCAL Ollama actif (modèle « {ov['model']} ») — /ollama off pour revenir" if ov["active"] else ""
        ml = modes.status_line()
        mline = f"\nModes : {ml}" if ml else ""
        await update.message.reply_text(
            f"Statut : {state}{local}{mline}\n"
            f"Session : #{sessions.current(self.db)}\n"
            f"Tâches en file : {len(pending)}\n"
            f"Budget mois : {s['month']:.3f}/{s['limit_month']:.0f} $ ({s['pct_month']:.1f} %)\n"
            f"Budget jour : {s['today']:.3f}/{s['limit_day']:.0f} $"
        )

    async def cmd_guard(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Kaley_Guard — pare-feu de confidentialité local. Statut / niveaux / coffre."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import guard
        args = ctx.args or []
        names = {0: "⚪ DÉSACTIVÉ", 1: "🛡️ ACTIF — coffre + IBAN/cartes"}
        if not args:
            lvl = guard.level()
            vault = guard.vault_list()
            vlines = "\n".join(f"  • {v['label']} [{v['kind']}] {v['apercu']}" for v in vault) or "  (vide)"
            kill = "\n⚠️ Forcé OFF par KALEY_GUARD=0 (.env)." if guard._kill() else ""
            return await update.message.reply_text(
                f"🛡️ Kaley_Guard — pare-feu vie privée LOCAL\n"
                f"État : {names.get(lvl, lvl)}{kill}\n"
                f"Coffre ({len(vault)}) :\n{vlines}\n\n"
                "Ce que ça fait : tes secrets (coffre + IBAN/cartes) sont masqués AVANT "
                "le cloud, puis remis en local pour agir. Kaley reste 100% fonctionnelle.\n"
                f"{guard.limits_line()}\n\n"
                "Réglage :\n"
                "/guard on — activer (le défaut est DORMANT)\n"
                "/guard off — désactiver\n"
                "/guard coffre <valeur> [nom] — protéger une valeur pour toujours\n"
                "/guard oublie <nom> — retirer du coffre\n"
                "(ou dis-moi simplement « protège ce numéro » en conversation.)")
        sub = args[0].lower()
        if sub in ("0", "1", "on", "off"):
            n = guard.set_level(0 if sub in ("0", "off") else 1)
            extra = "  (mais KALEY_GUARD=0 le force OFF)" if guard._kill() else ""
            # (audit 28/07) Allumer une protection en la présentant comme totale,
            # c'est fabriquer la confiance qui fait baisser la garde. Le README
            # portait l'avertissement « proof of concept » ; l'INTERFACE, non —
            # or c'est ici que l'utilisateur décide de faire confiance.
            note = f"\n{guard.limits_line()}" if n else ""
            return await update.message.reply_text(f"🛡️ Kaley_Guard : {names[n]}{extra}{note}")
        if sub == "coffre":
            if len(args) < 2:
                return await update.message.reply_text("Usage : /guard coffre <valeur> [nom]")
            value = args[1]
            label = " ".join(args[2:]) if len(args) > 2 else ""
            ok = guard.vault_add(value, label)
            return await update.message.reply_text(
                f"🔐 Protégé : « {label or value[:2]+'…'} » — remplacé par un pseudonyme "
                f"avant tout envoi au cloud.{'' if guard.enabled() else ' ⚠️ Masquage DORMANT : /guard on pour l activer.'}"
                if ok else "Valeur trop courte (min 3 caractères).")
        if sub in ("oublie", "retire", "supprime"):
            n = guard.vault_remove(" ".join(args[1:]))
            return await update.message.reply_text(
                f"🗑️ Retiré du coffre ({n})." if n else "Rien trouvé sous ce nom.")
        return await update.message.reply_text("Sous-commande inconnue. /guard (statut) · on|off · coffre · oublie")

    async def cmd_now(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        in_progress = [t for t in self.db.pending_tasks() if t["status"] == "in_progress"]
        if in_progress:
            await update.message.reply_text(
                "En cours :\n" + "\n".join(f"- {t['title']}" for t in in_progress)
            )
        else:
            await update.message.reply_text("Rien en cours. En attente.")

    async def cmd_costs(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        s = self.guard.summary()
        await update.message.reply_text(
            f"Aujourd'hui : {s['today']:.4f} $ / {s['limit_day']:.0f} $\n"
            f"Ce mois : {s['month']:.4f} $ / {s['limit_month']:.0f} $ ({s['pct_month']:.1f} %)"
        )

    async def cmd_recent(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        rows = self.db.recent_messages(limit=10)
        if not rows:
            return await update.message.reply_text("Rien à afficher.")
        lines = [f"{r['role'][:4]}: {r['content'][:60]}" for r in rows]
        await update.message.reply_text("\n".join(lines))

    async def cmd_pause(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        self.paused = True
        await update.message.reply_text("En pause. /resume pour reprendre.")

    async def cmd_resume(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        self.paused = False
        await update.message.reply_text("Je reprends.")

    async def cmd_projets(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """/projets — état de TOUS les projets (info directe, sans passer par le LLM)."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley.projets import projet_etat
        await self._reply(update.message, await projet_etat(""))

    async def cmd_crise(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """/crise — cellule de crise (mode militaire). Sans argument : état.
        « /crise fin [bilan] » : clôture directe. « /crise <situation> » : la
        demande passe au cerveau, qui rassemble les infos et déclenche l'outil
        (dont l'officier de garde peut refuser)."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        from kaley import crise
        if not crise.enabled():
            return await update.message.reply_text("Cellule de crise désactivée (KALEY_CRISE=0).")
        args = (update.message.text or "").split(maxsplit=1)
        arg = args[1].strip() if len(args) > 1 else ""
        if not arg:
            return await self._reply(update.message, crise.status_text())
        if arg.lower() in ("fin", "stop", "off") or arg.lower().startswith(("fin ", "stop ")):
            bilan = arg.split(maxsplit=1)[1] if " " in arg else ""
            await ctx.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
            return await self._reply(update.message, await crise.fermer(bilan))
        await self._process(
            update, ctx,
            "⚠️ COMMANDE /crise — Tille demande l'activation de la CELLULE DE CRISE "
            "(mode militaire) pour la situation suivante. Rassemble le maximum "
            "d'informations (pose tes questions s'il en manque), puis appelle "
            "cellule_crise_ouvrir — son officier de garde évaluera et peut refuser. "
            f"Situation rapportée : {arg}")

    async def _reply(self, message, text: str) -> None:
        """Répond en découpant si le texte dépasse la limite Telegram."""
        try:  # mode crise : tout passe au rouge (préfixe 🔴)
            from kaley import crise
            text = crise.decorate(text)
        except Exception:  # noqa: BLE001
            pass
        for chunk in split_message(text):
            await message.reply_text(chunk)

    async def _human_pace(self, ctx, chat_id, reply: str, t0: float, action: str) -> None:
        """Attend un délai « humain » (aléatoire, proportionnel à la longueur),
        en gardant l'indicateur d'activité, déduction faite du temps déjà passé
        à réfléchir. Désactivable via KALEY_HUMAN_TYPING."""
        if not self.cfg.human_typing:
            return
        target = random.uniform(1.2, 3.2) + min(len(reply) * 0.018, 8.0)
        target *= random.uniform(0.8, 1.2)            # jitter façon humain
        remaining = target - (time.monotonic() - t0)
        while remaining > 0.3:
            try:
                await ctx.bot.send_chat_action(chat_id=chat_id, action=action)
            except Exception:  # pragma: no cover
                pass
            await asyncio.sleep(min(4.0, remaining))   # l'indicateur dure ~5s
            remaining -= 4.0

    async def _download_media(self, ctx, file_id: str) -> bytes | None:
        """Télécharge un média Telegram avec RETRY (3 essais, backoff court) et
        timeouts larges. (08/08 : un vocal perdu sur un unique « Timed out » à
        5 s — un média se retélécharge très bien, il suffit de réessayer.)"""
        from telegram.error import NetworkError, TimedOut
        _tmo = {"connect_timeout": 10, "read_timeout": 60}
        last_exc = None
        for attempt in range(3):
            try:
                tg_file = await ctx.bot.get_file(file_id, **_tmo)
                return bytes(await tg_file.download_as_bytearray(**_tmo))
            except (NetworkError, TimedOut) as exc:
                last_exc = exc
                log.warning("Téléchargement média : essai %d/3 KO (%s)", attempt + 1, exc)
                await asyncio.sleep(1.5 * (attempt + 1))
        log.warning("Téléchargement média abandonné après 3 essais : %s", last_exc)
        return None

    async def _send_voice_reply(self, ctx, chat_id, reply: str) -> None:
        from kaley.voice import synthesize, clean_for_speech, has_voice
        if not has_voice():
            return
        audio = await synthesize(clean_for_speech(reply))
        if not audio:
            return
        # (07/08) L'upload d'un audio dépasse facilement les timeouts par défaut
        # de PTB (~5 s) → TimedOut qui remontait à on_error alors que la réponse
        # TEXTE était déjà partie. Timeouts larges + échec non bloquant (le vocal
        # est un bonus : son échec ne doit pas déclencher « message perdu »).
        _tmo = {"connect_timeout": 10, "read_timeout": 60, "write_timeout": 120}
        try:
            if audio[:4] == b"OggS":
                await ctx.bot.send_voice(chat_id, voice=audio, **_tmo)
            else:  # repli WAV
                from io import BytesIO
                bio = BytesIO(audio); bio.name = "kaley.wav"
                await ctx.bot.send_audio(chat_id, audio=bio, title="Kaley", **_tmo)
        except Exception as exc:  # noqa: BLE001
            log.warning("Envoi de la réponse vocale KO (%s) — le texte est déjà parti.", exc)

    async def _process(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE,
                       text: str, force_voice: bool = False) -> None:
        chat_id = update.effective_chat.id
        will_voice = force_voice or self.voice_reply
        action = "record_voice" if will_voice else "typing"
        t0 = time.monotonic()
        await ctx.bot.send_chat_action(chat_id=chat_id, action=action)
        # Un seul tour de réflexion à la fois (fil cohérent + outbox média atomique) ;
        # les messages qui arrivent pendant patientent ici, dans l'ordre.
        async with self._respond_lock:
            reply = await self.agent.respond(text)
            await self._human_pace(ctx, chat_id, reply, t0, action)
            await self._reply(update.message, reply)
            # Images / documents produits pendant le tour -> envoyés.
            from kaley import media
            for img in media.drain():
                await ctx.bot.send_photo(chat_id, photo=img)
            for fname, fdata in media.drain_documents():
                await ctx.bot.send_document(chat_id, document=fdata, filename=fname)
            if will_voice:
                await self._send_voice_reply(ctx, chat_id, reply)

    async def on_message(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        if self.paused:
            return await update.message.reply_text("Je suis en pause (/resume).")
        await self._process(update, ctx, update.message.text or "")

    async def on_voice(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        if self.paused:
            return await update.message.reply_text("Je suis en pause (/resume).")
        from kaley.voice import transcribe, has_voice
        if not has_voice():
            return await update.message.reply_text(
                "Le vocal n'est pas activé (OpenRouter non configuré)."
            )
        # Note vocale, musique/audio, OU fichier audio envoyé en document
        # (mp3/m4a/ogg joint « en fichier ») : même pipeline de transcription.
        voice = update.message.voice or update.message.audio or update.message.document
        if voice is None:
            return
        if voice.file_size and voice.file_size > 20 * 1024 * 1024:
            return await update.message.reply_text(
                "Cet audio est trop lourd (>20 Mo) — Telegram ne me laisse pas le télécharger.")
        audio = await self._download_media(ctx, voice.file_id)
        if audio is None:
            return await update.message.reply_text(
                "Je n'ai pas réussi à télécharger ton audio (réseau) malgré 3 essais — renvoie-le.")
        fname = getattr(voice, "file_name", None) or "voice.oga"
        text = await transcribe(audio, fname)
        if not text:
            return await update.message.reply_text("Je n'ai pas pu transcrire ce vocal.")
        await update.message.reply_text(f"🎙 « {text} »")
        await self._process(update, ctx, text, force_voice=True)

    async def on_photo(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        if self.paused:
            return await update.message.reply_text("Je suis en pause (/resume).")
        import base64
        chat_id = update.effective_chat.id
        photo = update.message.photo[-1]  # plus haute résolution
        raw = await self._download_media(ctx, photo.file_id)
        if raw is None:
            return await update.message.reply_text(
                "Je n'ai pas réussi à télécharger ta photo (réseau) malgré 3 essais — renvoie-la.")
        # Option : archiver les photos reçues (KALEY_SAVE_PHOTOS=1) dans le
        # workspace privé — utile pour récupérer des captures envoyées par Tille.
        import os as _os
        if _os.environ.get("KALEY_SAVE_PHOTOS", "0").strip() == "1":
            try:
                from datetime import datetime as _dt
                d = self.cfg.workspace / "photos_recues"
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{_dt.now().strftime('%Y%m%d_%H%M%S_%f')}.jpg").write_bytes(raw)
            except Exception as _exc:  # noqa: BLE001
                log.warning("archivage photo KO : %s", _exc)
        data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
        action = "record_voice" if self.voice_reply else "typing"
        t0 = time.monotonic()
        await ctx.bot.send_chat_action(chat_id=chat_id, action=action)
        async with self._respond_lock:
            reply = await self.agent.respond_image(data_url, update.message.caption or "")
            await self._human_pace(ctx, chat_id, reply, t0, action)
            await self._reply(update.message, reply)
            if self.voice_reply:
                await self._send_voice_reply(ctx, chat_id, reply)

    async def on_video(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        if self.paused:
            return await update.message.reply_text("Je suis en pause (/resume).")
        chat_id = update.effective_chat.id
        msg = update.message
        v = msg.video or msg.video_note or msg.animation
        if v is None:
            return
        if v.file_size and v.file_size > 20 * 1024 * 1024:
            return await msg.reply_text(
                "Cette vidéo est trop lourde (>20 Mo) — Telegram ne me laisse pas la télécharger."
            )
        await ctx.bot.send_chat_action(chat_id=chat_id, action="typing")
        data = await self._download_media(ctx, v.file_id)
        if data is None:
            return await msg.reply_text(
                "Je n'ai pas réussi à télécharger ta vidéo (réseau) malgré 3 essais — renvoie-la.")
        from kaley import video as vid
        frames = await asyncio.to_thread(vid.extract_frames, data, 4)
        if not frames:
            return await msg.reply_text("Je n'ai pas pu lire cette vidéo (format non décodable).")
        # Bande son -> transcription (best-effort).
        transcript = ""
        wav = await asyncio.to_thread(vid.extract_audio_wav, data)
        if wav:
            from kaley.voice import transcribe
            transcript = await transcribe(wav, "audio.wav") or ""
        async with self._respond_lock:
            reply = await self.agent.respond_video(frames, msg.caption or "", transcript)
            await self._reply(msg, reply)

    async def on_unhandled(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        """Filet de sécurité : AUCUN message de Tille ne disparaît en silence.
        (07/08 : un audio envoyé « en fichier » n'avait aucun handler — reçu,
        jeté, zéro trace.) Décrit ce qui est arrivé et le dit honnêtement."""
        if not self._authorized(update.effective_chat.id):
            return await self._deny(update)
        msg = update.message
        if msg is None:
            return
        doc = msg.document
        if doc is not None:
            kind = f"fichier « {doc.file_name or '?'} » ({doc.mime_type or 'type inconnu'})"
        elif msg.sticker is not None:
            kind = "sticker"
        elif msg.location is not None:
            kind = "position GPS"
        elif msg.contact is not None:
            kind = "contact"
        elif msg.poll is not None:
            kind = "sondage"
        else:
            kind = "message d'un type que je ne connais pas"
        log.warning("Message non géré reçu : %s", kind)
        await msg.reply_text(
            f"J'ai bien reçu ton {kind}, mais je ne sais pas encore traiter ça "
            "par Telegram. Pour un audio, envoie-le en note vocale (micro) ; "
            "sinon dis-moi ce que tu veux que j'en fasse.")

    async def on_error(self, update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        from telegram.error import Conflict, NetworkError, TimedOut
        # Coupures réseau/DNS passagères DU POLLING (update=None) : le polling se
        # reconnecte seul, on ne loggue qu'en debug. ⚠️ Si l'erreur réseau survient
        # PENDANT le traitement d'un vrai message (update présent), le message de
        # Tille est perdu : on le lui dit (07/08 — avant, avalé en silence).
        if isinstance(ctx.error, (NetworkError, TimedOut)):
            if update is None:
                log.debug("Réseau passager : %s", ctx.error)
                return
            log.warning("Réseau tombé pendant un traitement : %s", ctx.error)
            # Anti-spam (07/08) : une seule alerte par 10 min — un souci réseau
            # vient rarement seul, inutile de le dire trois fois.
            now = time.monotonic()
            if now - getattr(self, "_net_notice_ts", 0.0) < 600:
                return
            self._net_notice_ts = now
            try:
                await ctx.bot.send_message(
                    self.owner_chat_id,
                    "⚠️ Le réseau a toussé pendant que je traitais ton message — "
                    "si une réponse manque, renvoie-le.")
            except Exception:  # pragma: no cover
                pass
            return
        # Conflict getUpdates : chevauchement passager du long-poll (un appel
        # getUpdates encore tenu côté Telegram après une micro-coupure réseau
        # du VM). PTB se reconnecte seul ; ce n'est pas un vrai doublon (un vrai
        # doublon cracherait un Conflict à chaque poll). On garde une trace en
        # WARNING pour suivre la fréquence, mais on n'alerte pas Tille.
        if isinstance(ctx.error, Conflict):
            log.warning("Conflict getUpdates passager (reconnexion auto) : %s", ctx.error)
            return
        log.error("Erreur dans un handler", exc_info=ctx.error)
        if self.owner_chat_id is not None:
            try:
                await ctx.bot.send_message(
                    self.owner_chat_id, f"⚠️ Souci interne : {ctx.error}"
                )
            except Exception:  # pragma: no cover
                pass

    # --- cycle de vie ---
    # Menu natif Telegram : la liste cliquable qui apparaît quand on tape « / ».
    # (31/07) Sans ça, il fallait retenir 24 commandes de tête — Telegram sait les
    # afficher, on ne le lui avait jamais demandé. Ordre = fréquence d'usage réelle,
    # pas ordre alphabétique. Aucune commande n'est renommée : zéro habitude perdue.
    _MENU = [
        ("status", "État global (services, session, budget)"),
        ("projets", "📁 Mes projets et leur avancement"),
        ("crise", "🔴 Cellule de crise (mode militaire)"),
        ("now", "Ce que je fais en ce moment"),
        ("reminders", "Mes rappels actifs"),
        ("costs", "Budget consommé ce mois"),
        ("recent", "Mes 10 dernières actions"),
        ("sante", "Disponibilité des connecteurs"),
        ("diag", "Diagnostic complet (mails, LLM, vocal…)"),
        ("triage", "Trier la boîte Gmail maintenant"),
        ("google", "Connexion Google (statut / reauth)"),
        ("nouveau", "Repartir sur une nouvelle session"),
        ("sessions", "Lister les sessions passées"),
        ("reprendre", "Rouvrir une session : /reprendre <n>"),
        ("voice", "Activer/couper mes réponses vocales"),
        ("lecture", "Mode lecture seule (je n'agis plus)"),
        ("pause_alertes", "Couper mes notifications spontanées"),
        ("pause", "Me suspendre complètement"),
        ("resume", "Me remettre en marche"),
        ("guard", "Pare-feu de confidentialité (on/off/coffre)"),
        ("sites", "Sites de confiance du navigateur"),
        ("agents", "Lancer des sous-agents : /agents t1 | t2"),
        ("ollama", "Secours : basculer sur un modèle local"),
        ("maj", "Mettre à jour mon code (/maj go)"),
        ("help", "La liste complète des commandes"),
    ]

    async def publish_menu(self, app: Application) -> None:
        """Publie le menu au démarrage — appelé par main.on_post_init (qui est LE
        post_init effectif ; en poser un second sur le builder le ferait écraser).
        Best-effort : si Telegram ne répond pas, le bot démarre quand même."""
        from telegram import BotCommand
        try:
            await app.bot.set_my_commands([BotCommand(c, d) for c, d in self._MENU])
            log.info("Menu Telegram publié (%d commandes).", len(self._MENU))
        except Exception as exc:  # noqa: BLE001
            log.warning("Menu Telegram non publié (%s) — commandes utilisables quand même.", exc)

    def build(self) -> Application:
        # Timeouts GLOBAUX élargis (08/08) : les défauts PTB (~5 s) faisaient
        # échouer le téléchargement d'un vocal ou l'envoi d'un média au moindre
        # hoquet réseau (« Timed out » vécu en prod sur un vocal). 30 s de
        # lecture/écriture + 120 s pour l'upload de médias.
        app = (Application.builder()
               .token(self.cfg.telegram_token)
               .concurrent_updates(True)   # commandes + boutons Oui/Non jamais bloqués par un tour en cours
               .connect_timeout(10.0)
               .read_timeout(30.0)
               .write_timeout(30.0)
               .media_write_timeout(120.0)
               .build())
        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("help", self.cmd_help))
        app.add_handler(CommandHandler("status", self.cmd_status))
        app.add_handler(CommandHandler("now", self.cmd_now))
        app.add_handler(CommandHandler("costs", self.cmd_costs))
        app.add_handler(CommandHandler("recent", self.cmd_recent))
        app.add_handler(CommandHandler("reminders", self.cmd_reminders))
        app.add_handler(CommandHandler("diag", self.cmd_diag))
        app.add_handler(CommandHandler("sante", self.cmd_sante))
        app.add_handler(CommandHandler("triage", self.cmd_triage))
        app.add_handler(CommandHandler("agents", self.cmd_agents))
        app.add_handler(CommandHandler("ollama", self.cmd_ollama))
        app.add_handler(CommandHandler("maj", self.cmd_maj))
        app.add_handler(CommandHandler("guard", self.cmd_guard))
        app.add_handler(CommandHandler("google", self.cmd_google))
        app.add_handler(CommandHandler("sites", self.cmd_sites))
        app.add_handler(CommandHandler("nouveau", self.cmd_nouveau))
        app.add_handler(CommandHandler("sessions", self.cmd_sessions))
        app.add_handler(CommandHandler("reprendre", self.cmd_reprendre))
        app.add_handler(CommandHandler("lecture", self.cmd_lecture))
        app.add_handler(CommandHandler("pause_alertes", self.cmd_pause_alertes))
        app.add_handler(CommandHandler("voice", self.cmd_voice))
        app.add_handler(CommandHandler("pause", self.cmd_pause))
        app.add_handler(CommandHandler("resume", self.cmd_resume))
        app.add_handler(CommandHandler("crise", self.cmd_crise))
        app.add_handler(CommandHandler("militaire", self.cmd_crise))   # alias
        app.add_handler(CommandHandler("projets", self.cmd_projets))
        # Pilotage direct « ! » (shell / !py) — AVANT on_message pour l'intercepter.
        app.add_handler(MessageHandler(
            filters.TEXT & filters.Regex(r"^!") & ~filters.COMMAND, self.cmd_pilot))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_message))
        app.add_handler(MessageHandler(
            filters.VOICE | filters.AUDIO | filters.Document.AUDIO, self.on_voice))
        app.add_handler(MessageHandler(filters.PHOTO, self.on_photo))
        app.add_handler(MessageHandler(
            filters.VIDEO | filters.VIDEO_NOTE | filters.ANIMATION, self.on_video))
        # FILET (07/08) : tout le reste (documents, stickers, position…) — un
        # message de Tille ne doit JAMAIS disparaître en silence. Enregistré en
        # DERNIER du groupe 0 : ne se déclenche que si rien d'autre n'a matché.
        app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, self.on_unhandled))
        from kaley import confirm
        app.add_handler(CallbackQueryHandler(confirm.handle_callback))
        app.add_error_handler(self.on_error)
        self.app = app
        return app

    async def announce_online(self) -> None:
        if self.owner_chat_id is None or self.app is None:
            return
        from kaley import clock
        date = clock.now_local().strftime("%Y-%m-%d %H:%M")
        try:
            await self.app.bot.send_message(self.owner_chat_id, f"Kaley en ligne — {date}")
        except Exception as exc:  # pragma: no cover
            log.warning("Annonce démarrage impossible : %s", exc)
