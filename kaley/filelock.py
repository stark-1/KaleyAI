# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Verrou fichier INTER-PROCESS (flock) — protège les petits états JSON du
workspace partagés entre cerveau / téléphonie / dashboard (revue 16/08 bis :
les lire-modifier-écrire concurrents perdaient des mises à jour)."""
from __future__ import annotations

import fcntl
import time
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def flock(path: Path, timeout: float = 2.0):
    """Verrou exclusif sur `path`.lock. Best-effort : au-delà du timeout on
    CONTINUE sans verrou (un état légèrement périmé vaut mieux qu'un blocage)."""
    lock_path = Path(str(path) + ".lock")
    fd = None
    acquired = False
    try:
        fd = open(lock_path, "w")
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
        yield acquired
    finally:
        if fd is not None:
            if acquired:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            fd.close()
