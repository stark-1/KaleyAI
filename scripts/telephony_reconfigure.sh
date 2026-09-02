#!/usr/bin/env bash
# Reconfigure l'ENTRANT téléphonie en UNE commande.
#
# À lancer : (1) sur une nouvelle machine après migration, (2) si l'URL/IP du
# funnel change, ou (3) pour la 1re mise en place. Idempotent.
#
#   bash scripts/telephony_reconfigure.sh
#
# Ce qu'il fait : ouvre le funnel Tailscale au besoin, détecte l'URL publique de
# CETTE machine, la met dans .env, (ré)installe le service systemd avec les bons
# chemins, attend la publication DNS, puis repointe les webhooks Twilio.
# Pré-requis : Tailscale connecté (tailscale up) + .env avec les secrets TWILIO_*.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
PY="$REPO/.venv/bin/python"
PORT="${TELEPHONY_PORT:-8080}"

command -v tailscale >/dev/null || { echo "❌ tailscale absent — installe-le d'abord."; exit 1; }
[ -f .env ] || { echo "❌ .env introuvable (secrets Twilio requis)."; exit 1; }

echo "== 1. Funnel Tailscale =="
if ! tailscale funnel status 2>/dev/null | grep -q "Funnel on"; then
  echo "   Funnel inactif -> ouverture (peut demander sudo)"
  sudo tailscale funnel --bg "$PORT"
fi
HOST="$(tailscale status --json | "$PY" -c "import sys,json;print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))")"
URL="https://$HOST"
echo "   URL publique : $URL"

echo "== 2. .env (TELEPHONY_PUBLIC_URL) =="
if grep -q '^TELEPHONY_PUBLIC_URL=' .env; then
  sed -i "s|^TELEPHONY_PUBLIC_URL=.*|TELEPHONY_PUBLIC_URL=$URL|" .env
else
  printf '\nTELEPHONY_PUBLIC_URL=%s\n' "$URL" >> .env
fi

echo "== 3. Service systemd (chemins de CETTE machine) =="
SVC="$HOME/.config/systemd/user/kaley-telephony.service"
mkdir -p "$(dirname "$SVC")"
cat > "$SVC" <<EOF
[Unit]
Description=Kaley AI — serveur téléphonie (Twilio SMS/Appels)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$REPO
Environment=PYTHONPATH=$REPO
Environment=PYTHONUNBUFFERED=1
Environment=TELEPHONY_HOST=127.0.0.1
Environment=TELEPHONY_PORT=$PORT
ExecStart=$PY -m kaley.telephony.server
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now kaley-telephony.service >/dev/null 2>&1 || true
systemctl --user restart kaley-telephony.service

echo "== 4. Attente de la publication DNS publique du funnel =="
for _ in $(seq 1 18); do
  if dig +short @8.8.8.8 "$HOST" A 2>/dev/null | grep -q .; then echo "   DNS publié ✅"; break; fi
  sleep 10
done

echo "== 5. Webhooks Twilio -> $URL =="
PYTHONPATH="$REPO" "$PY" scripts/twilio_config.py "$URL"

echo ""
echo "✅ Entrant reconfiguré. Teste : envoie un SMS au numéro Twilio."
