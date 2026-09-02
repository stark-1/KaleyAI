# Guide — obtenir tes clés d'API (BYOK)

> KaleyAI fonctionne avec **tes propres clés**. Voici où les obtenir, service par
> service. Tu paies chaque fournisseur **directement** ; KaleyAI ne facture rien.
> Chaque service a ses **conditions d'utilisation** — en créant ta clé, tu les acceptes.

---

## 🧠 1. Le cerveau (LLM) — OBLIGATOIRE

### OpenRouter *(recommandé : un seul compte, accès à des dizaines de modèles)*
1. Va sur **openrouter.ai** → crée un compte.
2. Ajoute un moyen de paiement / des crédits.
3. Section **Keys** → crée une clé (`sk-or-...`).
4. Dans `.env` : `OPENROUTER_API_KEY=sk-or-...`
5. Choisis tes modèles dans `.env` (`KALEY_MODEL_DEFAULT`, etc.).

*Alternative* : n'importe quel endpoint **OpenAI-compatible** (Mistral, Groq, un modèle
local…) — renseigne l'URL et la clé correspondantes.

---

## 📧 2. Google (Gmail / Agenda / Tâches / Drive) — FORTEMENT CONSEILLÉ
1. **console.cloud.google.com** → crée un projet.
2. Active les API : Gmail, Calendar, Tasks, Drive.
3. **Écran de consentement OAuth** (OBLIGATOIRE avant l'étape 4) : « OAuth consent
   screen » → type **Externe** → renseigne nom d'appli + ton email → dans « Test
   users », **ajoute TON adresse Google** (sinon : « Erreur 403 : access_denied »).
4. **Identifiants** → crée un **ID client OAuth** (type « application de bureau »).
4. Télécharge le `client_secret.json` → place-le dans `workspace/google/`.
5. Au 1er lancement, KaleyAI te donne un lien d'autorisation → tu accordes l'accès.
6. Le jeton est stocké en local (`workspace/google/token.json`), il survit aux reboots.

*(Compte de test Google = jeton parfois à renouveler ; en pratique il tient longtemps.
Si un jour il expire : `/google reauth`.)*

---

## 📞 3. Twilio (SMS + appels réels) — OPTIONNEL
1. **twilio.com** → compte → achète un numéro.
2. Récupère **Account SID** + **Auth Token**.
3. `.env` : `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_NUMBER=+1…`, `TWILIO_OWNER_NUMBER=+…`
4. Expose l'entrant (webhooks) via Tailscale Funnel — voir `scripts/telephony_reconfigure.sh`.

---

## ✉️ 3 bis. Email de l'assistante (IMAP/SMTP) — OPTIONNEL

Donne-lui **sa propre adresse** (Zoho, Gmail…) : elle lit, classe et écrit des mails.
1. Crée une adresse dédiée (gratuite chez Zoho Mail par ex.).
2. Génère un **mot de passe d'application** (jamais le mot de passe du compte) :
   Zoho → Sécurité → App Passwords · Gmail → myaccount.google.com/apppasswords.
3. Renseigne `KALEY_EMAIL_ADDRESS`, `KALEY_EMAIL_PASSWORD`, et les hôtes
   `KALEY_IMAP_HOST/PORT`, `KALEY_SMTP_HOST/PORT` (défauts Zoho dans `.env.example`).

Garde-fou intégré : tout mail vers un TIERS demande ta confirmation ; seuls les
mails qui te sont adressés partent sans question.

---

## 🔎 4. Recherche web — OPTIONNEL
- **Tavily** (tavily.com) → clé → `.env : TAVILY_API_KEY=...`

---

## 🧰 5. Autres outils — OPTIONNELS
| Service | Où | Variable `.env` |
|---|---|---|
| DeepL (traduction) | deepl.com/pro-api | `DEEPL_API_KEY` |
| Todoist | todoist.com → intégrations | `TODOIST_API_TOKEN` |
| GitHub | github.com → settings → tokens | `GITHUB_TOKEN` |
| Obsidian (notes locales) | chemin du vault, aucune clé | `OBSIDIAN_VAULT_PATH` |

---

## 🔐 6. Bonnes pratiques
- **Si tu versionnes ou sauvegardes ton instance** (git, cloud, backup) : n'y mets
  JAMAIS `.env`, `workspace/google/` ni les coffres — le `.gitignore` fourni les
  exclut déjà si tu utilises git.
- Mets des **plafonds de dépense** chez chaque fournisseur (OpenRouter, Twilio) — garde-fou.
- KaleyAI a **son propre garde-fou budget** (`budget.py`) : plafonds tâche/jour/mois.
- *(Vie privée)* pour que tes secrets ne partent jamais au cloud LLM : ajoute **Kaley_Guard**.

---
