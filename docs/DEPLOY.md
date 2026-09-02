# Déployer KaleyAI — squelette d'installation (BYOK)

> **KaleyAI** = secrétaire IA personnelle, autonome, prête à l'emploi.
> Tu l'installes, elle branche ses outils (Google, téléphonie, MCP…), tu mets
> **TES propres clés d'API**, et elle tourne 24/7 pour toi.
>
> **BYOK — Bring Your Own Key** : tu apportes tes clés, tu paies tes fournisseurs
> directement. KaleyAI ne touche jamais à ta facturation. *(→ § Mentions légales.)*
> Ce module n'est **pas** conçu pour du démarchage ni des appels de masse.
> L'annonce IA (`TELEPHONY_AI_DISCLOSURE`) répond à une obligation légale
> (AI Act, art. 50) : personnalise son texte si tu veux, mais **ne la vide pas
> de son sens** — c'est toi l'opérateur, c'est toi que ça protège.

---

## 0. Ce qu'il te faut (prérequis)
- Une machine Linux qui tourne 24/7 (VM, mini-PC, VPS…). ~2 cœurs / 4 Go suffisent.
- Python 3.14 (3.11+ fonctionne).
- *(Optionnel)* Un accès réseau privé pour le dashboard/la téléphonie à distance :
  Tailscale, WireGuard/Headscale, ou un simple `ssh -L` — au choix.
  *(ex. Tailscale, WireGuard, Headscale ou `ssh -L` — rien dans le code ne l'impose.)*
- **Niveau : codeur / bricoleur technique.** Un installeur en une commande abaisse la barre,
  mais il faut être à l'aise avec un terminal.

---

## 1. Obtenir tes clés (le guide pas-à-pas)
KaleyAI a besoin de **tes** clés. Chacune est à toi, tu paies le fournisseur directement.
Détail complet : **`docs/GUIDE_CLES_API.md`**.

| Service | À quoi ça sert | Obligatoire ? |
|---|---|---|
| **OpenRouter** (ou autre LLM) | le cerveau (le modèle qui raisonne) | ✅ oui |
| **Google** (OAuth) | Gmail / Agenda / Tâches / Drive | ⭐ fortement conseillé |
| **Twilio** | SMS + appels réels | optionnel |
| **Tavily** | recherche web | optionnel |
| **DeepL / Todoist / GitHub…** | outils supplémentaires | optionnels |

> ⚠️ Chaque service a ses **propres conditions d'utilisation** : en utilisant ta clé,
> **tu** les acceptes. KaleyAI n'est affilié à aucun de ces fournisseurs.

---

## 2. Installer
```bash
git clone https://github.com/stark-1/KaleyAI kaley && cd kaley
bash scripts/install.sh          # venv + dépendances + serveurs MCP
cp .env.example .env             # puis remplis tes clés (§1)
```

---

## 3. Configurer (`.env`)
Ouvre `.env` et renseigne **tes** clés + tes préférences (fuseau, ton numéro…).
Le fichier `.env.example` est commenté ligne par ligne.

*(Optionnel — vie privée)* : pour ajouter le pare-feu **Kaley_Guard**, voir
`Kaley_Guard/DEPLOY.md`. **KaleyAI marche sans** ; Guard est un module séparé, optionnel.

---

## 4. Lancer (24/7)
```bash
# services utilisateur systemd (survivent au reboot)
systemctl --user enable --now kaley kaley-dashboard
# (kaley-telephony n'existe qu'APRÈS avoir configuré Twilio — voir §Téléphonie)
systemctl --user status kaley
```
- **kaley** : le cerveau + Telegram + jobs proactifs
- **kaley-telephony** : serveur Twilio (si configuré)
- **kaley-dashboard** : poste de contrôle web (privé, réseau overlay/VPN)

---

## 5. Premier contact
Ouvre Telegram, écris à ton bot (créé au préalable via **@BotFather** — voir
[QUICKSTART](../QUICKSTART.md) §1), `/start`. `/help` liste les commandes.
Elle t'accueille et tu peux commencer à lui parler.

---

## 6. Vérifier que tout va bien
- `systemctl --user status kaley` → active
- Dashboard : `http://127.0.0.1:8090` en local (ou l'URL de TON réseau privé si tu l'exposes) → tout vert
- `/sante` sur Telegram → connecteurs OK

---

## 🧯 Dépannage rapide
| Symptôme | Piste |
|---|---|
| Bot Telegram muet | vérifier le token dans `.env`, `journalctl --user -u kaley -f` |
| Google déconnecté | `/google reauth` sur Telegram |
| Un service ne démarre pas | `export XDG_RUNTIME_DIR=/run/user/$(id -u)` puis relancer |

---

## ⚖️ Mentions légales (à lire)
- **KaleyAI n'est affilié à, ni approuvé par** OpenRouter, Google, Twilio, Anthropic
  ou tout autre fournisseur cité. Leurs **marques appartiennent à leurs titulaires**.
- **BYOK** : tu fournis tes propres clés, tu paies tes fournisseurs, et tu es responsable
  du respect de **leurs** conditions d'utilisation (OpenRouter, Google, Twilio, Telegram…).
- **Aucune garantie** : KaleyAI est fourni « tel quel », sans garantie d'aucune sorte —
  ni fonctionnement, ni adéquation à un usage, ni absence d'erreur (AGPL-3.0, art. 15-16).
  L'auteur ne saurait être tenu responsable des dommages liés à l'utilisation du logiciel.
- **Tes données, ta responsabilité (RGPD)** : ton instance traite TES mails, contacts et
  messages sur TA machine. Si tu y traites des données de tiers, c'est TOI le responsable
  de traitement au sens du RGPD — pas le projet.
- **Téléphonie** : l'usage de numéros, d'appels automatisés et de SMS est réglementé
  (selon ton pays : consentement, identification de l'appelant, enregistrement). Vérifie
  les règles locales et les conditions Twilio avant d'activer ce module.
- **Un agent qui AGIT** : Kaley peut envoyer des mails, naviguer, exécuter du code (en bac
  à sable). Les confirmations sont là par défaut — les désactiver est à tes risques.
- Marques citées (Telegram, Google, Twilio, n8n…) : propriété de leurs titulaires ;
  aucune affiliation. « KaleyAI » est une marque déposée — voir [TRADEMARK.md](../TRADEMARK.md).
