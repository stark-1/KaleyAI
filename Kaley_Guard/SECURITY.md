# Security Policy / Politique de sécurité

## Reporting a vulnerability / Signaler une faille

**EN** — Found a security issue? Please report it **privately** via the repo's
**Security → Report a vulnerability** tab
([github.com/stark-1/kaley-guard/security](https://github.com/stark-1/kaley-guard/security)),
not a public issue.

**FR** — Une faille ? Signale-la **en privé** via l'onglet **Security → Report a
vulnerability** du dépôt
([github.com/stark-1/kaley-guard/security](https://github.com/stark-1/kaley-guard/security)),
pas une issue publique.

---

## Threat model / Modèle de menace

### What Kaley_Guard protects against / Ce contre quoi il protège

| Threat / Menace | Mitigation |
|---|---|
| Cloud LLM provider reads your PII (IBAN, cards, phones, emails, SSN…) / Le fournisseur cloud lit tes données perso | Pseudonymization **before** anything leaves the machine (`[[IBAN_1]]`) ; restored locally on the way back / Pseudonymisation **avant** toute sortie, restitution locale au retour |
| Obfuscated PII slipping through (separators, case, "(at)", base64/hex blobs) / PII maquillée | "Demoniac" detection layer: canonicalization, checksum validation (mod-97, Luhn, NIR key 97), encoded-blob probing — 59 adversarial tests in this repo (61 incl. the KaleyAI-adapter section) |
| Sensitive-topic linkage (health, politics, religion — GDPR art. 9) / Sujets sensibles RGPD | Flagged (`X-Kaley-Guard-Topics`) or blocked (`KG_TOPICS=block`) — never masked, so identity↔content link is cut, not laundered |
| PII inside **images** / PII dans les images | Local OCR screening; redact or block before upload (`KG_IMAGE`) |
| Voice audio sent to cloud STT / Audio envoyé au cloud | `/v1/audio/transcriptions` transcribes **locally** (faster-whisper); audio never relayed unless you set fail-open |
| Mapping table theft at rest / Vol de la table au repos | AES-256-GCM encrypted table & vault; local key; `KG_EPHEMERAL=1` = RAM only, zero disk |
| Masking failure / Panne du masquage | **Fail-closed** by default: on doubt, nothing is sent |
| Compliance evidence / Preuve de conformité | Optional audit log: families & counts, **never values, never pseudonyms** |

### What it does NOT protect against / Ce qu'il ne couvre PAS

- **Free-text secrets with no structure** (a password typed in a sentence, a
  secret *fact*): use the **vault** (`kaley-guard vault add`) — the guarantee
  path. NER (optional) catches most names/places/orgs, **best-effort only**.
- **A compromised local machine** (malware, root attacker): Kaley_Guard runs on
  your machine and trusts it. It is a privacy firewall, not an endpoint antivirus.
- **Traffic analysis / metadata**: the provider still sees that a request
  happened, its size, timing, and your API key identity.
- **Model-side inference**: a model can sometimes *guess* masked context from
  surrounding text. Pseudonyms cut the identifier, not every inference.
- **Legal access to the provider's logs**: what never leaves is safe; what
  leaves (masked text) is the provider's copy. Design accordingly.

### Trust boundary / Frontière de confiance

Everything **left** of the proxy (your app, the vault, the mapping table, OCR,
STT, the audit log) is local and trusted. Everything **right** of it (any
`KG_UPSTREAM_URL` / `KG_SOVEREIGN` provider) is untrusted by design.

### Known limits / Limites connues (reviewed 2026-07-26)

Ces limites sont **documentées volontairement** : mieux vaut les connaître que
les découvrir. / These are documented on purpose.

- **Le coffre couvre les valeurs que TU déclares.** Correspondance exacte,
  insensible à la casse et aux séparateurs (`Mon.Secret` = `monsecret`), mais un
  secret *paraphrasé* (« mon mot de passe est le nom de mon chien ») échappe à
  toute détection par la forme.
- **La sonde des blobs encodés** couvre base64/hex, y compris multi-lignes (MIME)
  et un niveau de double encodage. Un encodage exotique ou triple lui échappe.
- **Le NER français est *best-effort*** : il rate parfois un prénom isolé. Pour
  une garantie, mets la valeur au coffre.
- **Les sujets RGPD art. 9 sont détectés par LEXIQUE, pas par compréhension.**
  Le vocabulaire courant est couvert (santé, orientation, religion, opinions
  politiques, justice) — mesuré à 14/14 sur un jeu de formulations usuelles le
  2026-07-26, contre 3/14 avant enrichissement. Mais une **périphrase** (« mon
  rendez-vous chez le spécialiste de la semaine dernière ») ou un terme absent du
  lexique **passera**. `KG_TOPICS=block` réduit fortement le risque, il ne
  constitue **pas** une conformité art. 9.
- **OCR/STT dépendent de la qualité** de l'image ou de l'audio.
- **Coffre ou table indéchiffrables → refus (fail-closed)** : rien n'est envoyé
  plutôt que d'envoyer en clair. `KG_FAIL=open` inverse ce choix, à tes risques.
- **Le proxy n'a pas d'authentification propre** : il écoute en loopback. Ne
  l'expose pas sur un réseau partagé sans mettre un reverse-proxy authentifié
  devant.
- **La machine locale est réputée saine.** Guard ne protège pas d'un malware ni
  d'un attaquant ayant déjà accès à ton compte utilisateur.
