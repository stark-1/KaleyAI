# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Dispatcher CLI : `python -m kaley <commande>`.

  setup   assistant de configuration interactif (nouvel utilisateur)
  run     démarre Kaley (équivalent de `python -m kaley.main`)

N'affecte PAS `python -m kaley.main` (utilisé par le service systemd), qui reste
le point d'entrée runtime direct.
"""
from __future__ import annotations

import sys

USAGE = "Usage : python -m kaley [setup|run]"


def main(argv: list[str] | None = None) -> int:
    # argv optionnel : permet le point d'entrée console `kaley …`
    # (setuptools appelle main() sans argument) autant que `python -m kaley`.
    if argv is None:
        argv = sys.argv[1:]
    cmd = argv[0] if argv else "setup"
    if cmd == "setup":
        from kaley.setup_wizard import run
        return run()
    if cmd in ("run", "start"):
        from kaley.main import main as run_main
        run_main()
        return 0
    if cmd in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    print(f"Commande inconnue : {cmd}\n{USAGE}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
