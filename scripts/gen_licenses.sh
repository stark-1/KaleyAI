#!/usr/bin/env bash
# Régénère THIRD_PARTY_LICENSES.md depuis l'environnement gelé (relevé EXHAUSTIF).
# À rejouer après tout changement de dépendances. Exige : pip install pip-licenses
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/pip-licenses --format=markdown --with-urls --output-file=THIRD_PARTY_LICENSES.md
echo "✅ THIRD_PARTY_LICENSES.md régénéré ($(.venv/bin/pip-licenses | tail -n +2 | wc -l) paquets)"
echo "⚠️ COPYLEFT à vérifier :"
.venv/bin/pip-licenses --format=plain | grep -iE "GPL|Artifex|MPL|EUPL" || echo "  (aucun)"
