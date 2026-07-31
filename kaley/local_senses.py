# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Sens LOCAUX — STT (voix) et OCR (texte d'image) sur la machine.

Réutilise les couches locales du module Kaley_Guard (faster-whisper, Tesseract)
SANS alourdir le venv principal : appel par sous-processus du venv dédié
``Kaley_Guard/.venv``. L'audio et l'image ne quittent pas la machine.

Dégradation propre : venv absent, dépendance manquante, timeout → ``None``,
et l'appelant garde son chemin habituel (cloud). Kill-switch global :
``KALEY_LOCAL_SENSES=0``.
"""
from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger("kaley.local_senses")

_ROOT = Path(__file__).resolve().parent.parent
_GUARD_DIR = _ROOT / "Kaley_Guard"
_GUARD_PY = _GUARD_DIR / ".venv" / "bin" / "python"

# Cache de disponibilité par sens ("stt"/"ocr") : None = pas encore sondé.
_AVAILABLE: dict[str, bool] = {}

_PROBE = {
    "stt": "import faster_whisper",
    "ocr": "import pytesseract, PIL",
}


def _enabled() -> bool:
    return os.environ.get("KALEY_LOCAL_SENSES", "1").strip() != "0"


def available(kind: str) -> bool:
    """True si le sens local `kind` est utilisable (venv Guard + dépendance)."""
    if not _enabled() or not _GUARD_PY.exists():
        return False
    if kind not in _AVAILABLE:
        try:
            r = subprocess.run([str(_GUARD_PY), "-c", _PROBE[kind]],
                               capture_output=True, timeout=30)
            _AVAILABLE[kind] = (r.returncode == 0)
        except Exception:  # noqa: BLE001
            _AVAILABLE[kind] = False
        log.info("Sens local %s : %s", kind,
                 "disponible" if _AVAILABLE[kind] else "absent")
    return _AVAILABLE[kind]


def _run_guard(code: str, payload: bytes, suffix: str, timeout: int) -> str | None:
    """Écrit `payload` en tmp, exécute `code` (argv[1] = chemin) dans le venv
    Guard, renvoie stdout strippé (None si échec/vide)."""
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp.write(payload)
        tmp.close()
        env = dict(os.environ)
        # « small » : seul modèle fiable en français (base délire) ; en cache local.
        env.setdefault("KG_STT_MODEL", "small")
        r = subprocess.run(
            [str(_GUARD_PY), "-c", code, tmp.name],
            capture_output=True, text=True, timeout=timeout,
            cwd=str(_GUARD_DIR), env=env,
        )
        if r.returncode != 0:
            log.warning("Sens local KO (rc=%s) : %s", r.returncode,
                        (r.stderr or "")[-200:])
            return None
        out = (r.stdout or "").strip()
        return out or None
    except subprocess.TimeoutExpired:
        log.warning("Sens local : timeout (%ss)", timeout)
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("Sens local : %s", type(exc).__name__)
        return None
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


# Un SEUL STT à la fois : chaque transcription pèse ~800 Mo (whisper small) —
# deux en parallèle sur une petite VM = risque OOM. Les appels concurrents
# attendent leur tour (le timeout du sous-processus borne l'attente).
_STT_LOCK = __import__("threading").Lock()


def transcribe_local(audio: bytes, suffix: str = ".oga") -> str | None:
    """Note vocale → texte, 100 % en local (faster-whisper). None si indispo.
    Bloquant (chargement modèle + transcription) : appeler via asyncio.to_thread."""
    if not audio or not available("stt"):
        return None
    code = ("import sys; sys.path.insert(0, '.'); "
            "from kaley_guard import stt; "
            "sys.stdout.write(stt.transcribe(sys.argv[1]))")
    with _STT_LOCK:
        return _run_guard(code, audio, suffix, timeout=240)


def ocr_local(image: bytes, suffix: str = ".jpg") -> str | None:
    """Image → texte EXACT (Tesseract local). None si indispo/vide.
    Bloquant : appeler via asyncio.to_thread."""
    if not image or not available("ocr"):
        return None
    code = ("import sys; sys.path.insert(0, '.'); "
            "from kaley_guard import ocr; "
            "sys.stdout.write(ocr.extract_text(open(sys.argv[1], 'rb').read()))")
    return _run_guard(code, image, suffix, timeout=90)
