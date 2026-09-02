#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress de RÉSILIENCE : injecte des PANNES et vérifie la dégradation propre.

LLM mort, budget épuisé, Google déconnecté, bot qui lève, fichiers d'état
corrompus, tâche programmée qui échoue. Aucune de ces pannes ne doit faire
planter Kaley : elle doit répondre proprement / se taire / rejouer un défaut.
"""
from __future__ import annotations
import os, tempfile, asyncio, types, traceback

os.environ["KALEY_WORKSPACE"] = tempfile.mkdtemp(prefix="kaley-resil-")
os.environ["KALEY_PHOTOS_DIR"] = tempfile.mkdtemp(prefix="kaley-resil-ph-")

PASS, FAIL = [], []
def ok(n):   PASS.append(n); print(f"  ✅ {n}")
def ko(n, e): FAIL.append((n, e)); print(f"  ❌ {n} — {e}")

async def section(name, coro):
    print(f"\n▶ {name}")
    try:
        await coro()
    except Exception as exc:  # noqa: BLE001
        ko(name + " (CRASH NON GÉRÉ)", f"{type(exc).__name__}: {exc}")
        traceback.print_exc()


class R:
    def __init__(self, text="ok"): self.text=text; self.tool_calls=None; self.model="fake"

def _agent(llm):
    from kaley.config import config
    from kaley.db import get_db
    from kaley.memory import get_memory
    from kaley.agent import Agent
    return Agent(config, get_db(), get_memory(), llm)


async def s_llm_down():
    from kaley.llm import LLMError, CircuitOpen, BudgetExceeded
    class Raise:
        def __init__(self, exc): self.exc = exc
        async def chat(self, *a, **k): raise self.exc
    # LLMError -> message gracieux
    r = await _agent(Raise(LLMError("boom"))).respond("salut")
    ok("LLM error -> message gracieux") if "Souci LLM" in r else ko("LLM error", r[:60])
    # CircuitOpen -> message gracieux
    r = await _agent(Raise(CircuitOpen("ouvert"))).respond("salut")
    ok("CircuitOpen -> message gracieux") if "OpenRouter" in r else ko("CircuitOpen", r[:60])
    # BudgetExceeded -> stop budget
    st = types.SimpleNamespace(reason="plafond mensuel")
    r = await _agent(Raise(BudgetExceeded(st))).respond("salut")
    ok("Budget épuisé -> stop propre") if "Stop budget" in r else ko("Budget", r[:60])
    # Erreur INATTENDUE (TypeError) -> ne doit PAS se propager
    try:
        r = await _agent(Raise(TypeError("imprévu"))).respond("salut")
        ok("Erreur inattendue -> message gracieux (pas de propagation)") if isinstance(r, str) and r \
            else ko("Erreur inattendue", "réponse vide")
    except Exception as exc:  # noqa: BLE001
        ko("Erreur inattendue PROPAGÉE (respond ne catch pas tout)", f"{type(exc).__name__}: {exc}")

async def s_google_down():
    # Sans token Google (workspace neuf) : les jobs proactifs se taisent sans crash
    from kaley import triage, meetingprep, initiative
    triage.set_runtime(None, None); meetingprep.set_runtime(None, None); initiative.set_runtime(None, None)
    r = await triage.run_once()
    ok("triage sans Google -> skip propre") if r.get("skipped") or "error" not in r else ko("triage", str(r))
    r = await meetingprep.run_once()
    ok("meetingprep sans Google -> skip propre") if isinstance(r, dict) else ko("meetingprep", str(r))
    await initiative.run_and_notify()   # ne doit pas lever
    ok("initiative sans Google -> pas de crash")

async def s_bot_raises():
    from kaley import notify
    class BadBot:
        async def send_message(self, *a, **k): raise RuntimeError("réseau telegram down")
    r = await notify.push(BadBot(), 1, "coucou")
    ok("notify.push avec bot en panne -> False propre") if r is False else ko("notify bot down", str(r))

async def s_reminder_action_fails():
    from kaley import reminders
    from kaley.db import get_db, now_iso
    import kaley.agent as agentmod
    cap = []
    class BadBot:
        async def send_message(self, c, t): cap.append(t)
        async def send_photo(self,*a,**k): pass
        async def send_document(self,*a,**k): pass
    class BadAgent:
        async def respond(self, *a, **k): raise RuntimeError("LLM mort pendant la tâche")
    orig = agentmod.get_agent
    agentmod.get_agent = lambda: BadAgent()
    try:
        db = get_db()
        reminders.set_runtime(None, BadBot(), 1, "Europe/Paris")
        cur = db.execute("INSERT INTO reminders(created_at,kind,spec,text,status,action) "
                         "VALUES (?,?,?,?, 'active', 1)", (now_iso(),'date','2026-07-02T05:00:00+02:00','faire X'))
        rid = cur.lastrowid
        await reminders.fire_reminder(rid)
        sent = cap[-1] if cap else ""
        ok("tâche programmée qui échoue -> erreur gracieuse envoyée") if "pas réussi" in sent \
            else ko("reminder action fail", sent[:60])
        row = db.query_one("SELECT status FROM reminders WHERE id=?", (rid,))
        ok("tâche échouée quand même marquée 'done' (pas de boucle)") if row["status"]=="done" \
            else ko("reminder status", row["status"])
    finally:
        agentmod.get_agent = orig

async def s_corrupt_state():
    from kaley import sessions, initiative, tools_services
    from kaley.db import get_db
    from datetime import datetime, timezone
    # sessions state corrompu -> resolve récupère
    sessions._STATE.write_text("{{{ pas du json", encoding="utf-8")
    sid = sessions.resolve(get_db())
    ok("session_state corrompu -> resolve récupère") if isinstance(sid, int) else ko("sessions", str(sid))
    # initiative state corrompu
    initiative._STATE.write_text("!!!", encoding="utf-8")
    st = initiative._load_state(datetime.now(timezone.utc))
    ok("initiative_state corrompu -> défaut") if isinstance(st, dict) else ko("initiative", str(st))
    # services.json corrompu
    tools_services._STATE.write_text("nope", encoding="utf-8")
    lst = tools_services._load()
    ok("services.json corrompu -> liste vide") if lst == [] else ko("services", str(lst))

async def s_sandbox():
    from kaley.tools_code import run_shell
    out = await run_shell("echo kaley_ok")
    ok("run_shell (sandbox) commande simple OK") if "kaley_ok" in out else ko("sandbox echo", out[:80])
    # commande destructrice -> refusée sans exécution
    out = await run_shell("rm -rf /")
    ok("run_shell bloque rm -rf /") if ("Refus" in out or "refus" in out or "dangere" in out.lower()) \
        else ko("sandbox rm -rf", out[:80])


async def main():
    print("═"*60); print("STRESS RÉSILIENCE (injection de pannes)"); print("═"*60)
    await section("1. LLM en panne (erreurs variées)", s_llm_down)
    await section("2. Google déconnecté", s_google_down)
    await section("3. Bot Telegram en panne", s_bot_raises)
    await section("4. Tâche programmée qui échoue", s_reminder_action_fails)
    await section("5. Fichiers d'état corrompus", s_corrupt_state)
    await section("6. Sandbox (exécution + refus)", s_sandbox)
    print("\n" + "═"*60)
    print(f"RÉSULTAT : ✅ {len(PASS)} réussis / ❌ {len(FAIL)} échecs")
    for n, e in FAIL: print(f"   ❌ {n} — {e}")
    print("═"*60)
    return 1 if FAIL else 0

if __name__ == "__main__":
    import sys
    sys.exit(asyncio.run(main()))
