# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Démasquage de FLUX — restituer à la volée sans jamais couper un pseudonyme.

Un pseudonyme `[[IBAN_1]]` peut arriver coupé en deux chunks SSE (`…[[IB` puis
`AN_1]]…`). Le StreamUnmasker émet tout ce qui est sûr et RETIENT une éventuelle
amorce de pseudonyme en fin de tampon jusqu'à ce qu'elle se referme (ou s'avère
ne pas en être un). Fail-safe : au pire, un pseudonyme reste tel quel — aucune
fuite possible par ce chemin.
"""
from __future__ import annotations

_MAX_PH = 48   # plus long pseudonyme plausible « [[KIND_n]] »


class StreamUnmasker:
    def __init__(self, table: dict[str, str]):
        self.table = table
        self.buf = ""

    def feed(self, chunk: str) -> str:
        """Ingère un morceau, renvoie ce qui peut être émis démasqué."""
        self.buf += chunk
        if "[[" in self.buf:
            for ph, real in self.table.items():
                if ph in self.buf:
                    self.buf = self.buf.replace(ph, real)
        hold = 0
        i = self.buf.rfind("[[")
        if i != -1 and "]]" not in self.buf[i:]:
            # amorce ouverte en fin de tampon : on la retient (sauf si trop
            # longue pour être un pseudonyme — alors c'est du texte normal)
            if len(self.buf) - i <= _MAX_PH:
                hold = len(self.buf) - i
        elif self.buf.endswith("["):
            hold = 1
        cut = len(self.buf) - hold
        out, self.buf = self.buf[:cut], self.buf[cut:]
        return out

    def flush(self) -> str:
        """Fin de flux : vide le tampon (amorce jamais refermée = texte normal)."""
        out, self.buf = self.buf, ""
        return out
