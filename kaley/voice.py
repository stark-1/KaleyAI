# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Vocal de Kaley — STT + TTS via OpenRouter (un seul fournisseur payant).

- STT : modele audio-in (Gemini Flash) -> transcription. Accepte directement
  l'opus des notes vocales Telegram, pas de conversion locale.
- TTS : modele audio-out (gpt-audio-mini) en streaming pcm16, qu'on emballe
  dans un conteneur WAV (envoye en audio Telegram).

Plus aucune dependance a l'API OpenAI directe : tout passe par la cle
OPENROUTER_API_KEY.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import struct

import httpx

from kaley.config import config

log = logging.getLogger("kaley.voice")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
TTS_SAMPLE_RATE = 24000  # pcm16 mono renvoye par gpt-audio-mini


def has_voice() -> bool:
    # Le vocal ne depend plus que d'OpenRouter.
    return config.has_llm


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {config.openrouter_api_key}",
        "HTTP-Referer": "https://github.com/stark-1/KaleyAI",
        "X-Title": "Kaley AI",
    }


async def transcribe(audio: bytes, filename: str = "voice.oga",
                     *, prefer_local: bool = True) -> str | None:
    """Note vocale -> texte.

    prefer_local=True (défaut — notes vocales Telegram, vidéos, micro) :
    LOCAL D'ABORD (faster-whisper via venv Kaley_Guard : l'audio ne quitte pas
    la machine, coût 0, ~1,6x la durée de l'audio sur ce CPU), cloud en secours.

    prefer_local=False (conversation vocale LIVE : la latence prime) : cloud
    d'abord, local en secours si le cloud est indisponible."""
    if not audio:
        return None
    from kaley import local_senses
    suffix = "." + (filename.rsplit(".", 1)[-1] if "." in filename else "oga")
    if prefer_local and local_senses.available("stt"):
        text = await asyncio.to_thread(local_senses.transcribe_local, audio, suffix)
        if text:
            return text
        # local KO -> on retombe sur le cloud sans bruit
    if not config.has_llm:
        if not prefer_local and local_senses.available("stt"):   # secours du live
            return await asyncio.to_thread(local_senses.transcribe_local, audio, suffix)
        return None
    low = filename.lower()
    fmt = ("mp3" if low.endswith((".mp3", ".mpeg", ".mpga"))
           else "wav" if low.endswith(".wav") else "opus")
    b64 = base64.b64encode(audio).decode("ascii")
    body = {
        "model": config.model_stt,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": "Transcris ce message vocal en texte brut, "
                                     "sans commentaire ni ponctuation ajoutee superflue."},
            {"type": "input_audio", "input_audio": {"data": b64, "format": fmt}},
        ]}],
    }
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
                resp = await client.post(OPENROUTER_URL, headers=_headers(), json=body)
                resp.raise_for_status()
                choices = resp.json().get("choices") or []
                if not choices:
                    break
                return (choices[0].get("message", {}).get("content") or "").strip()
        except (httpx.HTTPError, KeyError, IndexError, ValueError):
            if attempt == 2:
                break
            from kaley.backoff import backoff_delay
            await asyncio.sleep(backoff_delay(attempt, base=1.0, cap=8.0))
    # Cloud KO : dernier recours = STT local (utile surtout au live, qui était
    # parti cloud d'abord ; pour les notes vocales le local a déjà été tenté).
    if not prefer_local and local_senses.available("stt"):
        return await asyncio.to_thread(local_senses.transcribe_local, audio, suffix)
    return None


def _pcm16_to_opus(pcm: bytes, in_rate: int = TTS_SAMPLE_RATE) -> bytes | None:
    """pcm16 mono -> OGG/Opus (format des notes vocales Telegram).

    Encodage via PyAV (ffmpeg embarque dans le wheel, pas de dependance
    systeme). Renvoie None si PyAV indisponible -> repli WAV par l'appelant.
    """
    try:
        import io
        import av
        import numpy as np
    except Exception:  # noqa: BLE001 — PyAV absent
        return None
    container = None
    try:
        out = io.BytesIO()
        container = av.open(out, mode="w", format="ogg")
        stream = container.add_stream("libopus", rate=48000)
        stream.layout = "mono"
        resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
        frame = av.AudioFrame.from_ndarray(
            np.frombuffer(pcm, dtype=np.int16).reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = in_rate
        frame.pts = None
        for rf in resampler.resample(frame):
            for pkt in stream.encode(rf):
                container.mux(pkt)
        for pkt in stream.encode(None):
            container.mux(pkt)
        container.close()
        container = None
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001 — codec absent, buffer impair… → repli WAV
        log.warning("Encodage Opus échoué (%s) — repli WAV.", type(exc).__name__)
        return None
    finally:
        if container is not None:
            try:
                container.close()
            except Exception:  # noqa: BLE001
                pass


def _pcm16_to_wav(pcm: bytes, rate: int = TTS_SAMPLE_RATE) -> bytes:
    n = len(pcm)
    header = (b"RIFF" + struct.pack("<I", 36 + n) + b"WAVE" + b"fmt "
              + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
              + b"data" + struct.pack("<I", n))
    return header + pcm


def tts_voice() -> str:
    """Voix TTS de Kaley — KALEY_TTS_VOICE prime ; défaut « coral » (voix
    féminine chaleureuse de gpt-audio-mini ; autres féminines : shimmer, sage)."""
    return os.environ.get("KALEY_TTS_VOICE", "").strip() or "coral"


async def synthesize(text: str, voice: str | None = None) -> bytes | None:
    """Texte -> note vocale OGG/Opus via TTS streaming OpenRouter.

    L'audio streame n'existe qu'en pcm16 ; on encode en Opus (note vocale
    Telegram). Repli WAV si l'encodage Opus echoue.
    """
    if not config.has_llm or not text.strip():
        return None
    body = {
        "model": config.model_tts,
        "modalities": ["text", "audio"],
        "audio": {"voice": voice or tts_voice(), "format": "pcm16"},
        "stream": True,
        "messages": [{"role": "user", "content":
                      "Lis ce texte a voix haute, tel quel, sans rien ajouter :\n\n" + text[:4000]}],
    }
    for attempt in range(3):
        chunks: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
                async with client.stream("POST", OPENROUTER_URL,
                                         headers=_headers(), json=body) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        raise httpx.HTTPError(f"status {resp.status_code}")
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        payload = line[6:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            data = json.loads(payload)
                        except json.JSONDecodeError:
                            continue
                        # choices peut être une liste VIDE (chunk final d'usage
                        # OpenRouter) : le défaut [{}] ne joue que si la clé manque.
                        choices = data.get("choices") or [{}]
                        au = (choices[0].get("delta", {}) or {}).get("audio")
                        if au and au.get("data"):
                            chunks.append(au["data"])
            if chunks:
                pcm = base64.b64decode("".join(chunks))
                # Encodage Opus dans un thread (CPU) ; repli WAV si indispo.
                opus = await asyncio.to_thread(_pcm16_to_opus, pcm)
                return opus if opus is not None else _pcm16_to_wav(pcm)
            return None
        except httpx.HTTPError:
            if attempt == 2:
                return None
            from kaley.backoff import backoff_delay
            await asyncio.sleep(backoff_delay(attempt, base=1.0, cap=8.0))
    return None


def clean_for_speech(text: str) -> str:
    """Retire le markdown et le tag modele avant la synthese vocale."""
    import re
    text = re.sub(r"\n*_\([^)]*\)_\s*$", "", text)
    text = re.sub(r"[*_`#]", "", text)
    return text.strip()
