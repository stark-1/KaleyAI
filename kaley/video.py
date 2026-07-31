# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Traitement vidéo de Kaley.

Telegram n'envoie pas de "compréhension vidéo" : on extrait nous-mêmes des
images-clés (pour la vision) et la bande son (pour la transcription) avec PyAV
(ffmpeg embarqué, pas de dépendance système). Le modèle vision analyse ensuite
les images + le texte de la bande son.
"""
from __future__ import annotations

import io


def extract_frames(data: bytes, n: int = 4, max_decode: int = 240) -> list[bytes]:
    """Renvoie n images JPEG réparties dans la vidéo."""
    out: list[bytes] = []
    try:
        import av
        container = av.open(io.BytesIO(data))
        vstream = container.streams.video[0]
        decoded = []
        for frame in container.decode(vstream):
            decoded.append(frame)
            if len(decoded) >= max_decode:
                break
        container.close()
        if not decoded:
            return []
        step = max(1, len(decoded) // n)
        for f in decoded[::step][:n]:
            img = f.to_image()
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            out.append(buf.getvalue())
    except Exception:
        return out
    return out


def extract_audio_wav(data: bytes, rate: int = 16000) -> bytes | None:
    """Extrait la bande son en WAV mono (pour la transcription). None si pas d'audio."""
    try:
        import av
        import numpy as np
        from kaley.voice import _pcm16_to_wav
        container = av.open(io.BytesIO(data))
        if not container.streams.audio:
            container.close()
            return None
        astream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        chunks = []
        for frame in container.decode(astream):
            for rf in resampler.resample(frame):
                chunks.append(rf.to_ndarray())
        container.close()
        if not chunks:
            return None
        pcm = np.concatenate(chunks, axis=1).astype("<i2").tobytes()
        return _pcm16_to_wav(pcm, rate=rate)
    except Exception:
        return None
