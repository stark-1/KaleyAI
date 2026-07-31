# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STT local (Palier 2) — protéger la VOIX avant le cloud.

Quand on parle, l'audio brut part au service de transcription cloud (STT). Parade
LOCALE : transcrire SUR LA MACHINE (faster-whisper), puis passer le transcript au
détecteur comme n'importe quel texte. L'audio ne quitte jamais la machine.

OPTIONNEL, dégradation propre : sans faster-whisper, `available()` est False et
rien ne casse (la règle « ne pas dicter un secret » reste le filet). Le modèle est
chargé paresseusement, une seule fois.

Env : KG_STT_MODEL (défaut « small »), KG_STT_DEVICE (défaut « cpu »),
KG_STT_LANG (défaut « fr »).
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger("kaley_guard.stt")

_MODEL = None
_STATE: str | None = None


def _cfg() -> tuple[str, str, str]:
    return (os.environ.get("KG_STT_MODEL", "").strip() or "small",
            os.environ.get("KG_STT_DEVICE", "").strip() or "cpu",
            os.environ.get("KG_STT_LANG", "").strip() or "fr")


def available() -> bool:
    """True si faster-whisper est importable (le modèle se télécharge au 1er usage)."""
    global _STATE
    if _STATE is None:
        try:
            import faster_whisper  # noqa: F401
            _STATE = "ok"
        except Exception:  # noqa: BLE001 — dépendance absente = dégradation propre
            _STATE = "absent"
    return _STATE == "ok"


def _model():
    global _MODEL
    if _MODEL is None and available():
        from faster_whisper import WhisperModel
        name, device, _ = _cfg()
        _MODEL = WhisperModel(name, device=device, compute_type="int8")
        log.info("STT local chargé (whisper %s, %s)", name, device)
    return _MODEL


def transcribe(audio_path_or_bytes) -> str:
    """Transcrit un audio (chemin ou bytes) EN LOCAL. '' si STT indisponible/échec.
    Accepte un chemin de fichier (recommandé) ; des bytes sont écrits en tmp."""
    if not available() or not audio_path_or_bytes:
        return ""
    import tempfile
    tmp = None
    try:
        path = audio_path_or_bytes
        if isinstance(audio_path_or_bytes, (bytes, bytearray)):
            tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            tmp.write(audio_path_or_bytes)
            tmp.close()
            path = tmp.name
        _, _, lang = _cfg()
        segments, _info = _model().transcribe(str(path), language=lang, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("STT échoué (%s)", type(exc).__name__)
        return ""
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass


def screen(audio_path_or_bytes, vault_items: list[dict] | None = None,
           profile: str = "standard", use_ner: bool = False) -> dict:
    """Transcrit puis détecte EN LOCAL : {text, findings, sensitive}. N'envoie rien."""
    from kaley_guard.detect import detect, dedup_longest
    text = transcribe(audio_path_or_bytes)
    if not text:
        return {"text": "", "findings": [], "sensitive": False}
    hits = detect(text, vault_items or [], profile)
    if use_ner:
        try:
            from kaley_guard.detect_ner import detect_ner
            hits = hits + detect_ner(text)
        except Exception:  # noqa: BLE001
            pass
    hits = dedup_longest(hits)
    return {"text": text, "findings": hits, "sensitive": bool(hits)}
