#!/usr/bin/env bash
# Installation PROPRE de Kaley sur une nouvelle machine Ubuntu 26.04 LTS.
# Dépendances système + venv + service systemd (24/7) + restauration de sa
# mémoire/contexte/secrets si un bundle de migration est présent.
#
# Préparer : cloner le dépôt, y déposer le bundle kaley_state-*.tar.gz.enc
# (bundle chiffré éventuel), puis :
#   bash scripts/install.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
USERNAME="$(id -un)"
echo "==> Kaley · installation (hôte: $(hostname), user: $USERNAME, dossier: $ROOT)"

# 1) OS
# shellcheck disable=SC1091
. /etc/os-release 2>/dev/null || true
if [ "${VERSION_ID:-}" != "26.04" ]; then
  echo "⚠️  Cible testée : Ubuntu 26.04 LTS (ici : ${PRETTY_NAME:-inconnu}). On continue quand même."
fi

# 2) Paquets système
echo "==> Paquets système (sudo requis)…"
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
  python3 python3-venv python3-dev build-essential \
  bubblewrap snapd libffi-dev libxml2-dev libxslt1-dev ca-certificates curl \
  git openssl dnsutils fonts-dejavu-core rsync \
  ffmpeg tesseract-ocr tesseract-ocr-fra
# ffmpeg : décodage audio/vidéo (voix, transcription).
# tesseract(-fra) : OCR — utile au pare-feu Kaley_Guard (optionnel côté KaleyAI).
# Navigateur agentique : Firefox snap -> fournit geckodriver à /snap/bin/geckodriver
if ! snap list firefox >/dev/null 2>&1; then
  echo "==> Firefox (snap)…"; sudo snap install firefox || echo "⚠️  Firefox snap KO (le navigateur de Kaley sera indispo)."
fi
# Node/npx : PLUS REQUIS depuis le dégraissage MCP (2026-07-21) — les serveurs
# node (fichiers, memory) doublonnaient les outils natifs et ont été retirés de
# la config par défaut. Si ta workspace/mcp.json référence encore un serveur
# npx, installe node : sudo apt-get install -y nodejs npm

# 3) Environnement Python
echo "==> venv + dépendances Python…"
PY="$(command -v python3.14 || command -v python3)"
[ -d .venv ] || "$PY" -m venv .venv
./.venv/bin/pip install --quiet --upgrade pip wheel
./.venv/bin/pip install --quiet -r requirements.txt
echo "    OK ($(./.venv/bin/python --version))"

# 4) Workspace + PC de Kaley + dossiers XDG attendus par les MCP (headless = à créer à la main)
# On ne crée QUE ce qui appartient au projet + le dossier de travail de
# l'assistante. Un installeur n'a pas à peupler le $HOME de l'utilisateur
# (audit 26/07) : les dossiers Documents/Images/… sont utilisés s'ils existent.
mkdir -p workspace/{logs,memory,skills,google} Kaley_photos "$HOME/Kaley_PC"/{work,downloads,docs}

# 5) Restauration mémoire/contexte/secrets
BUNDLE="$(ls -1t kaley_state*.tar.gz.enc 2>/dev/null | head -1 || true)"
if [ -n "$BUNDLE" ]; then
  echo "==> Bundle de migration détecté ($BUNDLE) — restauration…"
  echo "ℹ️  Restauration manuelle : openssl enc -d -aes-256-cbc -pbkdf2 -in $BUNDLE | tar xz"
elif [ -f secrets.bundle.enc ]; then
  echo "==> Coffre de secrets détecté — restauration des secrets…"
  echo "ℹ️  Restauration manuelle : openssl enc -d -aes-256-cbc -pbkdf2 -in secrets.bundle.enc -out - | tar xz"
else
  # Install VIERGE (le cas du nouveau venu) : on le GUIDE au lieu de le lâcher.
  # (retour test VM 29/07 : le script posait tout… sauf la configuration — il
  # renvoyait « place .env à la main » alors que l'assistant `kaley setup` existe.)
  if [ ! -f .env ]; then
    if [ -t 0 ]; then
      echo "==> Pas de .env : lancement de l'assistant de configuration…"
      ./.venv/bin/python -m kaley setup || echo "⚠️  Assistant interrompu — relance-le : ./.venv/bin/python -m kaley setup"
    else
      echo "ℹ️  Pas de .env et pas de terminal interactif : lance ensuite ./.venv/bin/python -m kaley setup"
    fi
  fi
fi

# 6) Service systemd utilisateur (tourne 24/7, redémarre seul, survit au reboot)
echo "==> Service systemd…"
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/kaley.service" <<UNIT
[Unit]
Description=Kaley AI — secrétaire IA personnelle autonome
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$ROOT
Environment=PYTHONPATH=$ROOT
Environment=PYTHONUNBUFFERED=1
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$ROOT/.venv/bin/python -m kaley.main
Restart=on-failure
RestartSec=5
TimeoutStopSec=45

[Install]
WantedBy=default.target
UNIT

# Service dashboard (poste de contrôle web, loopback ; expose-le via tailscale serve/ssh -L)
cat > "$HOME/.config/systemd/user/kaley-dashboard.service" <<UNIT
[Unit]
Description=Kaley AI — dashboard (poste de contrôle web)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$ROOT
Environment=PYTHONPATH=$ROOT
Environment=PYTHONUNBUFFERED=1
Environment=KALEY_DASHBOARD_HOST=127.0.0.1
ExecStart=$ROOT/.venv/bin/python -m kaley.dashboard
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT

sudo loginctl enable-linger "$USERNAME" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable kaley.service kaley-dashboard.service >/dev/null 2>&1 || true

echo
echo "✅ Installation terminée."
if [ -t 0 ] && [ -f .env ]; then
  read -r -p "   Démarrer Kaley maintenant (service 24/7) ? [O/n] " REP || REP=n
  case "${REP:-O}" in [oO]|"") systemctl --user start kaley kaley-dashboard && echo "   🚀 Kaley démarre — suis-la : journalctl --user -u kaley -f";; esac
fi
echo "   Démarrer : systemctl --user start kaley kaley-dashboard"
echo "   Suivre   : journalctl --user -u kaley.service -f"
echo "   Google   : si besoin, ré-autorise via Telegram (/google reauth)."
echo "   Capacités OPTIONNELLES (recherche web, email, Twilio, DeepL/Todoist/GitHub/Obsidian) :"
echo "              chaque clé absente = outil inerte, jamais d'erreur. Tout est commenté dans .env,"
echo "              guide d'obtention : docs/GUIDE_CLES_API.md — relançable : ./.venv/bin/python -m kaley setup"
echo "   Téléphonie ENTRANTE (optionnelle) : il faut une URL publique pour les webhooks"
echo "              (Tailscale funnel, ngrok, cloudflared…), puis :"
echo "              bash scripts/telephony_reconfigure.sh   (repointe l'URL + Twilio)"
