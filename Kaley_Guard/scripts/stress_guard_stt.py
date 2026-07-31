# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress STT (Palier 2) — protection de la VOIX (transcription LOCALE).

Autonome. Se SAUTE proprement si faster-whisper absent (dégradation propre).
On valide l'INTERFACE et la propriété clé (l'audio est transcrit en local, jamais
envoyé), pas l'exactitude (une voix de synthèse + petit modèle transcrivent mal ;
la vraie voix + modèle « small » sont bien meilleurs).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

os.environ.setdefault("KG_STT_MODEL", "base")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kaley_guard import stt  # noqa: E402

OK = KO = 0


def ck(name, cond, detail=""):
    global OK, KO
    OK, KO = OK + bool(cond), KO + (not cond)
    print(f"  {'✅' if cond else '❌'} {name}  {'' if cond else detail}")


if not stt.available():
    print("⚠️  STT indisponible (faster-whisper absent) — suite SAUTÉE (dégradation propre).")
    sys.exit(0)

print("── STT : dégradation & robustesse ──")
ck("transcribe('') → '' (pas de crash)", stt.transcribe("") == "")
ck("transcribe(bytes vides) → ''", stt.transcribe(b"") == "")
ck("screen('') → structure correcte", stt.screen("")["sensitive"] is False)
ck("transcribe(chemin bidon) → '' (échec géré)", stt.transcribe("/tmp/nexiste_pas_xyz.wav") == "")

print("\n── STT : pipeline voix → texte LOCAL → détection ──")
if shutil.which("espeak-ng"):
    wav = tempfile.mktemp(suffix=".wav")
    subprocess.run(["espeak-ng", "-v", "fr", "-s", "130", "-w", wav,
                    "Bonjour, ceci est un test de transcription locale"],
                   check=False, capture_output=True)
    r = stt.screen(wav, profile="standard")
    ck("transcription LOCALE produit du texte", bool(r["text"]), "(voix synthétique = approximatif)")
    ck("screen renvoie {text,findings,sensitive}",
       set(r) == {"text", "findings", "sensitive"})
    print(f"     transcript (approx) : {r['text'][:60]!r}")
    try:
        os.unlink(wav)
    except OSError:
        pass
else:
    print("  (espeak-ng absent : test de transcription sauté, interface validée ci-dessus)")

print("\n── propriété clé ──")
ck("l'audio est transcrit EN LOCAL (aucun appel réseau dans stt.py)",
   "http" not in open(os.path.join(os.path.dirname(__file__), "..", "kaley_guard", "stt.py")).read())

print(f"\n{'🎉' if not KO else '💥'} STRESS STT : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
