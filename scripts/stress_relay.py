# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS TEST « appel temps réel » (ConversationRelay) — pont + TwiML.

Hors réseau : le pont RelayBridge est testé avec un cerveau et un envoi
factices ; les TwiML (temps réel, classique, repli) sont vérifiés en texte.

Usage : .venv/bin/python scripts/stress_relay.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="kaley_stress_relay_")
os.environ["KALEY_WORKSPACE"] = _TMP
os.environ["TELEPHONY_PUBLIC_URL"] = "https://exemple.ts.net"
os.environ["TELEPHONY_WS_TOKEN"] = "jeton-test-123"
os.environ["TELEPHONY_RELAY_TTS_PROVIDER"] = "ElevenLabs"
os.environ["KALEY_CALL_REALTIME"] = "1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kaley.telephony.server import RelayBridge, _gather_twiml, _relay_twiml  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f" — {detail}" if detail and not cond else ""))


async def main() -> int:
    print(f"Workspace isolé : {_TMP}")

    print("\n[1] Pont : prompt → cerveau → réponse texte + miroir Telegram")
    sent, mirrored, asked = [], [], []

    async def fake_reason(text):
        asked.append(text)
        return "Oui, ta réunion est à 14 heures."

    async def fake_send(payload):
        sent.append(payload)

    b = RelayBridge(reason=fake_reason, send=fake_send, mirror=mirrored.append)
    await b.handle({"type": "setup", "sessionId": "VXabcdef"})
    check("setup : rien envoyé", sent == [])
    await b.handle({"type": "prompt", "voicePrompt": "À quelle heure ma réunion ?", "lang": "fr-FR"})
    check("cerveau appelé avec la transcription", asked == ["À quelle heure ma réunion ?"])
    check("réponse envoyée en token final",
          sent == [{"type": "text", "token": "Oui, ta réunion est à 14 heures.", "last": True}], str(sent))
    check("miroir Telegram alimenté", len(mirrored) == 1 and "14 heures" in mirrored[0])

    print("\n[2] Pont : robustesse")
    n = len(sent)
    await b.handle({"type": "interrupt", "utteranceUntilInterrupt": "Oui, ta réu"})
    check("interruption : rien à renvoyer", len(sent) == n)
    await b.handle({"type": "prompt", "voicePrompt": "   "})
    check("prompt vide ignoré", len(sent) == n)
    await b.handle({"type": "dtmf", "digit": "5"})
    await b.handle({"machin": "inconnu"})
    check("messages inconnus ignorés sans planter", len(sent) == n)
    check("compteur de tours exact", b.calls == 1)

    print("\n[3] TwiML temps réel")
    t = _relay_twiml()
    check("ConversationRelay présent", "<ConversationRelay" in t)
    check("URL wss + jeton", 'url="wss://exemple.ts.net/relay?tok=jeton-test-123"' in t, t)
    check("français + interruptible", 'language="fr-FR"' in t and 'interruptible="any"' in t)
    check("voix ElevenLabs", 'ttsProvider="ElevenLabs"' in t)
    check("accueil avec état", "welcomeGreeting=" in t and "coute" in t)
    check("repli branché", 'action="/voice/fallback"' in t)

    print("\n[3b] Correctifs revue : guillemets sûrs + garde de config")
    os.environ["TELEPHONY_OWNER_INTRO"] = 'Ici "Kaley".'
    t2 = _relay_twiml()
    check("guillemet dans l'intro → attribut XML sain (quoteattr)",
          'welcomeGreeting=\'' in t2 or "&quot;" in t2, t2[:200])
    del os.environ["TELEPHONY_OWNER_INTRO"]
    from kaley.telephony.server import _realtime_ok
    check("config complète → temps réel OK", _realtime_ok() is True)
    old = os.environ.pop("TELEPHONY_WS_TOKEN")
    check("jeton absent → repli classique direct (pas de boucle d'échec)", _realtime_ok() is False)
    os.environ["TELEPHONY_WS_TOKEN"] = old

    print("\n[4] TwiML classique (et repli)")
    g = _gather_twiml()
    check("Gather + reconnaissance fr", '<Gather input="speech"' in g and 'language="fr-FR"' in g)
    check("intro courte propriétaire", "Ici " in g and "coute" in g)

    print(f"\n{'=' * 60}\nRÉSULTAT : {len(PASS)} ✅ / {len(FAIL)} ❌")
    if FAIL:
        print("Échecs :", ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
