# Démarrage rapide — KaleyAI

Objectif : une assistante qui te répond **en ~10 minutes**, avec le minimum de clés.
Tu ajoutes le reste (Google, téléphonie, live…) quand tu veux — rien n'est obligatoire au départ.

> ⚠️ **Tes clés, ta facture.** OpenRouter et Twilio facturent TES comptes, et un bug
> peut consommer du crédit : des plafonds par défaut sont armés dans `.env`
> (`KALEY_BUDGET_*`) — mets AUSSI des plafonds chez les fournisseurs. Fourni **sans
> garantie** (voir README, § Statut du projet).

---

## 1. Le strict minimum

| Clé | Obligatoire ? | Où l'obtenir |
|---|---|---|
| `OPENROUTER_API_KEY` | **Oui** (son cerveau) | https://openrouter.ai/keys |
| `TELEGRAM_BOT_TOKEN` | Recommandé (ton canal) | [@BotFather](https://t.me/BotFather) → `/newbot` |
| `TELEGRAM_OWNER_CHAT_ID` | Recommandé (elle ne parle qu'à toi) | [@userinfobot](https://t.me/userinfobot) |

Tout le reste — **Google, Twilio, Tavily, DeepL, MCP…** — est **optionnel**. Sans eux, les outils
correspondants restent inertes ; elle fonctionne quand même.

---

## 2. Installation

**Le plus simple : le script guidé** (paquets, venv, assistant de config, service 24/7) :

```bash
git clone https://github.com/stark-1/KaleyAI kaley && cd kaley
bash scripts/install.sh
```

**Ou pas à pas, à la main :**

```bash
sudo apt install -y git python3-venv   # Ubuntu/Debian frais : sans ça, venv échoue
git clone https://github.com/stark-1/KaleyAI kaley && cd kaley
python3 -m venv .venv
./.venv/bin/pip install --upgrade pip wheel
./.venv/bin/pip install -r requirements.txt
```

> Python **3.14** conseillé (**3.11+** fonctionne). Sous Linux, `scripts/install.sh` fait tout ça
> **plus** le service systemd 24/7 et les paquets système (voir §5).

---

## 3. Configuration guidée

```bash
./.venv/bin/python -m kaley setup
```

L'assistant te demande : nom de ton assistante, ton prénom, fuseau, heure du brief, ta clé
OpenRouter, ton bot Telegram. Il écrit `.env` et sème une personnalité de départ
(`workspace/SOUL.md`). **Il n'écrase jamais un `.env` existant sans confirmation.**

> Préfères-tu à la main ? `cp .env.example .env` puis remplis-le. Les 2 clés minimales suffisent.

---

## 4. Lancer

```bash
./.venv/bin/python -m kaley.main
```

Écris à ton bot Telegram : elle répond. Voilà.

---

## 5. Tourner 24/7 (Linux)

```bash
bash scripts/install.sh          # paquets système + venv + service systemd (auto-restart, survit au reboot)
systemctl --user start kaley
journalctl --user -u kaley -f    # suivre les logs
```

---

## 6. Aller plus loin (quand tu veux)

- **Google** (Gmail/Agenda/Drive/Photos) : dépose `workspace/google/client_secret.json`, puis
  autorise via Telegram (`/google reauth`). Guide : [docs/GUIDE_CLES_API.md](docs/GUIDE_CLES_API.md).
- **Téléphonie** (SMS + appels réels) : compte Twilio + un numéro, puis
  `bash scripts/telephony_reconfigure.sh`. Détails : [docs/DEPLOY.md](docs/DEPLOY.md).
- **Monitoring** : `systemctl --user start kaley-dashboard` (créé par install.sh) → poste de contrôle temps réel sur 127.0.0.1:8090.
- **Mode live** (caméra/écran/voix) : page `/live` du dashboard, privée à ton réseau.
- **Kaley_Guard** (pare-feu vie privée) : [Kaley_Guard/README.fr.md](Kaley_Guard/README.fr.md).

---

## Dépannage express

| Symptôme | Cause probable | Fix |
|---|---|---|
| Erreur `409 Conflict` dans les logs | C'est un code d'erreur de l'API Telegram : deux copies du bot tournent en même temps (ex. le service + un lancement manuel) | Arrête l'une des deux : `systemctl --user stop kaley` avant de lancer à la main. |
| Réponse vide | modèle « à raisonnement » à court de tokens | Augmente `max_tokens` / change `KALEY_MODEL_DEFAULT`. |
| Elle ne répond à personne | `TELEGRAM_OWNER_CHAT_ID` absent | Récupère-le via [@userinfobot](https://t.me/userinfobot). |
| Outils Google inertes | pas de `client_secret.json` | Normal : Google est optionnel. Ajoute-le si tu le veux. |
