# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Configuration de Kaley_Guard (env `KG_*`, ou construction explicite).

Tout est surchargeable par variable d'environnement pour l'usage proxy
autonome ; une application hôte (ex. KaleyAI) peut aussi construire un
`GuardConfig` à la main pour pointer vers SES chemins (coffre partagé…).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_HERE = Path(__file__).resolve().parent.parent   # Kaley_Guard/

# Fournisseurs de LLM souverains/européens (endpoints OpenAI-compatibles).
# Le masquage s'applique QUEL QUE SOIT l'amont ; « souverain » = choix de destination.
# Presets SOUVERAINS = hébergement européen. OpenRouter (agrégateur états-unien)
# en a été RETIRÉ le 2026-07-26 : le mot « souverain » doit rester exact.
_SOVEREIGN = {
    "mistral": "https://api.mistral.ai/v1",     # Mistral AI (France)
    "scaleway": "https://api.scaleway.ai/v1",   # Scaleway (France) — Generative APIs
}
# Presets NON souverains, utilisables explicitement (jamais via KG_SOVEREIGN).
_PROVIDERS = {
    "openrouter": "https://openrouter.ai/api/v1",   # agrégateur (US)
}


def _guard_flag(v: str) -> str:
    """Normalise un flag on/off ; toute valeur inattendue → \"off\" (fail-safe)."""
    s = (v or "").strip().lower()
    if s in ("on", "1", "true", "yes"):
        return "on"
    if s not in ("off", "0", "false", "no", ""):
        import logging
        logging.getLogger("kaley_guard.config").warning(
            "KG_LLM=%r non reconnu → off (attendu on|off)", v)
    return "off"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _profile(v: str) -> str:
    """Valide KG_PROFILE — une typo ne doit JAMAIS dégrader la protection.

    (audit 28/07 — agents) `KG_PROFILE=paranoi` (faute de frappe) tombait en
    silence au niveau « financier », le MOINS protecteur : les tests du
    détecteur font `profile in ("standard", "parano")`, donc toute valeur
    inconnue les rate tous. Le tuple PROFILES existait pour cette validation…
    et n'était branché nulle part. Valeur inconnue → « parano » (le PLUS
    protecteur) + avertissement : dans le doute, on protège trop, pas trop peu.
    """
    v = (v or "").strip().lower()
    if v in ("financier", "standard", "parano"):
        return v
    import logging
    logging.getLogger("kaley_guard.config").warning(
        "KG_PROFILE=%r inconnu (financier|standard|parano) → profil « parano » appliqué.", v)
    return "parano"


def _default_workspace() -> str:
    """Emplacement du coffre/table par défaut.

    On n'écrit JAMAIS dans le dossier d'installation du paquet (site-packages en
    lecture seule sur une install système, et la clé AES finirait dans le venv).
    Ordre : ./workspace si le dépôt est cloné (dev), sinon ~/.kaley_guard (install pip).
    """
    here = _HERE / "workspace"
    if (_HERE / "pyproject.toml").exists():   # dépôt cloné (le pyproject du dépôt) : dev
        # (repasse 30/07) c'était `.parent` : marchait par accident dans le monorepo
        # (2 pyproject), mais en dépôt AUTONOME cloné ça retombait sur ~/.kaley_guard,
        # contredisant la docstring. On teste le pyproject DU dépôt.
        return str(here)
    return str(Path.home() / ".kaley_guard")


@dataclass
class GuardConfig:
    # Chemins locaux (JAMAIS commités : workspace/ est gitignoré)
    workspace: Path = field(default_factory=lambda: Path(_env("KG_WORKSPACE", _default_workspace())))
    # Proxy
    host: str = field(default_factory=lambda: _env("KG_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(_env("KG_PORT", "8790")))
    upstream_url: str = field(default_factory=lambda: _env("KG_UPSTREAM_URL", "https://openrouter.ai/api/v1").rstrip("/"))
    upstream_key: str = field(default_factory=lambda: _env("KG_UPSTREAM_KEY", ""))  # vide = clé du client relayée
    # Preset SOUVERAIN : pointe l'amont vers un fournisseur européen/respectueux.
    # (n'écrase pas KG_UPSTREAM_URL si explicitement fixé). Ex : KG_SOVEREIGN=mistral.
    sovereign: str = field(default_factory=lambda: _env("KG_SOVEREIGN", "").lower())
    # Comportement
    enabled: bool = field(default_factory=lambda: _env("KG_ENABLED", "1").lower() not in ("0", "false", "no", "off"))
    fail_closed: bool = field(default_factory=lambda: _env("KG_FAIL", "closed").lower() != "open")
    ttl_days: float = field(default_factory=lambda: float(_env("KG_TTL_DAYS", "0")))  # 0 = table jamais purgée
    # Profil de détection : financier (coffre+IBAN/cartes) | standard (+tél/email/NIR/base64) | parano (+adresses/naissance)
    profile: str = field(default_factory=lambda: _profile(_env("KG_PROFILE", "standard")))
    # NER français (entités personnes/lieux/orgs) : off (défaut) | auto (si spaCy dispo) | on.
    # OFF par défaut : couche « privacy max » mais imparfaite (sur-masque parfois un mot
    # ambigu) → opt-in explicite pour ne jamais dégrader la fonctionnalité sans le vouloir.
    # (audit 28/07 — agents) normalisé : la doc promet off|on|auto mais le code
    # teste `!= "off"` — une typo ACTIVAIT le NER (sur-protection surprise,
    # + latence). KG_LLM avait reçu ce fail-safe, KG_NER non.
    ner: str = field(default_factory=lambda: (
        lambda v: v if v in ("off", "on", "auto") else "off")(
        _env("KG_NER", "off").lower()))
    # Palier 3 — tampon LLM LOCAL (PII contextuelle) : off (déf.) | on.
    # Endpoint OpenAI-compatible LOCAL uniquement (KG_LLM_URL, déf. Ollama).
    llm: str = field(default_factory=lambda: _guard_flag(_env("KG_LLM", "off")))
    # Images (parts image_url) : redact (caviarde les zones sensibles) | block (refuse) | off.
    # Nécessite la couche OCR (sinon no-op, en-tête d'avertissement). Défaut : redact.
    image_mode: str = field(default_factory=lambda: _env("KG_IMAGE", "redact").lower())
    # Sujets vie privée (RGPD art. 9) : off | alert (en-tête X-Kaley-Guard-Topics) | block (refuse la requête)
    topics_mode: str = field(default_factory=lambda: _env("KG_TOPICS", "alert").lower())
    # Intégration développeur :
    key_hex: str = field(default_factory=lambda: _env("KG_KEY", ""))          # clé fournie (64 hex) au lieu du fichier
    vault_enabled: bool = field(default_factory=lambda: _env("KG_VAULT", "1").lower() not in ("0", "false", "no", "off"))
    ephemeral: bool = field(default_factory=lambda: _env("KG_EPHEMERAL", "0").lower() in ("1", "true", "yes", "on"))  # tout en RAM, rien au repos

    # Fichiers dérivés (surchargeables après construction si besoin)
    vault_path: Path | None = None    # coffre : valeurs déclarées sensibles
    key_path: Path | None = None      # clé AES locale (32 octets)
    map_path: Path | None = None      # table de correspondance chiffrée

    def chain(self) -> list[tuple[str, str]]:
        """Chaîne de fournisseurs à essayer dans l'ordre (failover). `KG_SOVEREIGN`
        peut en lister plusieurs séparés par des virgules (« mistral,scaleway »).
        Clé par fournisseur : `KG_UPSTREAM_KEY_<NOM>` (sinon `KG_UPSTREAM_KEY`, sinon
        auth du client relayée). Renvoie [(url, key)]."""
        raw = self.sovereign
        if not raw:
            return [(self.upstream_url, self.upstream_key)]
        out: list[tuple[str, str]] = []
        for n in [x.strip() for x in raw.split(",") if x.strip()]:
            url = _SOVEREIGN.get(n) or (n if n.startswith("http") else None)
            if not url:
                continue
            key = os.environ.get(f"KG_UPSTREAM_KEY_{n.upper()}", "").strip() or self.upstream_key
            out.append((url.rstrip("/"), key))
        return out or [(self.upstream_url, self.upstream_key)]

    def __post_init__(self) -> None:
        # Preset souverain (1er de la chaîne) : applique l'endpoint SAUF si l'amont a
        # été fixé explicitement (KG_UPSTREAM_URL prime toujours sur le preset).
        first = self.sovereign.split(",")[0].strip() if self.sovereign else ""
        if first in _SOVEREIGN and "KG_UPSTREAM_URL" not in os.environ:
            self.upstream_url = _SOVEREIGN[first]
        self.workspace = Path(self.workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        if self.vault_path is None:
            self.vault_path = self.workspace / "vault.json"
        if self.key_path is None:
            self.key_path = self.workspace / "guard.key"
        if self.map_path is None:
            self.map_path = self.workspace / "mapping.enc"
