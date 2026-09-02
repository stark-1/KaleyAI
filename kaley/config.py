# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Configuration centrale de Kaley.

Charge le .env, expose les chemins du workspace, les modèles LLM, les
limites budgétaires et la whitelist Telegram. Importé partout — pas de
logique métier ici, uniquement de la config validée.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# (mtime, liste de nœuds) — cache des nœuds distants, invalidé quand le fichier change.
_NODES_CACHE: tuple = (None, [])

# Racine du projet (dossier qui contient ce package).
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Charge .env à la racine du projet si présent.
load_dotenv(PROJECT_ROOT / ".env")


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _env_float(key: str, default: float) -> float:
    raw = _env(key)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _env_int(key: str, default: int) -> int:
    raw = _env(key)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Budget:
    """Plafonds du garde-fou financier (en USD)."""

    per_task: float = 1.00
    per_day: float = 5.00
    per_month: float = 20.00
    # Seuils d'alerte (fraction du plafond mensuel).
    alert_threshold: float = 0.50   # 50 % -> alerte
    economy_threshold: float = 0.80  # 80 % -> bascule modèle économique
    hard_stop: float = 1.00          # 100 % -> stop dur
    # Détection de boucle.
    loop_window_sec: int = 300       # 5 min
    loop_max_calls: int = 25         # > 25 appels LLM / tâche / fenêtre (au-dessus des itérations)
    max_iterations_per_task: int = 16


@dataclass(frozen=True)
class Config:
    # --- LLM ---
    openrouter_api_key: str
    model_default: str
    model_powerful: str
    model_fallback: str       # dernier recours auto si le défaut échoue (failover OpenRouter)
    model_vision: str
    model_image: str
    model_reasoning: str      # raisonnement profond (reflexion_approfondie)
    model_stt: str
    model_tts: str
    # Cascade de secours si OpenRouter (plan A) ferme/tombe. B puis C, chacun inerte
    # si non configuré (codés, endormis) :
    #  Plan B — API DIRECTE OpenAI-compatible (DeepSeek/OpenAI/Groq…).
    emergency_api_url: str
    emergency_api_key: str
    emergency_api_model: str
    #  Plan C — Ollama sur GPU loué OU local. URL vide → localhost.
    model_emergency_local: str   # nom du modèle Ollama (ex. llama3.1:70b) — vide = désactivé
    emergency_local_url: str     # endpoint Ollama distant ; vide → localhost
    push_token: str             # jeton d'ingestion télémétrie push (POST /sensors)

    # --- Identités (généralisation : le code n'est PAS codé « en dur » pour un
    #     utilisateur donné ; le prénom du propriétaire et le nom de l'assistante
    #     sont configurables → KaleyAI est réutilisable telle quelle par n'importe qui.
    #     Défauts « Tille » / « Kaley » = rétro-compatibilité de l'instance d'origine.)
    owner_name: str            # prénom du propriétaire (KALEY_OWNER_NAME)
    assistant_name: str        # nom de l'assistante (KALEY_ASSISTANT_NAME)

    # --- Telegram ---
    telegram_token: str
    owner_chat_id: int | None  # None = mode setup (capture au 1er /start)

    # --- Workspace & données ---
    workspace: Path
    db_path: Path

    # --- Email (IMAP/SMTP, ex : Zoho) ---
    email_address: str
    email_password: str
    owner_email: str          # adresse perso de Tille (destinataire par défaut)
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int

    # --- Brief matinal & heartbeat ---
    timezone: str
    brief_hour: int
    heartbeat_min: int        # intervalle de vérif des mails (minutes)
    human_typing: bool        # délai de réponse "humain" (aléatoire)

    # --- Nœud distant optionnel (intégration externe via réseau privé) ---
    node_url: str         # ex. http://<hote-prive>:<port> (vide = non déployé)
    node_token: str

    budget: Budget = field(default_factory=Budget)

    # --- Helpers ---
    @property
    def has_llm(self) -> bool:
        return bool(self.openrouter_api_key)

    @property
    def has_telegram(self) -> bool:
        return bool(self.telegram_token)

    @property
    def has_email(self) -> bool:
        return bool(self.email_address and self.email_password)

    @property
    def node_pool(self) -> list:
        """Parc de nœuds distants (intégration optionnelle). Fichier de parc si
        présent (liste de {nom,url,token}), sinon repli sur le nœud unique.
        Caché par mtime : relu seulement quand le fichier change (chemin CHAUD :
        appelé à chaque tour). JSON malformé → WARNING, pas silence."""
        global _NODES_CACHE
        import json
        f = self.workspace / "node.json"
        try:
            mtime = f.stat().st_mtime
        except OSError:
            mtime = None
        if mtime is not None:
            if _NODES_CACHE[0] != mtime:
                try:
                    out = []
                    for n in json.loads(f.read_text()):
                        if n.get("url") and n.get("token"):
                            out.append({"nom": n.get("nom") or n.get("name") or "principal",
                                        "url": str(n["url"]).rstrip("/"), "token": n["token"]})
                    if not out:
                        logging.getLogger("kaley.config").warning(
                            "workspace/node.json présent mais AUCUN nœud valide (url+token requis).")
                except Exception as exc:  # noqa: BLE001
                    out = []
                    logging.getLogger("kaley.config").warning(
                        "workspace/node.json illisible (%s) — parc ignoré.", exc)
                # Cacher AUSSI le résultat vide/invalide : sinon fichier cassé =
                # relecture disque + WARNING à CHAQUE appel (chemin chaud). Le mtime
                # invalide le cache dès que le fichier est corrigé.
                _NODES_CACHE = (mtime, out)
            if _NODES_CACHE[1]:
                return _NODES_CACHE[1]
            # fichier présent mais sans nœud valide → repli env ci-dessous
        if self.node_url and self.node_token:
            return [{"nom": "principal", "url": self.node_url, "token": self.node_token}]
        return []

    @property
    def has_node(self) -> bool:
        return bool(self.node_pool)

    # Fichiers de mémoire (Markdown).
    @property
    def soul_md(self) -> Path:
        return self.workspace / "SOUL.md"

    @property
    def identity_md(self) -> Path:
        return self.workspace / "IDENTITY.md"

    @property
    def memory_md(self) -> Path:
        return self.workspace / "MEMORY.md"

    @property
    def heartbeat_md(self) -> Path:
        return self.workspace / "HEARTBEAT.md"

    @property
    def costs_md(self) -> Path:
        return self.workspace / "costs.md"

    @property
    def memory_dir(self) -> Path:
        return self.workspace / "memory"

    @property
    def logs_dir(self) -> Path:
        return self.workspace / "logs"

    @property
    def skills_dir(self) -> Path:
        return self.workspace / "skills"

    @property
    def artifacts_dir(self) -> Path:
        """Dossier d'archivage des créations de Kaley (images, PDF, docs).
        Dans ~/Documents pour être aussi accessible via le MCP fichiers."""
        raw = _env("KALEY_ARTIFACTS_DIR")
        return Path(raw).expanduser() if raw else Path.home() / "Documents" / "Kaley"


def _resolve_workspace() -> Path:
    raw = _env("KALEY_WORKSPACE")
    ws = Path(raw).expanduser() if raw else PROJECT_ROOT / "workspace"
    return ws.resolve()


def load_config() -> Config:
    workspace = _resolve_workspace()

    owner_raw = _env("TELEGRAM_OWNER_CHAT_ID")
    try:
        owner_chat_id = int(owner_raw) if owner_raw else None
    except ValueError:      # valeur malformée -> pas de crash au démarrage
        owner_chat_id = None

    cfg = Config(
        openrouter_api_key=_env("OPENROUTER_API_KEY"),
        model_default=_env("KALEY_MODEL_DEFAULT", "mistralai/mistral-small-3.2-24b-instruct"),
        model_powerful=_env("KALEY_MODEL_POWERFUL", "deepseek/deepseek-chat-v3.1"),
        model_fallback=_env("KALEY_MODEL_FALLBACK", "deepseek/deepseek-chat-v3.1"),
        model_vision=_env("KALEY_MODEL_VISION", "mistralai/mistral-small-3.2-24b-instruct"),
        model_image=_env("KALEY_MODEL_IMAGE", "google/gemini-2.5-flash-image"),
        model_reasoning=_env("KALEY_MODEL_REASONING", "qwen/qwen3-235b-a22b-thinking-2507"),
        model_stt=_env("KALEY_MODEL_STT", "google/gemini-2.5-flash"),
        model_tts=_env("KALEY_MODEL_TTS", "openai/gpt-audio-mini"),
        emergency_api_url=_env("KALEY_EMERGENCY_API_URL", ""),
        emergency_api_key=_env("KALEY_EMERGENCY_API_KEY", ""),
        emergency_api_model=_env("KALEY_EMERGENCY_API_MODEL", ""),
        model_emergency_local=_env("KALEY_EMERGENCY_MODEL", ""),
        emergency_local_url=_env("KALEY_EMERGENCY_LOCAL_URL", ""),
        push_token=_env("KALEY_PUSH_TOKEN", ""),
        telegram_token=_env("TELEGRAM_BOT_TOKEN"),
        owner_chat_id=owner_chat_id,
        email_address=_env("KALEY_EMAIL_ADDRESS"),
        email_password=_env("KALEY_EMAIL_PASSWORD"),
        owner_email=_env("KALEY_OWNER_EMAIL"),
        # `or` (regard neuf 30/07) : depuis que .env.example livre la ligne VIDE
        # (pour ne plus imposer le prénom du créateur), une valeur vide doit
        # retomber sur le défaut — sinon l'assistante appelle l'utilisateur « »
        # et la substitution remplace le nom par du vide dans tous les prompts.
        owner_name=_env("KALEY_OWNER_NAME", "Tille") or "Tille",
        assistant_name=_env("KALEY_ASSISTANT_NAME", "Kaley") or "Kaley",
        imap_host=_env("KALEY_IMAP_HOST", "imap.zoho.com"),
        imap_port=_env_int("KALEY_IMAP_PORT", 993),
        smtp_host=_env("KALEY_SMTP_HOST", "smtp.zoho.com"),
        smtp_port=_env_int("KALEY_SMTP_PORT", 465),
        workspace=workspace,
        db_path=workspace / "kaley.sqlite",
        timezone=_env("KALEY_TZ", "Europe/Paris"),
        brief_hour=_env_int("KALEY_BRIEF_HOUR", 7),
        heartbeat_min=_env_int("KALEY_HEARTBEAT_MIN", 15),
        human_typing=_env("KALEY_HUMAN_TYPING", "1").lower() not in ("0", "false", "no", "off"),
        node_url=_env("KALEY_NODE_URL").rstrip("/"),
        node_token=_env("KALEY_NODE_TOKEN"),
        budget=Budget(
            per_task=_env_float("KALEY_BUDGET_PER_TASK", 1.00),
            per_day=_env_float("KALEY_BUDGET_PER_DAY", 5.00),
            per_month=_env_float("KALEY_BUDGET_PER_MONTH", 20.00),
            max_iterations_per_task=_env_int("KALEY_MAX_ITERATIONS", 16),
        ),
    )
    ensure_workspace(cfg)
    return cfg


def ensure_workspace(cfg: Config) -> None:
    """Crée l'arborescence du workspace si absente (démarrage à vide)."""
    for d in (cfg.workspace, cfg.memory_dir, cfg.logs_dir, cfg.skills_dir,
              cfg.artifacts_dir):
        d.mkdir(parents=True, exist_ok=True)


# Instance partagée (chargée une fois).
config = load_config()


# --- Généralisation : adapter les textes à l'utilisateur courant ------------
import re as _re  # noqa: E402

_RE_TILLE = _re.compile(r"(?<![\w-])Tille(?![\w-])")
_RE_KALEY = _re.compile(r"(?<![\w-])Kaley(?![\w-])")   # « Kaley » SEUL — jamais
# dans « Kaley_Guard », « KaleyAI », NI dans le header « X-Kaley-Token » ni
# « X-Kaley-Guard » (le tiret était traité comme une frontière par \b → bug
# qui cassait toute la page /live en renommant l'assistante ; audit 26/07).


def personalize(text: str) -> str:
    """Adapte un texte (prompt système, description d'outil, message) à l'utilisateur
    courant : « Tille » → nom du propriétaire, « Kaley » → nom de l'assistante.
    NO-OP quand les noms sont ceux d'origine (rétro-compatibilité totale). Les noms
    de produits « Kaley_Guard / un nœud distant / KaleyAI » ne sont jamais touchés (bornes de mot)."""
    if not text:
        return text
    if config.owner_name != "Tille":
        text = _RE_TILLE.sub(config.owner_name, text)
    if config.assistant_name != "Kaley":
        text = _RE_KALEY.sub(config.assistant_name, text)
    return text
