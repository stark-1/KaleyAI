# Téléphonie de Kaley (Twilio) — SMS & Appels

Kaley devient joignable **par SMS et par téléphone**, avec toute sa mémoire et ses
outils (elle réutilise `get_agent().respond`).

## 1. Compte & numéro Twilio
1. Crée un compte sur **twilio.com** (essai gratuit ~15 $ de crédit).
2. **Vérifie ton numéro perso** (obligatoire en mode trial pour recevoir).
3. **Achète un numéro** avec capacités **Voice + SMS** (Console → Phone Numbers → Buy).
   - **+33 (France)** : souvent au tarif domestique depuis une SIM française.
     ⚠️ demande un *regulatory bundle* (justif. d'identité/adresse) à l'achat.
   - **+1 (US)** : achat **instantané**, numéro le moins cher, mais l'appeler/texter
     depuis l'Europe = **tarif international** de ton côté.
4. Récupère **Account SID**, **Auth Token**, et le **numéro**.

## 2. Secrets (.env — jamais sur git)
```
TWILIO_ACCOUNT_SID=ACxxxxxxxx
TWILIO_AUTH_TOKEN=xxxxxxxx
TWILIO_NUMBER=+33XXXXXXXXX          # le numéro Twilio de Kaley
TWILIO_OWNER_NUMBER=+33XXXXXXXXX    # TON numéro (seul autorisé)
TELEPHONY_PUBLIC_URL=https://xxxx.ngrok.io   # URL publique du tunnel (voir §4)
TELEPHONY_PORT=8080
```

## 3. Lancer le serveur
```
TELEPHONY_PORT=8080 python -m kaley.telephony.server
# sonde : curl localhost:8080/health
```
(ou via son gestionnaire de services : `lancer_service`.)

## 4. L'URL publique (le tunnel)
Kaley tourne chez toi, sans adresse Internet. Twilio doit pourtant la joindre pour
livrer un SMS/appel entrant → il faut une **URL publique** qui pointe vers ta machine.
- **ngrok** (rapide) : `ngrok http 8080` → te donne `https://xxxx.ngrok.io`.
  Mets cette URL dans `TELEPHONY_PUBLIC_URL`.
- ou un **VPS / domaine** + reverse-proxy pour une URL stable.

> ⚠️ La validation de signature Twilio utilise `TELEPHONY_PUBLIC_URL` : elle doit
> correspondre **exactement** à l'URL configurée côté Twilio.

## 5. Configurer les webhooks Twilio
Console → ton numéro :
- **Messaging** → *A message comes in* : `POST  <URL_PUBLIQUE>/sms`
- **Voice** → *A call comes in* : `POST  <URL_PUBLIQUE>/voice`

## 6. Sortant (Kaley t'écrit / t'appelle)
```python
from kaley.telephony import client
client.send_sms("+33...", "Ton rapport est prêt.")
client.call_and_say("+33...", "Rappel : rendez-vous dans 15 minutes.")
```

## 7. Appel temps réel « omni » (étape suivante)
`/media` (WebSocket Media Streams) est **scaffoldé** : il accepte le flux audio
μ-law 8 kHz. Reste à le brancher sur **Gemini Live** ou **OpenAI Realtime** pour le
full-duplex (elle t'écoute pendant que tu parles). Pour l'activer, on ajoutera un
`<Connect><Stream url="wss://<URL>/media"/></Connect>` dans la réponse `/voice`.

## Sécurité
- **Signature Twilio** vérifiée sur chaque webhook (personne d'autre ne peut appeler).
- **Whitelist** : Kaley ne sert que `TWILIO_OWNER_NUMBER`.
- Numéro volé ? c'est un numéro **virtuel** : tu le remplaces en 1 clic, et la
  whitelist empêche quiconque de lui faire faire quoi que ce soit.
