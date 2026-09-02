# Déployer Kaley_Guard — squelette d'installation

> **Kaley_Guard** = pare-feu de confidentialité **local et souverain** pour l'IA.
> Il s'insère entre ton application et le cloud : masque tes données sensibles à
> l'aller, restitue en local au retour. **PoC sans garantie** (voir SECURITY.md) :
> ton IA reste fonctionnelle et les identifiants à forme reconnaissable sont
> masqués avant le cloud.
>
> Deux usages : **proxy** (zéro modif de ton app) ou **bibliothèque** (import Python).
> Module **autonome** — aucune dépendance à KaleyAI.

---

## 0. Prérequis
- Python 3.11+.
- *(Optionnel)* Tesseract (images), pour l'OCR local.
- Modèle NER français (spaCy) si tu veux la détection des noms/lieux/orgs.

---

## 1. Installer
```bash
git clone https://github.com/stark-1/kaley-guard
cd kaley-guard
sudo apt install -y python3-venv   # Debian/Ubuntu frais
python3 -m venv .venv && ./.venv/bin/pip install -e .        # cœur (texte, proxy, chiffrement)

# couches optionnelles (dégradation propre si absentes) :
./.venv/bin/pip install -e ".[ner]"    # + noms/lieux/orgs (spaCy FR)
./.venv/bin/pip install -e ".[ocr]"    # + images (nécessite Tesseract système)
./.venv/bin/pip install -e ".[stt]"    # + voix (transcription locale)
./.venv/bin/pip install -e ".[all]"    # tout

# modèle NER FR (si [ner]) :
./.venv/bin/pip install "https://github.com/explosion/spacy-models/releases/download/fr_core_news_md-3.8.0/fr_core_news_md-3.8.0-py3-none-any.whl"
# OCR (si [ocr]) : sudo apt install tesseract-ocr tesseract-ocr-fra
```

---

## 2. Générer la clé locale (chiffrement)
```bash
./.venv/bin/kaley-guard keygen         # → workspace/guard.key (dépôt cloné) ou ~/.kaley_guard/ (install pip) — chmod 600, jamais commitée
# ou, pour la garder dans un gestionnaire de secrets :
./.venv/bin/kaley-guard keygen --hex   # → KG_KEY=<64 hex>
```

---

## 3. Remplir ton coffre (les valeurs sacrées)
```bash
./.venv/bin/kaley-guard vault add "FR76…"     --label "IBAN perso" --kind IBAN
./.venv/bin/kaley-guard vault add "monMotDePasse" --label "mdp banque" --kind MDP
./.venv/bin/kaley-guard vault list            # sans révéler les valeurs
```

---

## 4. Lancer le proxy
```bash
KG_SOVEREIGN=mistral \
KG_UPSTREAM_KEY=<ta_clé_fournisseur> \
KG_NER=on \
./.venv/bin/kaley-guard serve            # écoute http://127.0.0.1:8790/v1
```
Puis **pointe n'importe quelle app** dessus (zéro modif du code) :
```python
client = OpenAI(base_url="http://127.0.0.1:8790/v1", api_key="…")
```

Service systemd 24/7 : `deploy/kaley-guard.service`.

---

## 5. Réglages essentiels (`KG_*`)
| Variable | Rôle |
|---|---|
| `KG_SOVEREIGN` | fournisseur(s) souverain(s), plusieurs = **failover** (`mistral,scaleway`) |
| `KG_PROFILE` | `financier` · `standard` · `parano` |
| `KG_NER` | `on` = masque aussi noms/lieux/orgs (nécessite `[ner]`) |
| `KG_IMAGE` | `redact` (caviarde) · `block` · `off` (nécessite `[ocr]`) |
| `KG_FAIL` | `closed` (défaut, sûr) · `open` |
| `KG_KEY` | clé AES fournie par toi (au lieu du fichier) |
| `KG_EPHEMERAL` | `1` = tout en RAM, rien sur disque |

Détails complets : **`README.md`**.

---

## 6. Vérifier
```bash
curl http://127.0.0.1:8790/health
# une requête chat avec un IBAN → l'amont ne voit que [[IBAN_1]], la réponse revient en clair
```

---

## ⚖️ Mentions
- Module **autonome** (aucun code KaleyAI). Sous **AGPL-3.0** (voir `LICENSE`).
- N'est affilié à aucun fournisseur cité (Mistral, OpenRouter…) — marques à leurs titulaires.
- Fourni « tel quel », sans garantie.

---
