# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Isolation d'exécution pour run_shell / run_python.

Le « bac à sable » d'origine n'était qu'un dossier de travail + une denylist :
les commandes tournaient avec les pleins droits de Tille. Ce module ajoute une
vraie isolation quand c'est possible :

  - **bubblewrap** (``bwrap``) si disponible : système de fichiers monté en
    LECTURE SEULE (seul le dossier sandbox et ``/tmp`` sont accessibles en
    écriture), namespaces PID/IPC/UTS isolés, ``--die-with-parent``, et
    environnement nettoyé (``--clearenv``). Les secrets sur disque (.env,
    mcp.json, coffre chiffré, token Google, ~/.ssh, ~/.aws, ~/.gnupg,
    ~/.config/gh, ~/.docker, ~/.kube, profil navigateur) sont masqués par une
    LISTE EXPLICITE — c'est une denylist, pas une garantie d'exhaustivité : un
    secret rangé ailleurs resterait lisible. Le réseau est coupé par défaut
    (``--unshare-net``), ce qui borne fortement l'exfiltration : le code exécuté
    ne voit donc ni les clés API ni les sessions de Kaley, et ne peut exfiltrer.
  - **limites de ressources** (CPU, taille de fichier, mémoire virtuelle,
    core dump) via ``setrlimit``, appliquées DANS TOUS LES CAS — même sans
    bwrap — pour borner les boucles folles et les fuites mémoire.

Si bwrap est absent, on retombe proprement sur l'ancien comportement (dossier
sandbox + denylist + timeout) PLUS les limites de ressources : déjà plus sûr.

Réglages (variables d'environnement, .env) :
  KALEY_SANDBOX        = auto | bwrap | off   (def. auto)
  KALEY_SANDBOX_NET    = 1 | 0                 (def. 0 : réseau coupé)
  KALEY_SANDBOX_MEM_MB = mémoire virtuelle max (def. 2048 ; 0 = illimité)
  KALEY_SANDBOX_CPU_SEC= temps CPU max         (def. 60 ; 0 = illimité)
  KALEY_SANDBOX_FSIZE_MB = taille fichier max  (def. 256 ; 0 = illimité)
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

_BWRAP = shutil.which("bwrap")


def _mode() -> str:
    """Backend effectif : 'bwrap' ou 'off'."""
    want = os.environ.get("KALEY_SANDBOX", "auto").strip().lower()
    if want == "off":
        return "off"
    if want == "bwrap":
        # Demande EXPLICITE d'isolation : on refuse plutôt que de dégrader en
        # silence (audit 26/07 — « off » silencieux = fausse sécurité).
        if not _BWRAP:
            raise RuntimeError(
                "KALEY_SANDBOX=bwrap demandé mais bubblewrap est absent "
                "(installe `bubblewrap`, ou mets KALEY_SANDBOX=auto/off en connaissance de cause).")
        return "bwrap"
    # auto
    return "bwrap" if _BWRAP else "off"


def _allow_net() -> bool:
    # Réseau COUPÉ par défaut dans le bac à sable (anti-exfiltration via run_shell
    # sur injection de prompt) ; opt-in explicite KALEY_SANDBOX_NET=1 si une tâche
    # shell a réellement besoin du réseau. Les outils web (fetch_url, download_file,
    # web_search) tournent hors sandbox et ne sont pas concernés.
    return os.environ.get("KALEY_SANDBOX_NET", "0").strip() == "1"


def _limits() -> dict:
    def _mb(name, default):
        try:
            return int(os.environ.get(name, default))
        except (ValueError, TypeError):
            return default
    return {
        "mem_mb": _mb("KALEY_SANDBOX_MEM_MB", 2048),
        "cpu_sec": _mb("KALEY_SANDBOX_CPU_SEC", 60),
        "fsize_mb": _mb("KALEY_SANDBOX_FSIZE_MB", 256),
    }


def resource_limiter():
    """Renvoie un preexec_fn (ou None) qui pose des rlimits dans l'enfant.

    Sûr : ce sont des limites PAR PROCESSUS, posées uniquement dans le
    sous-processus exécuté — elles n'affectent jamais le bot lui-même.
    """
    if os.name != "posix":
        return None
    lim = _limits()

    def _apply():  # exécuté dans l'enfant après fork(), avant exec()
        import resource
        triples = []
        if lim["mem_mb"] > 0:
            triples.append((resource.RLIMIT_AS, lim["mem_mb"] * 1024 * 1024))
        if lim["cpu_sec"] > 0:
            triples.append((resource.RLIMIT_CPU, lim["cpu_sec"]))
        if lim["fsize_mb"] > 0:
            triples.append((resource.RLIMIT_FSIZE, lim["fsize_mb"] * 1024 * 1024))
        triples.append((resource.RLIMIT_CORE, 0))
        for res, val in triples:
            try:
                resource.setrlimit(res, (val, val))
            except (ValueError, OSError):
                pass

    return _apply


def _bwrap_argv(sandbox_dir: str, allow_net: bool | None = None, persistent: bool = False) -> list[str]:
    """Options bwrap : tout en lecture seule, sandbox + /tmp en écriture,
    namespaces isolés, environnement minimal (sans secrets)."""
    venv_bin = str(Path(sys.executable).parent)
    path = f"{venv_bin}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    lang = os.environ.get("LANG", "C.UTF-8")
    argv = [
        _BWRAP,
        "--ro-bind", "/", "/",          # tout le FS en lecture seule…
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",              # /tmp éphémère
        "--bind", sandbox_dir, sandbox_dir,  # …sauf le bac à sable (RW)
        "--chdir", sandbox_dir,
        "--unshare-pid", "--unshare-ipc", "--unshare-uts",
        # --die-with-parent : un shell one-shot ne doit JAMAIS survivre à Kaley.
        # Exception (audit 27/07) : `lancer_service` promet un service qui tourne
        # en fond — avec die-with-parent il mourait à chaque redémarrage du
        # cerveau, donc à chaque /maj, sans que personne ne soit prévenu (le
        # registre purgeait le PID en silence). L'isolation reste entière : seule
        # la laisse au processus parent est retirée, et uniquement sur demande.
        *([] if persistent else ["--die-with-parent"]),
        "--clearenv",                   # pas de fuite de clés API dans le code exécuté
        "--setenv", "PATH", path,
        "--setenv", "HOME", sandbox_dir,
        "--setenv", "TMPDIR", "/tmp",
        "--setenv", "LANG", lang,
        "--setenv", "LC_ALL", os.environ.get("LC_ALL", lang),
        "--setenv", "TERM", "dumb",
        "--setenv", "PYTHONUNBUFFERED", "1",
    ]
    # Masquer les secrets sur disque (le ro-bind global les rendrait lisibles
    # malgré --clearenv). Fichiers -> /dev/null en lecture seule ; dossiers
    # sensibles -> tmpfs vide. Couvre clés API, coffre chiffré, identifiants
    # Google/SSH/cloud, et la session/cookies du navigateur de Kaley.
    try:
        from kaley.config import config, PROJECT_ROOT
        from kaley import pc
        home = Path.home()
        masked_files = [
            PROJECT_ROOT / ".env",
            config.workspace / "mcp.json",
            PROJECT_ROOT / "secrets.bundle.enc",   # coffre chiffré
            # Secrets de Kaley_Guard : la CLÉ AES, le coffre et la table
            # pseudonyme↔valeur. Sans eux, un simple `cat` renvoyait tout au LLM
            # (donc au cloud) — la sandbox protégeait les clés API mais pas les
            # données personnelles que Guard existe pour protéger (audit 26/07).
            config.workspace / ".guard_key",
            config.workspace / ".guard_vault.json",
            config.workspace / ".guard_map.enc",
            config.workspace / "kaley.sqlite",     # mémoire + conversations
            config.workspace / "kaley.sqlite-wal",
            config.workspace / "kaley.sqlite-shm",
            config.workspace / "SOUL.md",
            config.workspace / "IDENTITY.md",
            config.workspace / "MEMORY.md",
            config.workspace / "PROJET.md",
            # Fichiers d'identifiants fréquents (audit externe 2026-07-26)
            home / ".netrc", home / ".git-credentials", home / ".pypirc",
            home / ".npmrc", home / ".claude.json",
        ]
        for secret in masked_files:
            if secret.exists():
                argv += ["--ro-bind", "/dev/null", str(secret)]
        masked_dirs = [
            config.workspace / "google",           # token OAuth Google
            home / ".ssh", home / ".aws", home / ".gnupg",
            home / ".config" / "gcloud",
            # Identifiants d'outils dev fréquents (audit externe 2026-07-26) :
            home / ".config" / "gh", home / ".config" / "hub",   # GitHub CLI
            home / ".docker", home / ".kube",                     # registries / clusters
            home / ".claude",                                     # sessions assistant (dossier)
            pc.BROWSER_PROFILE,                     # cookies/session Google du navigateur
        ]
        for d in masked_dirs:
            try:
                if d.exists():
                    argv += ["--tmpfs", str(d)]
            except OSError:
                pass
    except Exception as exc:  # noqa: BLE001
        # FAIL-CLOSED (audit 26/07) : si le masquage des secrets échoue, on ne
        # lance PAS un bac à sable qui les exposerait — mieux vaut pas d'exécution
        # qu'une exécution qui voit .env, la clé AES et toute la mémoire.
        raise RuntimeError(f"bac à sable : masquage des secrets impossible ({exc})") from exc
    net = _allow_net() if allow_net is None else allow_net
    if not net:
        argv += ["--unshare-net"]
    # --new-session : coupe l'injection TIOCSTI dans le terminal parent
    argv += ["--new-session"]
    return argv


def build_command(cmd, *, shell: bool, sandbox_dir: str, allow_net: bool | None = None,
                  persistent: bool = False):
    """Transforme (cmd, shell) en (argv_ou_str, use_shell) à exécuter.

    - backend 'off' : renvoie la commande inchangée (ancien comportement).
    - backend 'bwrap' : enveloppe dans bwrap et renvoie toujours un argv (exec).
    """
    if _mode() == "off":
        return cmd, shell
    base = _bwrap_argv(sandbox_dir, allow_net=allow_net, persistent=persistent)
    inner = ["/bin/bash", "-c", cmd] if shell else list(cmd)
    return base + ["--", *inner], False


def describe() -> str:
    """Résumé lisible de l'état du bac à sable (pour diag / rapport)."""
    if _mode() == "off":
        why = "désactivé (KALEY_SANDBOX=off)" if os.environ.get("KALEY_SANDBOX", "").lower() == "off" \
            else "bwrap absent — dossier + denylist + limites ressources seulement"
        return f"isolation: OFF ({why})"
    lim = _limits()
    net = "réseau ON" if _allow_net() else "réseau OFF"
    return (f"isolation: bwrap (FS lecture seule + sandbox RW, namespaces PID/IPC, "
            f"env nettoyé, {net}, mém {lim['mem_mb']}Mo / CPU {lim['cpu_sec']}s / "
            f"fichier {lim['fsize_mb']}Mo)")
