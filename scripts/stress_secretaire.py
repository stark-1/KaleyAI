# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS TEST « secrétaire » — pression max sur les 5 nouveaux points.

Cible : engagements, brief du soir, routines mail, prépa RDV, rapport hebdo.
ISOLATION TOTALE : workspace temporaire (KALEY_WORKSPACE), LLM mocké (0 coût,
0 appel réseau), Gmail/Agenda/Drive factices, notifications capturées.
La prod n'est JAMAIS touchée.

Usage : .venv/bin/python scripts/stress_secretaire.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time

# --- ISOLATION AVANT TOUT IMPORT KALEY ---------------------------------------
_TMP = tempfile.mkdtemp(prefix="kaley_stress_")
os.environ["KALEY_WORKSPACE"] = _TMP
os.environ.setdefault("KALEY_TZ", "Europe/Paris")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kaley.config import config  # noqa: E402

assert str(config.workspace) == _TMP, f"ISOLATION RATÉE : {config.workspace}"

from kaley import brief_soir, engagements, meetingprep, notify, rapport_hebdo, routines  # noqa: E402
from kaley import google_auth, llm as llm_mod  # noqa: E402
from kaley.db import get_db  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f" — {detail}" if detail and not cond else ""))


# --- MOCKS --------------------------------------------------------------------
SENT: list[str] = []


async def fake_push(bot, chat_id, text: str) -> bool:
    SENT.append(text)
    return True


class FakeLLMResult:
    def __init__(self, text): self.text, self.cost = text, 0.0


class FakeLLM:
    def __init__(self, payload): self.payload = payload
    async def chat(self, *a, **k): return FakeLLMResult(self.payload)


class _Req:
    def __init__(self, data=None, fail=False):
        self._d, self._f = data if data is not None else {}, fail
    def execute(self):
        if self._f:
            raise RuntimeError("panne Gmail simulée")
        return self._d


class FakeGmail:
    """Gmail factice : recherche, modify (avec pannes ciblées), labels, drafts."""
    def __init__(self, msgs_per_query=5, fail_ids=()):
        self.n = msgs_per_query
        self.fail_ids = set(fail_ids)
        self.modified: list[str] = []
        self.q_count = 0
    def users(self): return self
    def messages(self): return self
    def labels(self): return self
    def threads(self): return self
    def list(self, **k):
        self.q_count += 1
        if "q" in k and "in:sent" in k.get("q", ""):
            return _Req({"messages": []})
        if "userId" in k and "q" not in k and "maxResults" not in k:
            return _Req({"labels": [{"id": "L1", "name": "Kaley/Test"}]})
        base = abs(hash(k.get("q", ""))) % 100000
        cap = int(k.get("maxResults", self.n) or self.n)   # comme le vrai Gmail
        return _Req({"messages": [{"id": f"m{base}_{i}", "threadId": f"t{base}_{i}"}
                                  for i in range(min(self.n, cap))]})
    def get(self, **k):
        return _Req({"id": k.get("id"), "payload": {"headers": [
            {"name": "From", "value": "Test <test@x.com>"},
            {"name": "Subject", "value": "Sujet test"}]}, "snippet": "extrait"})
    def modify(self, **k):
        mid = k.get("id", "")
        if mid in self.fail_ids:
            return _Req(fail=True)
        self.modified.append(mid)
        return _Req({})
    def create(self, **k): return _Req({"id": "LNEW", "name": k.get("body", {}).get("name", "X")})


class FakeCalendar:
    def __init__(self, items): self.items = items
    def events(self): return self
    def list(self, **k): return _Req({"items": self.items})


class FakeDrive:
    def files(self): return self
    def list(self, **k): return _Req({"files": [{"name": "Doc lié.pdf", "modifiedTime": "2026-07-10T00:00:00Z"}]})


def wire_google(gmail=None, calendar=None, drive=None, configured=True):
    google_auth.is_configured = lambda: configured
    def _svc(name, ver):
        if name == "gmail" and gmail is not None: return gmail
        if name == "calendar" and calendar is not None: return calendar
        if name == "drive" and drive is not None: return drive
        raise RuntimeError(f"service {name} non mocké")
    google_auth.service = _svc


# ================================ TESTS ========================================

async def t1_engagements():
    print("\n━━ T1 ENGAGEMENTS — concurrence, dédup, injections ━━")
    db = get_db()

    # 1. 400 créations CONCURRENTES (uniques) — zéro erreur, zéro perte
    t0 = time.time()
    res = await asyncio.gather(*[
        engagements.engagement_noter("moi" if i % 2 else "eux", f"Personne{i}", f"tâche unique n°{i}")
        for i in range(400)], return_exceptions=True)
    errs = [r for r in res if isinstance(r, Exception)]
    n = db.query_one("SELECT COUNT(*) AS n FROM commitments")["n"]
    check("400 créations concurrentes sans exception", not errs, str(errs[:2]))
    check("400/400 insérés (zéro perte)", n == 400, f"n={n}")
    print(f"     ({time.time() - t0:.2f}s pour 400)")

    # 2. 60 doublons EXACTS concurrents → 1 seul inséré
    await asyncio.gather(*[engagements.engagement_noter("eux", "Marc", "envoyer LE devis unique")
                           for _ in range(60)])
    dup = db.query_one("SELECT COUNT(*) AS n FROM commitments WHERE qui='Marc' "
                       "AND quoi='envoyer LE devis unique'")["n"]
    check("60 doublons concurrents → 1 seul suivi", dup == 1, f"n={dup}")

    # 3. Injections / unicode / débordements
    r1 = await engagements.engagement_noter("eux", "Rob'; DROP TABLE commitments;--", "l'apostrophe « ça » 🚀" * 40)
    ok_tables = db.query_one("SELECT COUNT(*) AS n FROM commitments") is not None
    r2 = await engagements.engagement_noter("n'importe quoi", "X", "direction invalide tolérée")
    r3 = await engagements.engagement_noter("moi", "", "")
    r4 = await engagements.engagement_noter("moi", "Y", "échéance pourrie", echeance="pas-une-date")
    check("injection SQL neutralisée (table intacte)", ok_tables and r1.startswith("Noté"))
    check("direction invalide → défaut 'moi'", r2.startswith("Noté"))
    check("engagement vide refusé proprement", "incomplet" in r3)
    check("échéance invalide tolérée (due=None)", r4.startswith("Noté"))

    # 4. Relance : dédup stricte sur 20 passages successifs
    SENT.clear()
    db.execute("UPDATE commitments SET created_at=datetime('now','-10 days')||'+00:00'")
    for _ in range(20):
        await engagements.run_once()
    total_lines = sum(t.count("•") for t in SENT)
    check("20 runs de relance → 1 seule vague (dédup 48 h)", len(SENT) == 1, f"envois={len(SENT)}")
    check("relance plafonnée à 8 lignes (anti-spam)", total_lines <= 8, f"lignes={total_lines}")

    # 5. Régler : doubles règlements, ids pourris
    row = db.query_one("SELECT id FROM commitments WHERE status='open' LIMIT 1")
    ok1 = await engagements.engagement_regler(row["id"])
    ok2 = await engagements.engagement_regler(row["id"])
    ok3 = await engagements.engagement_regler(999999)
    ok4 = await engagements.engagement_regler("abc")
    check("règlement OK puis double-règlement refusé", "✅" in ok1 and "déjà réglé" in ok2)
    check("id inexistant / invalide gérés", "introuvable" in ok3 and "invalide" in ok4)

    # 6. Extraction nocturne (LLM mocké) : insertion + dédup + JSON pourri
    llm_mod.get_llm = lambda: FakeLLM('bla {"engagements": [{"direction":"eux","qui":"Banque",'
                                      '"quoi":"valider le prêt","echeance":"2026-07-20"},'
                                      '{"direction":"moi","qui":"Marc","quoi":"envoyer LE devis unique"}]} bla')
    db.execute("INSERT INTO messages(ts, role, content) VALUES(datetime('now')||'+00:00','user','test')")
    r = await engagements.extract_from_today()
    check("extraction : 1 nouveau (l'autre dédupliqué contre l'existant)", r.get("extraits") == 1, str(r))
    llm_mod.get_llm = lambda: FakeLLM("PAS DU JSON DU TOUT {{{")
    r = await engagements.extract_from_today()
    check("extraction : LLM qui délire → 0 inséré, pas de crash",
          r.get("extraits") == 0 or "error" in r, str(r))


async def t2_brief_soir():
    print("\n━━ T2 BRIEF DU SOIR — volume extrême, dédup, aller-retour ━━")
    db = get_db()
    wire_google(configured=False)                      # Google down → dégradation
    db.execute("DELETE FROM alerts WHERE key LIKE 'briefsoir:%'")

    # 500 engagements en retard → propositions plafonnées, message borné
    db.execute("DELETE FROM commitments")
    for i in range(500):
        db.execute("INSERT INTO commitments(created_at, direction, qui, quoi, source) "
                   "VALUES(datetime('now','-9 days')||'+00:00', 'eux', ?, ?, 'conversation')",
                   (f"P{i}", f"chose {i}"))
    SENT.clear()
    r = await brief_soir.run_once(force=True)
    nprops = db.query_one("SELECT COUNT(*) AS n FROM brief_actions")["n"]
    check("Google down → brief envoyé quand même (dégradation)", r.get("envoyé") is True, str(r))
    # Sans Google (ni relance mail ni RDV), les engagements plafonnent à 5 (la 6e
    # place est réservée aux prépas de RDV) — c'est le design.
    check("500 retards → propositions plafonnées (5 ici, 6 max)",
          r.get("propositions") == 5 and nprops == 5,
          f"props={r.get('propositions')}, en base={nprops}")
    check("message de taille saine (< 1500 car.)", len(SENT[-1]) < 1500, f"len={len(SENT[-1])}")

    # Dédup quotidienne : 15 runs non forcés → 0 envoi de plus (déjà envoyé aujourd'hui)
    db.record_alert(f"briefsoir:{brief_soir._local_now().strftime('%Y-%m-%d')}")
    before = len(SENT)
    for _ in range(15):
        await brief_soir.run_once()
    check("15 runs même soir → 0 doublon", len(SENT) == before, f"envois +{len(SENT) - before}")

    # Aller-retour « fais 1 et 3 » : lecture + règlement + bornes
    txt = await brief_soir.actions_du_soir()
    ok_read = "1." in txt and "CONSIGNE" in txt
    r1 = await brief_soir.action_soir_regler(1)
    r3 = await brief_soir.action_soir_regler(3, "skipped")
    r99 = await brief_soir.action_soir_regler(99)
    rbad = await brief_soir.action_soir_regler("xyz")
    st = {r["num"]: r["status"] for r in db.query(
        "SELECT num, status FROM brief_actions WHERE batch_ts=(SELECT MAX(batch_ts) FROM brief_actions)")}
    check("actions_du_soir : lot numéroté + consignes lisibles", ok_read)
    check("« fais 1 et 3 » : statuts corrects en base",
          st.get(1) == "done" and st.get(3) == "skipped" and st.get(2) == "proposed", str(st))
    check("n° hors lot / invalide gérés", "Pas de proposition" in r99 and "invalide" in rbad)


async def t3_routines():
    print("\n━━ T3 ROUTINES — validation stricte, dédup, pannes, volume ━━")
    db = get_db()
    db.execute("DELETE FROM routines"); db.execute("DELETE FROM alerts WHERE key LIKE 'routine:%'")

    # 1. Liste blanche des actions : tout le reste REFUSÉ
    bads = ["supprimer", "envoyer:x", "label:", "brouillon:", "delete", "", "archiver; rm -rf"]
    refused = [await routines.routine_ajouter(f"bad{i}", "from:x", b) for i, b in enumerate(bads)]
    check("7 actions dangereuses/malformées → toutes refusées",
          all("refusée" in r or "faut un nom" in r for r in refused))
    n = db.query_one("SELECT COUNT(*) AS n FROM routines")["n"]
    check("aucune routine créée par les refus", n == 0, f"n={n}")

    # 2. Création valide + doublon de nom refusé
    r1 = await routines.routine_ajouter("news", "from:newsletter@x.com", "archiver")
    r2 = await routines.routine_ajouter("news", "from:autre", "archiver")
    check("création valide + doublon de nom refusé", "créée" in r1 and "existe déjà" in r2)

    # 3. Exécution : 40 mails, cap 15/passage, dédup au 2e run, panne sur 3 ids
    gm = FakeGmail(msgs_per_query=40)
    # ids EXACTEMENT comme routines les verra (même requête → même hash)
    q_reel = "in:inbox (from:newsletter@x.com) newer_than:3d"
    fail_ids = {m["id"] for m in
                FakeGmail(msgs_per_query=40).list(q=q_reel, maxResults=15).execute()["messages"][:3]}
    gm.fail_ids = fail_ids
    wire_google(gmail=gm, configured=True)
    os.environ["KALEY_ROUTINES_MAX"] = "15"
    r = await routines.run_once()
    check("cap respecté : 15 tentés − 3 pannes = 12 traités",
          r["traités"] == 12, f"traités={r['traités']}")
    gm.fail_ids = set()                                   # la panne est réparée
    r2nd = await routines.run_once()
    check("2e passage : les 3 ratés sont RATTRAPÉS (pas perdus)", r2nd["traités"] == 3,
          f"traités={r2nd['traités']}")
    r3rd = await routines.run_once()
    check("3e passage : dédup totale (0 retraité)", r3rd["traités"] == 0, f"traités={r3rd['traités']}")

    # 4. Volume : 100 routines actives d'un coup
    for i in range(100):
        db.execute("INSERT INTO routines(created_at, nom, motif, action) "
                   "VALUES(datetime('now'),?,?,'archiver')", (f"r{i}", f"from:sender{i}@x.com"))
    gm2 = FakeGmail(msgs_per_query=2)
    wire_google(gmail=gm2, configured=True)
    t0 = time.time()
    r = await routines.run_once()
    dt = time.time() - t0
    check("101 routines en un passage, zéro erreur", r["routines"] == 101, str(r))
    check(f"perf : {dt:.1f}s pour 101 routines (< 30 s)", dt < 30)

    # 5. Pause / suppression / ids pourris
    row = db.query_one("SELECT id FROM routines WHERE nom='news'")
    p = await routines.routine_supprimer(row["id"], pause=True)
    s = await routines.routine_supprimer(row["id"])
    bad = await routines.routine_supprimer(424242)
    check("pause → suppression → id inexistant gérés",
          "pause" in p and "supprimée" in s and "introuvable" in bad)


async def t4_meetingprep():
    print("\n━━ T4 PRÉPA RDV — 50 participants, pannes, dédup, à la demande ━━")
    db = get_db()
    ev = {"id": "EV1", "summary": "Comité stratégie 2027",
          "start": {"dateTime": "2026-07-17T14:00:00+00:00"},
          "location": "Salle A",
          "attendees": [{"email": f"p{i}@corp.com"} for i in range(50)] + [{"email": "marc@corp.com"}]}
    db.execute("DELETE FROM commitments")
    db.execute("INSERT INTO commitments(created_at, direction, qui, quoi, source) "
               "VALUES(datetime('now')||'+00:00','eux','marc@corp.com','rendre le rapport X','conversation')")

    # 1. Brief complet avec Gmail+Drive OK
    wire_google(gmail=FakeGmail(3), calendar=FakeCalendar([ev]), drive=FakeDrive(), configured=True)
    txt = await meetingprep._brief(ev)
    check("brief : 50 participants → affichage borné (5)", txt.count("@") <= 6 and "👥" in txt)
    check("brief : docs Drive liés présents", "Doc lié.pdf" in txt)
    check("brief : engagement du participant remonté", "rendre le rapport X" in txt)

    # 2. Pannes Gmail+Drive → brief quand même (dégradé, sans crash)
    class Boom:
        def __getattr__(self, _): raise RuntimeError("boom")
    google_auth.service = lambda n, v: Boom()
    txt = await meetingprep._brief(ev)
    check("Gmail+Drive en panne → brief dégradé livré", "Comité stratégie 2027" in txt)

    # 3. Dédup du job : 10 runs → 1 seule prépa envoyée
    wire_google(gmail=FakeGmail(2), calendar=FakeCalendar([ev]), drive=FakeDrive(), configured=True)
    db.execute("DELETE FROM alerts WHERE key LIKE 'prep:%'")
    SENT.clear()
    for _ in range(10):
        await meetingprep.run_once()
    check("10 runs → 1 seule prépa (dédup par événement)", len(SENT) == 1, f"envois={len(SENT)}")

    # 4. Journée entière ignorée ; à la demande : titre introuvable + Google off
    allday = {"id": "EV2", "summary": "Anniversaire", "start": {"date": "2026-07-18"}}
    wire_google(calendar=FakeCalendar([allday]), configured=True)
    SENT.clear()
    await meetingprep.run_once()
    check("événement 'journée entière' ignoré (pas de prépa minute)", len(SENT) == 0)
    r = await meetingprep.preparer_rdv("réunion qui n'existe pas")
    check("preparer_rdv : titre introuvable → réponse propre", "Aucun rendez-vous" in r)
    wire_google(configured=False)
    r = await meetingprep.preparer_rdv()
    check("preparer_rdv : Google off → message clair", "Google non connecté" in r)


async def t5_rapport():
    print("\n━━ T5 RAPPORT HEBDO — vide, volume 30k lignes, dédup ━━")
    db = get_db()

    # 1. Sur base quasi vide → pas de crash, texte cohérent
    txt = rapport_hebdo.build_report()
    check("rapport sur base minimale : construit sans crash", txt.startswith("📊"))

    # 2. VOLUME : 20 000 messages + 5 000 coûts + 2 000 alerts → < 3 s
    t0 = time.time()
    with db._conn:                                      # insert bulk rapide
        db._conn.executemany(
            "INSERT INTO messages(ts, role, content) VALUES(datetime('now','-2 days')||'+00:00',?,?)",
            [("user" if i % 2 else "assistant", f"msg {i}") for i in range(20000)])
        db._conn.executemany(
            "INSERT INTO costs(ts, model, cost_usd) VALUES(datetime('now','-1 day')||'+00:00',?,?)",
            [(f"model/x{i % 3}", 0.001) for i in range(5000)])
        db._conn.executemany(
            "INSERT INTO alerts(key, ts) VALUES(?, datetime('now','-1 day')||'+00:00')",
            [(f"triage:bulk{i}", ) for i in range(2000)])
    ins = time.time() - t0
    t0 = time.time()
    txt = rapport_hebdo.build_report()
    dt = time.time() - t0
    check(f"27k lignes ingérées ({ins:.1f}s) puis rapport en {dt:.2f}s (< 3 s)", dt < 3)
    import re as _re
    m = _re.search(r"(\d+) messages de toi", txt)
    check("le rapport reflète le volume (≥10000 messages de toi)",
          m is not None and int(m.group(1)) >= 10000, txt.splitlines()[1] if len(txt.splitlines()) > 1 else "")
    check("coûts agrégés présents (5.00 $)", "5.00 $" in txt)

    # 3. Dédup hebdomadaire : 10 envois → 1 seul
    SENT.clear()
    db.execute("DELETE FROM alerts WHERE key LIKE 'rapport:%'")
    for _ in range(10):
        await rapport_hebdo.run_once()
    check("10 runs même semaine → 1 seul envoi", len(SENT) == 1, f"envois={len(SENT)}")
    await rapport_hebdo.run_once(force=True)
    check("force=True passe outre la dédup (outil à la demande)", len(SENT) == 2)


async def t6_global():
    print("\n━━ T6 GLOBAL — tous les jobs EN MÊME TEMPS, 10 vagues ━━")
    wire_google(gmail=FakeGmail(3), calendar=FakeCalendar([]), drive=FakeDrive(), configured=True)
    errs = []
    t0 = time.time()
    for wave in range(10):
        res = await asyncio.gather(
            engagements.run_once(), brief_soir.run_once(), routines.run_once(),
            meetingprep.run_once(), rapport_hebdo.run_once(),
            engagements.engagement_noter("moi", f"G{wave}", f"vague {wave}"),
            asyncio.to_thread(rapport_hebdo.build_report),
            return_exceptions=True)
        errs += [r for r in res if isinstance(r, Exception)]
    check("10 vagues × 7 jobs concurrents : ZÉRO exception", not errs, str(errs[:3]))
    check(f"perf : {time.time() - t0:.1f}s pour 70 exécutions (< 60 s)", time.time() - t0 < 60)
    db = get_db()
    n = db.query_one("SELECT COUNT(*) AS n FROM commitments WHERE qui LIKE 'G%'")["n"]
    check("écritures concurrentes intactes (10/10)", n == 10, f"n={n}")


async def t7_guard_images():
    """Ce qui part VRAIMENT chez le fournisseur (audit 28/07).

    Deux fois de suite le même défaut a échappé aux tests : le caviardage était
    calculé puis JETÉ (proxy : `body["messages"]` jamais réassigné ; adaptateur :
    la liste renvoyée ignorée), pendant que le log annonçait « image caviardée ».
    Les tests d'alors interrogeaient le moteur EN DIRECT — qui, lui, rend bien la
    liste caviardée. On teste donc le seul point qui compte : les octets reçus à
    l'autre bout de `llm.chat`.
    """
    print("\n━━ T7 GUARD — l'image qui part au cloud est-elle caviardée ? ━━")
    import base64
    from kaley import guard, llm as llmmod
    guard._ensure_guard_path()          # rend kaley_guard importable (vendored ou installé)
    try:
        from kaley_guard import ocr
    except ImportError:
        check("Kaley_Guard absent — test d'images non applicable", True)
        return
    _av, _sc, _rd = ocr.available, ocr.screen, ocr.redact
    ocr.available = lambda: True
    ocr.screen = lambda raw, items=None, prof="standard", ner=False: {
        "sensitive": b"RIB_EN_CLAIR" in raw, "findings": [("FR7630006000011234567890189", "IBAN")]}
    ocr.redact = lambda raw, values: raw.replace(b"RIB_EN_CLAIR", b"XXXXXXXXXXXX")
    _mask, _lvl = guard.mask_messages, guard.level()
    guard.mask_messages = lambda m: (m, {})
    # ⚠️ NE PAS mocker _policy_exceptions (audit 28/07 — agents) : mon premier
    # test y mettait MaskingBlocked, un tuple qui n'existe PAS en réalité — et
    # masquait donc le vrai bug : MaskingBlocked levé pour une image tombait
    # dans le `except Exception` de llm.chat, qui CONTINUAIT sans masquage.
    # Le test doit exercer le tuple réel.
    try:
        guard.set_level(1)                                   # équivalent de /guard on
        du = "data:image/png;base64," + base64.b64encode(b"RIB_EN_CLAIR").decode()
        msgs = [{"role": "user", "content": [{"type": "text", "text": "c'est quoi ?"},
                                             {"type": "image_url", "image_url": {"url": du}}]}]
        recu = {}
        cli = llmmod.LLMClient.__new__(llmmod.LLMClient)
        async def capture(messages, **k):
            recu["m"] = messages
            return llmmod.LLMResult(text="ok", model="m", prompt_tok=1, completion_tok=1, cost=0.0)
        cli._chat_impl = capture
        await cli.chat(msgs)
        octets = base64.b64decode(recu["m"][0]["content"][1]["image_url"]["url"].split(",", 1)[1])
        check("image sensible : l'ORIGINAL ne part pas au cloud", b"RIB_EN_CLAIR" not in octets, repr(octets))
        check("image sensible : c'est la version CAVIARDÉE qui part", octets == b"XXXXXXXXXXXX", repr(octets))
        check("aucun effet de bord sur la liste de l'appelant",
              msgs[0]["content"][1]["image_url"]["url"] == du)
        # KG_IMAGE=block : l'envoi doit être REFUSÉ, le LLM jamais appelé
        ocr.redact = lambda raw, values: raw               # caviardage impossible
        appele = {"n": 0}
        async def jamais(messages, **k):
            appele["n"] += 1
            return llmmod.LLMResult(text="", model="m", prompt_tok=0, completion_tok=0, cost=0.0)
        cli._chat_impl = jamais
        refus = False
        try:
            await cli.chat([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": du}}]}])
        except guard.MaskingBlocked:
            refus = True
        check("caviardage impossible : envoi REFUSÉ, LLM jamais appelé", refus and appele["n"] == 0)
    finally:
        ocr.available, ocr.screen, ocr.redact = _av, _sc, _rd
        guard.mask_messages = _mask
        guard.set_level(_lvl)


async def main():
    print(f"🔥 STRESS SECRÉTAIRE — pression max (workspace isolé : {_TMP})")
    notify.push = fake_push                    # capture TOUTES les notifications
    llm_mod.get_llm = lambda: FakeLLM("{}")    # aucun appel LLM réel
    await t1_engagements()
    await t2_brief_soir()
    await t3_routines()
    await t4_meetingprep()
    await t5_rapport()
    await t6_global()
    await t7_guard_images()
    print(f"\n{'=' * 58}\nRÉSULTAT : {len(PASS)} PASS · {len(FAIL)} FAIL")
    if FAIL:
        print("Échecs :", *[f"\n  ❌ {f}" for f in FAIL])
    import shutil
    shutil.rmtree(_TMP, ignore_errors=True)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
