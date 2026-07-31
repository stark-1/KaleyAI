# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Benchmarks Kaley_Guard — chiffres REPRODUCTIBLES, zéro réseau.

Mesure sur la machine locale :
  - latence de masquage (règles seules) sur message court / 2 Ko / 10 Ko ;
  - latence de démasquage ;
  - latence NER (si spaCy présent) ;
  - latence OCR (si Tesseract présent, image générée localement) ;
  - latence STT (si faster-whisper présent, wav généré par espeak-ng si dispo).

Usage : python scripts/bench_guard.py [--json]
Les chiffres publiés dans docs/BENCHMARKS.md sortent de CE script.
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("KG_WORKSPACE", tempfile.mkdtemp(prefix="kg_bench_"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.engine import GuardEngine  # noqa: E402

N = 200          # itérations par mesure (médiane)
RESULTS: dict[str, str] = {}

SENSITIVE = ("Vire 850 € sur FR14 2004 1010 0505 0001 3M02 606, carte "
             "4974 1234 5678 9010, appelle le 06 12 34 56 78 et écris à "
             "jean.dupont@example.com — NIR 1 84 12 76 451 089 46.")
FILLER = ("Compte-rendu de réunion : les points abordés couvrent le planning, "
          "le budget prévisionnel et la répartition des tâches de l'équipe. ")


def bench(label: str, fn, n: int = N) -> float:
    fn()                                    # échauffement
    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000)
    med = statistics.median(times)
    p95 = sorted(times)[int(len(times) * 0.95)]
    RESULTS[label] = f"{med:.1f} ms (p95 {p95:.1f} ms)"
    print(f"  {label:<46} {RESULTS[label]}")
    return med


def main() -> None:
    print(f"── Benchmarks Kaley_Guard (médiane sur {N} itérations) ──")
    eng = GuardEngine(GuardConfig())

    def msgs(text):
        return [{"role": "user", "content": text}]

    short = SENSITIVE
    kb2 = (FILLER * 15)[:1800] + SENSITIVE          # ~2 Ko
    kb10 = (FILLER * 80)[:9800] + SENSITIVE         # ~10 Ko

    bench("masquage règles — message court (~230 o)", lambda: eng.mask_messages(msgs(short)))
    bench("masquage règles — 2 Ko", lambda: eng.mask_messages(msgs(kb2)))
    bench("masquage règles — 10 Ko", lambda: eng.mask_messages(msgs(kb10)))

    masked, used = eng.mask_messages(msgs(short))
    out_text = "réponse citant " + " puis ".join(used.keys())
    bench("démasquage — réponse type", lambda: eng.unmask_text(out_text, used))

    # NER (optionnel)
    try:
        from kaley_guard.detect_ner import detect_ner, available as _ner_available
        # ⚠️ detect_ner() renvoie [] SANS lever quand spaCy/le modèle manquent :
        # sans ce garde, on publierait « 0.0 ms » au lieu de « sauté » (audit 26/07).
        if not _ner_available():
            raise ImportError("spaCy/modèle FR absents")
        detect_ner("échauffement de Jean Dupont à Paris")
        bench("NER français (spaCy md) — message court",
              lambda: detect_ner("Rends visite à Sophie Martin chez Alstom à Lyon."), n=50)
    except Exception:
        RESULTS["NER"] = "non installé (extra [ner])"
        print("  NER : non installé — sauté")

    # OCR (optionnel)
    try:
        from PIL import Image, ImageDraw
        from kaley_guard import ocr
        if not ocr.available():
            raise RuntimeError
        img = Image.new("RGB", (1400, 300), "white")
        d = ImageDraw.Draw(img)
        d.text((30, 60), "IBAN : FR14 2004 1010 0505 0001 3M02 606", fill="black")
        d.text((30, 160), "Tel : 06 12 34 56 78", fill="black")
        import io
        buf = io.BytesIO()
        img.save(buf, "PNG")
        png = buf.getvalue()
        bench("OCR local (Tesseract) — image 1400×300", lambda: ocr.screen(png), n=20)
    except Exception:
        RESULTS["OCR"] = "non installé (extra [ocr])"
        print("  OCR : non installé — sauté")

    # STT (optionnel, 1 mesure — chargement modèle inclus puis à chaud)
    try:
        from kaley_guard import stt
        if not stt.available():
            raise RuntimeError
        wav = os.path.join(os.environ["KG_WORKSPACE"], "bench.wav")
        r = subprocess.run(["espeak-ng", "-v", "fr", "-s", "130", "-w", wav,
                            "Rappelle-moi de payer la facture demain matin."],
                           capture_output=True)
        if r.returncode != 0:
            raise RuntimeError
        stt.transcribe(wav)                              # échauffement (charge le modèle)
        t0 = time.perf_counter()
        stt.transcribe(wav)
        dt = (time.perf_counter() - t0)
        RESULTS["STT local (whisper small) — phrase ~3 s"] = f"{dt:.1f} s (modèle chargé)"
        print(f"  {'STT local (whisper small) — phrase ~3 s':<46} {dt:.1f} s (modèle chargé)")
    except Exception:
        RESULTS["STT"] = "non installé (extra [stt]) ou espeak-ng absent"
        print("  STT : non installé/espeak absent — sauté")

    if "--json" in sys.argv:
        print(json.dumps(RESULTS, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
