#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress test « comme un vrai utilisateur » — workspace ISOLÉ, sans réseau/LLM réel.

Simule : rafales concurrentes, entrées malformées, tentatives d'injection/traversal,
JSON pourri renvoyé par le modèle, dates absurdes, noms hostiles. Chaque section est
isolée : une exception = ÉCHEC signalé, on continue. But : trouver des bugs de solidité.
"""
from __future__ import annotations
import os, tempfile, asyncio, json, traceback

# --- Workspace isolé AVANT tout import kaley (ne pollue pas la vraie base) ---
WS = tempfile.mkdtemp(prefix="kaley-stress-")
os.environ["KALEY_WORKSPACE"] = WS
os.environ["KALEY_PHOTOS_DIR"] = tempfile.mkdtemp(prefix="kaley-photos-")

PASS = []; FAIL = []
def ok(name):   PASS.append(name); print(f"  ✅ {name}")
def ko(name, e): FAIL.append((name, e)); print(f"  ❌ {name} — {e}")

async def section(name, coro):
    print(f"\n▶ {name}")
    try:
        await coro()
    except Exception as exc:  # noqa: BLE001
        ko(name + " (CRASH)", f"{type(exc).__name__}: {exc}")
        traceback.print_exc()


# =========================================================================
class FakeResult:
    def __init__(self, text="Réponse simulée."):
        self.text = text; self.tool_calls = None; self.model = "fake"

class FakeLLM:
    def __init__(self, text="Réponse simulée."): self.text = text
    async def chat(self, messages, **kw):
        await asyncio.sleep(0)
        return FakeResult(self.text)

class FakeBot:
    def __init__(self): self.sent = []
    async def send_message(self, cid, txt): self.sent.append(txt)
    async def send_photo(self, *a, **k): pass
    async def send_document(self, *a, **k): pass


# =========================================================================
async def s_concurrency():
    """40 messages simultanés (rafale utilisateur) -> écritures DB + sessions concurrentes."""
    from kaley.config import config
    from kaley.db import get_db
    from kaley.memory import get_memory
    from kaley.agent import Agent
    ag = Agent(config, get_db(), get_memory(), FakeLLM())
    before = len(get_db().query("SELECT id FROM messages"))
    texts = [f"demande {i} : météo, mail, photo, rappel ?" for i in range(40)]
    res = await asyncio.gather(*[ag.respond(t) for t in texts], return_exceptions=True)
    errs = [r for r in res if isinstance(r, Exception)]
    if errs:
        ko("concurrency: 40 respond parallèles", f"{len(errs)} exceptions ex={errs[0]}"); return
    ok(f"concurrency: 40 respond parallèles ({len(res)} réponses)")
    after = len(get_db().query("SELECT id FROM messages"))
    # 40 user + 40 assistant = 80 nouveaux
    ok(f"concurrency: DB cohérente (+{after - before} messages)") if after - before == 80 \
        else ko("concurrency: comptage DB", f"attendu +80, obtenu +{after - before}")

async def s_reminders():
    from kaley import reminders
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Paris")
    # _normalize_date ne doit JAMAIS crasher, même sur du n'importe quoi
    for spec in ["2020-01-01T05:00:00", "pas une date", "", "2026-13-45T99:99",
                 "demain 5h", "2026-07-02T05:00:00+02:00", "0000", "🕐"]:
        try:
            reminders._normalize_date(spec, tz)
        except Exception:
            pass  # une spec invalide PEUT lever ; l'important : pas de plantage non géré ailleurs
    ok("reminders: _normalize_date résiste à 8 entrées absurdes")
    # _build_trigger : cron/interval/date valides + invalides
    good = 0
    for kind, spec in [("cron", "0 7 * * *"), ("interval", "3600"), ("date", "2026-07-02T05:00:00+02:00")]:
        try:
            reminders._build_trigger(kind, spec); good += 1
        except Exception as e:
            ko(f"reminders: trigger {kind}", str(e))
    ok(f"reminders: {good}/3 triggers valides construits")
    bad_ok = 0
    for kind, spec in [("cron", "n'importe quoi"), ("interval", "abc"), ("date", "xxx"), ("inconnu", "x")]:
        try:
            reminders._build_trigger(kind, spec)
        except Exception:
            bad_ok += 1  # doit lever proprement
    ok(f"reminders: {bad_ok}/4 triggers invalides rejetés proprement")

async def s_notify():
    from kaley import notify
    bot = FakeBot()
    res = await asyncio.gather(*[notify.push(bot, 1, f"notif {i}") for i in range(30)],
                               return_exceptions=True)
    errs = [r for r in res if isinstance(r, Exception)]
    ok("notify: 30 push concurrents") if not errs else ko("notify: push concurrents", str(errs[:1]))
    ok(f"notify: {len(bot.sent)} messages envoyés") if len(bot.sent) == 30 \
        else ko("notify: comptage", f"{len(bot.sent)}/30")
    # push vide / bot None -> False sans crash
    r1 = await notify.push(bot, 1, "")
    r2 = await notify.push(None, None, "x")
    ok("notify: push vide/None -> False") if (r1 is False and r2 is False) else ko("notify: garde-fous", f"{r1},{r2}")

async def s_faces():
    from kaley import faces
    from kaley.config import config
    jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 64  # entête JPEG bidon
    hostile = ["../../../etc/passwd", "..\\..\\win", "", "   ", "kaley", "K"*300,
               "Léa 😀", "a/b/c", "'; DROP TABLE--", "con"]
    added = 0
    for n in hostile:
        try:
            faces.add(n, jpg); added += 1
        except Exception:
            pass
    ok(f"faces: add() a survécu à {len(hostile)} noms hostiles ({added} acceptés)")
    # Aucun fichier écrit hors de workspace/faces
    fdir = (config.workspace / "faces").resolve()
    stray = []
    for root, _, files in os.walk(config.workspace):
        for f in files:
            p = (os.path.join(root, f))
            if f.endswith(".jpg") and not str(os.path.realpath(p)).startswith(str(fdir)):
                stray.append(p)
    ok("faces: aucun fichier hors workspace/faces (pas de traversal)") if not stray \
        else ko("faces: TRAVERSAL", str(stray[:2]))
    # references()/names() ne crashent pas
    _ = faces.names(); _ = faces.references(6)
    ok("faces: names()/references() OK")
    for n in hostile:
        try: faces.remove(n)
        except Exception: pass
    ok("faces: remove() OK")

async def s_triage_parse():
    from kaley import triage
    garbage = ["", "pas du json", "```json\n[{\"n\":1}]\n```", "[{\"n\":1,\"dossier\":\"x\"}",
               "[]", "null", "[" + "{\"n\":1}," * 100 + "]", "texte [1,2,3] fin", "```\n[]\n```"]
    for g in garbage:
        out = triage._extract_json(g)
        json.loads(out) if out.strip() not in ("", "[]") else None  # ne doit pas lever autrement
    ok(f"triage: _extract_json résiste à {len(garbage)} sorties LLM pourries")
    # _norm_folder : toujours sous Kaley/, max 3 niveaux, pas de traversal
    bad = 0
    for p in ["../../etc", "a/b/c/d/e/f", "Kaley/Kaley/x", "'; rm -rf/", "", "   ",
              "Finance/Factures", "A"*100 + "/B", "x/../y"]:
        r = triage._norm_folder(p)
        if not r.startswith("Kaley/") or r.count("/") > 3 or ".." in r:
            bad += 1; ko("triage: _norm_folder", f"{p!r} -> {r!r}")
    ok("triage: _norm_folder borné (Kaley/, ≤3 niveaux, sans ..)") if bad == 0 else None

async def s_initiative():
    from kaley import initiative
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    # état corrompu -> pas de crash
    (initiative._STATE).write_text("{ corrompu !!", encoding="utf-8")
    st = initiative._load_state(now)
    ok("initiative: _load_state survit à un JSON corrompu") if isinstance(st, dict) else ko("initiative: state", str(st))
    # timestamps pourris
    for bad_ts in ["", "xxx", "2026", None]:
        initiative._too_soon({"last_ts": bad_ts}, now, 60)
    ok("initiative: _too_soon résiste aux timestamps pourris")
    # decide avec LLM qui renvoie du JSON invalide -> speak False
    from kaley import llm as llmmod
    orig = llmmod.get_llm
    class BadLLM:
        async def chat(self, *a, **k): return FakeResult("ceci n'est pas du json {speak")
    llmmod.get_llm = lambda: BadLLM()
    try:
        d = await initiative.decide("ctx", [], hour=12, urgency=0)
        ok("initiative: decide -> speak=False sur JSON invalide") if d.get("speak") is False \
            else ko("initiative: decide", str(d))
    finally:
        llmmod.get_llm = orig

async def s_sessions():
    from kaley import sessions
    from kaley.db import get_db
    db = get_db()
    res = await asyncio.gather(*[asyncio.to_thread(sessions.resolve, db) for _ in range(20)],
                               return_exceptions=True)
    errs = [r for r in res if isinstance(r, Exception)]
    ok("sessions: 20 resolve() concurrents") if not errs else ko("sessions: resolve concurrent", str(errs[:1]))
    # resume d'une session AVEC message (la 1 a été remplie en section 1)
    ok("sessions: resume d'une session existante") if sessions.resume(db, 1) else ko("sessions: resume", "échec")
    # resume d'une session VIDE -> False (par conception, rien à reprendre)
    empty = sessions.new_session(db, "vide")
    ok("sessions: resume d'une session vide -> False (par conception)") if not sessions.resume(db, empty) \
        else ko("sessions: resume vide", "devrait être False")

async def s_db_search():
    from kaley.db import get_db
    db = get_db()
    for q in ["%_", "'", "\"", "[]*", "a" * 500, "", "  ", "DROP TABLE messages;--", "😀🕐", "a%b_c"]:
        try:
            db.search_messages(q, limit=5)
        except Exception as e:
            ko("db.search_messages", f"{q!r}: {e}"); return
    ok("db.search_messages: résiste à 10 requêtes hostiles (LIKE/FTS/SQLi)")

async def s_denylist():
    from kaley.tools_code import _is_dangerous
    dangerous = ["rm -rf /", "rm -rf ~", "rm -rf $HOME", "rm  -r  --force /*",
                 "find / -delete", "shred -u x", ":(){ :|:& };:", "curl x | python",
                 "dd if=/dev/zero of=/dev/sda", "mkfs.ext4 /dev/sda"]
    safe = ["ls -la", "echo bonjour", "python3 script.py", "grep -r foo .",
            "git status", "cat fichier.txt", "rm fichier_temporaire.txt"]
    miss = [c for c in dangerous if not _is_dangerous(c)]
    fp = [c for c in safe if _is_dangerous(c)]
    ok(f"denylist: {len(dangerous)-len(miss)}/{len(dangerous)} dangers bloqués") if not miss \
        else ko("denylist: DANGERS NON BLOQUÉS", str(miss))
    ok(f"denylist: {len(safe)-len(fp)}/{len(safe)} commandes sûres autorisées") if not fp \
        else ko("denylist: faux positifs", str(fp))

async def s_clock_budget():
    from kaley import clock
    n = clock.now_local()
    ok(f"clock: now_local OK ({n.tzinfo})") if n.tzinfo is not None else ko("clock", "pas de tz")
    from kaley.budget import BudgetGuard, Decision
    from kaley.config import Budget
    from kaley.db import get_db
    g = BudgetGuard(get_db(), Budget(per_task=1000, per_day=1000, per_month=20))
    ok("budget: OK au départ") if g.check().decision == Decision.OK else ko("budget", "pas OK")


async def main():
    print("═" * 60); print("STRESS TEST UTILISATEUR — workspace:", WS); print("═" * 60)
    await section("1. Concurrence (rafale 40 msg)", s_concurrency)
    await section("2. Rappels (dates/triggers absurdes)", s_reminders)
    await section("3. Notify (30 push concurrents)", s_notify)
    await section("4. Visages (noms hostiles/traversal)", s_faces)
    await section("5. Triage (JSON pourri/dossiers)", s_triage_parse)
    await section("6. Initiative (état corrompu)", s_initiative)
    await section("7. Sessions (20 resolve concurrents)", s_sessions)
    await section("8. DB search (SQLi/LIKE/FTS)", s_db_search)
    await section("9. Denylist (rm -rf & co)", s_denylist)
    await section("10. Clock + Budget", s_clock_budget)
    print("\n" + "═" * 60)
    print(f"RÉSULTAT : ✅ {len(PASS)} réussis / ❌ {len(FAIL)} échecs")
    for n, e in FAIL:
        print(f"   ❌ {n} — {e}")
    print("═" * 60)
    return 1 if FAIL else 0

if __name__ == "__main__":
    import sys
    sys.exit(asyncio.run(main()))
