# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Cerveau de Kaley — assemble mémoire + historique + LLM.

C'est le point d'entrée partagé : Telegram et la console CLI passent tous
les deux par ``Agent.respond``. La gestion du fil unique, du garde-fou et de
la dégradation gracieuse (budget dépassé, API down) vit ici.
"""
from __future__ import annotations

import asyncio
import logging

from kaley.config import Config
from kaley.db import Database
from kaley.guard import MaskingBlocked
from kaley.llm import BudgetExceeded, CircuitOpen, LLMClient, LLMError
from kaley.memory import Memory
from kaley.tools import registry

log = logging.getLogger("kaley.agent")

# Outils d'exploration : plafonnés par tour pour éviter la sur-recherche qui empêche
# de produire/livrer (KALEY_RESEARCH_CAP). Au-delà, on les retire du tour en cours.
_RESEARCH_TOOLS = {"web_search", "fetch_url", "browse_page", "convoquer_agents",
                   "download_file", "lire_page", "naviguer"}


class Agent:
    def __init__(self, cfg: Config, db: Database, memory: Memory, llm: LLMClient):
        self.cfg = cfg
        self.db = db
        self.memory = memory
        self.llm = llm

    async def respond(
        self,
        user_text: str,
        *,
        task_id: int | None = None,
        urgent: bool = False,
        history_limit: int = 20,
        persist: bool = True,
        use_tools: bool = True,
        exclude_tools: set[str] | None = None,
        channel: str = "telegram",
        budget_as_error: bool = False,
    ) -> str:
        from kaley import media, sessions, activity as _activity
        import json as _json
        media.reset()  # nouvel outbox image pour ce tour
        if _activity.source() is None:   # ne pas écraser une source autonome (rappel, brief…)
            _activity.set_source(channel)
        # Tâches de fond (persist=False) NE déplacent PAS le pointeur de session.
        sid = sessions.resolve(self.db) if persist else sessions.current(self.db)
        if persist:
            # Tag du canal d'origine (télémétrie/dashboard temps réel).
            self.db.add_message("user", user_text, meta=_json.dumps({"ch": channel}), session_id=sid)

        system_prompt = self.memory.build_system_prompt(user_text)
        messages = [{"role": "system", "content": system_prompt}]
        # Tours de conversation de LA SESSION COURANTE seulement (pas de contamination
        # entre sujets), sans le bruit des outils.
        history = self.db.recent_dialogue(limit=history_limit, session_id=sid)
        for row in (history[:-1] if persist else history):
            messages.append({"role": row["role"], "content": row["content"]})
        messages.append({"role": "user", "content": user_text})

        all_tools = registry.schemas() if (use_tools and registry.names()) else None
        static_exclude = set(exclude_tools or ())   # ex. canal SMS/appel
        if all_tools and static_exclude:
            all_tools = [t for t in all_tools
                         if t.get("function", {}).get("name") not in static_exclude] or None
        # Routing : escalade vers le modèle puissant pour les requêtes complexes.
        from kaley.router import needs_powerful
        powerful = needs_powerful(user_text)
        max_steps = max(1, self.cfg.budget.max_iterations_per_task)
        # Anti sur-recherche : au-delà de N appels d'exploration, on retire ces outils
        # -> le modèle est FORCÉ de produire et livrer au lieu de collectionner des sources.
        import os
        research_cap = int(os.environ.get("KALEY_RESEARCH_CAP", "6") or 6)
        research_used = 0
        dyn_exclude: set[str] = set()
        # Assez de tokens pour NE PAS tronquer un argument d'outil volumineux (ex. le
        # contenu d'un rapport passé à create_pdf) — sinon JSON coupé -> "Unterminated string".
        max_out = int(os.environ.get("KALEY_MAX_TOKENS", "8192") or 8192)
        # Le résultat d'un outil rendu au modèle : assez large pour ne pas amputer une
        # analyse (reflexion_approfondie ~6000 tok), un OCR, une page web, une synthèse.
        tool_chars = int(os.environ.get("KALEY_TOOL_RESULT_CHARS", "16000") or 16000)

        try:
            result = None
            for _ in range(max_steps):
                tools = all_tools
                if all_tools and dyn_exclude:
                    tools = [t for t in all_tools
                             if t.get("function", {}).get("name") not in dyn_exclude] or None
                result = await self.llm.chat(
                    messages, task_id=task_id, urgent=urgent, max_tokens=max_out,
                    tools=tools, temperature=0.3, powerful=powerful,  # factuel, moins d'improvisation
                )
                if not result.tool_calls:
                    break
                # Le modèle veut appeler des outils : on exécute et on reboucle.
                messages.append({
                    "role": "assistant",
                    "content": result.text or None,
                    "tool_calls": result.tool_calls,
                })
                for tc in result.tool_calls:
                    fn = tc.get("function", {})
                    name = fn.get("name", "")
                    out = await registry.dispatch(name, fn.get("arguments", "{}"))
                    self.db.add_message("tool", f"{name} → {out[:500]}", session_id=sid)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id"),
                        "content": out[:tool_chars],
                    })
                    if name in _RESEARCH_TOOLS:
                        research_used += 1
                # Bascule forcée vers la production quand la recherche est suffisante.
                if research_used >= research_cap and not dyn_exclude:
                    dyn_exclude = set(_RESEARCH_TOOLS)
                    messages.append({
                        "role": "user",
                        "content": ("[Système] Recherche suffisante — arrête de chercher. "
                                    "PRODUIS et LIVRE maintenant chaque élément demandé (documents, "
                                    "mail, agenda, rappel, SMS…), un par un, jusqu'à tout terminer."),
                    })
            else:
                # Boucle épuisée alors que le modèle voulait encore des outils :
                # on force une réponse finale SANS outils (sinon "réponse vide").
                result = await self.llm.chat(
                    messages, task_id=task_id, urgent=urgent, max_tokens=max_out,
                    tools=None, temperature=0.3, powerful=powerful,
                )

            reply = (result.text or "").strip()
            if not reply:
                reply = "Je n'ai pas réussi à formuler une réponse. Tu peux reformuler ?"
            if persist:
                self.db.add_message("assistant", reply, meta=_json.dumps({"model": result.model}), session_id=sid)
            return reply

        except BudgetExceeded as exc:
            if budget_as_error:
                # Tâches de FOND (runner/étapes de projet, revue 16/08) : un budget
                # épuisé doit être une VRAIE erreur — pas une réponse déguisée que
                # le mode projet marquerait « ✅ fait » sans travail.
                raise
            msg = f"Stop budget. {exc.state.reason} Je reprends quand ça repasse sous le plafond."
            if persist:
                self.db.add_message("system", msg, session_id=sid)
            return msg
        except CircuitOpen as exc:
            msg = f"OpenRouter ne répond pas. {exc}"
            if persist:
                self.db.add_message("system", msg, session_id=sid)
            return msg
        except LLMError as exc:
            msg = f"Souci LLM : {exc}"
            if persist:
                self.db.add_message("system", msg, session_id=sid)
            return msg
        except MaskingBlocked as exc:
            # (audit 27/07) Le REFUS du pare-feu tombait dans le filet générique :
            # « souci technique, reformule ? ». Reformuler relance la MÊME requête,
            # qui échoue pareil — et l'utilisateur ne sait pas que ses données ont
            # été protégées, ni quoi réparer. Budget/circuit/LLM ont leur message ;
            # le refus de confidentialité est le plus important à comprendre.
            log.error("Kaley_Guard a refusé l'envoi : %s", exc)
            msg = ("🔐 Je n'envoie rien : mon pare-feu de confidentialité ne peut pas "
                   "masquer tes données (coffre ou table de pseudonymes illisibles). "
                   "Ce n'est pas un souci de réseau et reformuler n'y changera rien — "
                   "il faut réparer le coffre (`/guard`), ou l'ouvrir avec KG_FAIL=open "
                   "en acceptant que les données partent en clair.")
            if persist:
                self.db.add_message("system", msg, session_id=sid)
            return msg
        except Exception as exc:  # noqa: BLE001 — filet : aucune panne inattendue ne plante le tour
            log.exception("respond a levé une erreur inattendue")
            if persist:
                try:
                    self.db.add_message("system", f"respond crash: {type(exc).__name__}: {exc}", session_id=sid)
                except Exception:  # noqa: BLE001
                    pass
            return "Désolée, j'ai eu un souci technique inattendu. Tu peux reformuler ?"

    async def respond_image(
        self,
        image_data_url: str,
        caption: str = "",
        *,
        task_id: int | None = None,
        persist: bool = True,
    ) -> str:
        """Analyse une image (envoyée via Telegram) avec le modèle vision."""
        prompt = caption.strip() or "Décris cette image et dis-moi ce qui est important."
        from kaley import sessions
        sid = sessions.resolve(self.db) if persist else sessions.current(self.db)
        if persist:
            self.db.add_message("user", f"[image] {prompt}", session_id=sid)
        # Archive la photo reçue pour pouvoir la retravailler ensuite (editer_image).
        raw_img = b""
        try:
            import base64 as _b64
            from kaley import artifacts
            if image_data_url.startswith("data:") and "," in image_data_url:
                raw_img = _b64.b64decode(image_data_url.split(",", 1)[1])
                artifacts.archive("image", "photo_recue.png", raw_img,
                                  summary=f"Photo reçue de Tille : {prompt[:80]}")
        except Exception:  # noqa: BLE001
            pass

        # OCR LOCAL (Tesseract via venv Kaley_Guard) : le texte EXACT de l'image.
        # Les modèles vision lisent mal les chiffres — pour une facture/un courrier,
        # montants, dates et références doivent venir de l'OCR, pas de l'estimation.
        ocr_text = ""
        try:
            from kaley import local_senses
            if raw_img and local_senses.available("ocr"):
                ocr_text = await asyncio.to_thread(
                    local_senses.ocr_local, raw_img) or ""
        except Exception:  # noqa: BLE001
            ocr_text = ""

        system_prompt = self.memory.build_system_prompt(prompt)
        # Reconnaissance par COMPARAISON : on joint des references NOMMEES (elle-meme +
        # visages connus) et on demande d'identifier la personne sur la photo recue.
        import base64 as _b64

        def _durl(b):
            return "data:image/jpeg;base64," + _b64.b64encode(b).decode("ascii")

        labeled = []   # (label, data_url)
        try:
            from kaley import faces, tools_selfie
            for b in tools_selfie.pick_several_jpegs(2):
                labeled.append(("Kaley (toi-même)", _durl(b)))
            for nom, fb in faces.references(6):
                labeled.append((nom, _durl(fb)))
        except Exception:  # noqa: BLE001
            labeled = []

        if labeled:
            content = [{"type": "text", "text":
                        "IDENTIFIE la personne sur l'image envoyée par Tille en la comparant aux "
                        "RÉFÉRENCES NOMMÉES ci-dessous."}]
            for lbl, du in labeled:
                content.append({"type": "text", "text": f"Référence — {lbl} :"})
                content.append({"type": "image_url", "image_url": {"url": du}})
            content.append({"type": "text", "text": "IMAGE À IDENTIFIER (envoyée par Tille) :"})
            content.append({"type": "image_url", "image_url": {"url": image_data_url}})
            content.append({"type": "text", "text":
                            "Règles : si elle correspond à « Kaley (toi-même) » → c'est TOI, réponds à "
                            "la première personne (jamais « poupée / mannequin / pas une vraie "
                            "personne »). Si elle correspond à une autre référence nommée → nomme la "
                            "personne. Si aucune correspondance → décris la personne SANS inventer de "
                            "nom. Sinon décris l'image.\n\nDemande de Tille : " + prompt})
        else:
            content = [{"type": "text", "text": prompt},
                       {"type": "image_url", "image_url": {"url": image_data_url}}]
        if ocr_text:
            content.append({"type": "text", "text":
                            "TEXTE EXACT lu sur l'image (OCR local — fiable pour les "
                            "chiffres, dates, montants, références ; fais-lui confiance "
                            "plutôt qu'à ta lecture visuelle) :\n" + ocr_text[:2000]})
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": content}]
        try:
            result = await self.llm.chat(
                messages, task_id=task_id, max_tokens=1600,
                model_override=self.cfg.model_vision, use_cache=False,
            )
            reply = (result.text or "").strip() or "(je n'ai rien pu lire sur l'image)"
            if persist:
                self.db.add_message("assistant", reply, session_id=sid)
            return reply
        except BudgetExceeded as exc:
            return f"Stop budget. {exc.state.reason}"
        except (CircuitOpen, LLMError) as exc:
            return f"Souci en analysant l'image : {exc}"
        except Exception:  # noqa: BLE001
            log.exception("respond_image erreur inattendue")
            return "Je n'ai pas réussi à analyser l'image (souci technique)."

    async def respond_video(
        self,
        frames: list[bytes],
        caption: str = "",
        transcript: str = "",
        *,
        persist: bool = True,
    ) -> str:
        """Analyse une vidéo via ses images-clés (vision) + sa bande son transcrite."""
        import base64
        prompt = caption.strip() or "Décris cette vidéo à partir de ces images-clés."
        if transcript.strip():
            prompt += f"\n\nBande son transcrite : « {transcript.strip()[:4000]} »"
        from kaley import sessions
        sid = sessions.resolve(self.db) if persist else sessions.current(self.db)
        if persist:
            self.db.add_message("user", f"[vidéo] {caption}".strip(), session_id=sid)

        def _durl(b):
            return "data:image/jpeg;base64," + base64.b64encode(b).decode("ascii")

        # Références nommées (elle-même + visages connus) pour identifier les personnes.
        labeled = []
        try:
            from kaley import faces, tools_selfie
            for b in tools_selfie.pick_several_jpegs(2):
                labeled.append(("Kaley (toi-même)", _durl(b)))
            for nom, fb in faces.references(6):
                labeled.append((nom, _durl(fb)))
        except Exception:  # noqa: BLE001
            labeled = []

        content = []
        for lbl, du in labeled:
            content.append({"type": "text", "text": f"Référence — {lbl} :"})
            content.append({"type": "image_url", "image_url": {"url": du}})
        content.append({"type": "text", "text":
                        ("IMAGES DE LA VIDÉO envoyée par Tille :\n" if labeled else "") + prompt})
        for f in frames:
            content.append({"type": "image_url", "image_url": {"url": _durl(f)}})
        if labeled:
            content.append({"type": "text", "text":
                            "Si une personne de la vidéo correspond à « Kaley (toi-même) » → c'est TOI "
                            "(première personne, jamais « poupée / pas une vraie personne »). Si elle "
                            "correspond à une autre référence → nomme-la. Sinon décris sans inventer de nom."})
        messages = [
            {"role": "system", "content": self.memory.build_system_prompt(prompt)},
            {"role": "user", "content": content},
        ]
        try:
            result = await self.llm.chat(
                messages, max_tokens=1600, model_override=self.cfg.model_vision, use_cache=False,
            )
            reply = (result.text or "").strip() or "(je n'ai rien pu tirer de la vidéo)"
            if persist:
                self.db.add_message("assistant", reply, session_id=sid)
            return reply
        except BudgetExceeded as exc:
            return f"Stop budget. {exc.state.reason}"
        except (CircuitOpen, LLMError) as exc:
            return f"Souci en analysant la vidéo : {exc}"
        except Exception:  # noqa: BLE001
            log.exception("respond_video erreur inattendue")
            return "Je n'ai pas réussi à analyser la vidéo (souci technique)."


_agent: Agent | None = None


def get_agent() -> Agent:
    global _agent
    if _agent is None:
        from kaley.config import config
        from kaley.db import get_db
        from kaley.llm import get_llm
        from kaley.memory import get_memory
        from kaley.toolset import ensure_loaded
        ensure_loaded()  # enregistre les outils
        _agent = Agent(config, get_db(), get_memory(), get_llm())
    return _agent
