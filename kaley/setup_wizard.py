# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Assistant de configuration interactif — `python -m kaley setup`.

But : rendre Kaley utilisable « telle quelle » par un nouvel arrivant en quelques
questions, sans éditer de code. Écrit un `.env` de départ (à partir de
`.env.example`) et sème une personnalité (`workspace/SOUL.md`) depuis
`SOUL.example.md`.

Principes :
- Ne JAMAIS écraser un `.env` existant sans confirmation explicite (protège une
  installation en production).
- Sûr en mode non-interactif (pas de TTY) : affiche les instructions et sort.
- N'écrit que des clés ; ne démarre aucun service.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        ans = input(f"  {prompt}{suffix} : ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  (interrompu)")
        raise SystemExit(1)
    return ans or default


def _ask_secret(prompt: str) -> str:
    # Pas de masquage (les clés sont en clair dans .env de toute façon) ; on
    # accepte vide pour « je remplirai plus tard ».
    return _ask(prompt + " (Entrée = plus tard)")


def _set_env_line(text: str, key: str, value: str) -> str:
    """Remplace `KEY=...` dans le contenu, ou l'ajoute si absente."""
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
    line = f"{key}={value}"
    if pattern.search(text):
        return pattern.sub(lambda _: line, text)
    return text.rstrip("\n") + f"\n{line}\n"


def _check_bot_free(token: str) -> None:
    """Telegram n'accepte qu'UNE connexion par bot : si ce token est déjà utilisé
    ailleurs (autre machine, autre instance), les deux se battent et l'autre
    tombe. On le détecte ICI, au moment de la saisie — pas au premier crash."""
    import json
    import urllib.error
    import urllib.request
    # timeout=2 (et PAS 0) : seul un vrai long-polling entre en conflit avec
    # l'autre instance et déclenche le 409. Avec timeout=0 Telegram répond 200
    # même quand un autre process poll — faux « libre », le pire des cas.
    url = f"https://api.telegram.org/bot{token}/getUpdates?timeout=2&offset=-1"
    try:
        with urllib.request.urlopen(url, timeout=12) as r:
            name = "?"
            try:
                with urllib.request.urlopen(
                        f"https://api.telegram.org/bot{token}/getMe", timeout=8) as g:
                    name = json.load(g).get("result", {}).get("username", "?")
            except Exception:  # noqa: BLE001
                pass
            r.read()
            print(f"  ✅ bot @{name} joignable et libre.")
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            print("  ⚠️  CE BOT EST DÉJÀ UTILISÉ par une autre instance en cours !")
            print("     Deux instances sur le même token = les deux se coupent")
            print("     mutuellement (erreur 409). Crée un AUTRE bot avec @BotFather")
            print("     pour cette installation, ou arrête l'autre instance.")
        elif exc.code == 401:
            print("  ⚠️  Token refusé par Telegram (401) — vérifie le copier-coller.")
        else:
            print(f"  ⚠️  Telegram a répondu {exc.code} — à vérifier.")
    except Exception:  # noqa: BLE001 — réseau coupé : on n'empêche pas l'install
        print("  (vérification du bot impossible — réseau ? on continue.)")


def run() -> int:
    print("\n=== Assistant de configuration Kaley ===\n")

    if not sys.stdin.isatty():
        print("  Pas de terminal interactif détecté.")
        print("  Copie .env.example en .env et remplis-le à la main, puis :")
        print("    systemctl --user start kaley   (ou : python -m kaley.main)\n")
        return 0

    env_path = ROOT / ".env"
    example = ROOT / ".env.example"
    if not example.exists():
        print("  ✗ .env.example introuvable — dépôt incomplet ?")
        return 1

    if env_path.exists():
        print(f"  ⚠️  Un .env existe déjà ({env_path}).")
        ans = _ask("Le sauvegarder en .env.bak et reconfigurer ? (o/N)", "N")
        if ans.lower() not in ("o", "oui", "y", "yes"):
            print("  Abandon — .env conservé intact.\n")
            return 0
        shutil.copy2(env_path, ROOT / ".env.bak")
        print("  → sauvegardé en .env.bak")

    text = example.read_text(encoding="utf-8")

    print("\n— Identités —")
    assistant = _ask("Nom de ton assistante", "Kaley")
    owner = _ask("Ton nom d'usage (comment elle t'appelle)", "Tille")
    tz = _ask("Fuseau horaire (ex. Europe/Paris)", "Europe/Paris")
    brief_h = _ask("Heure du brief matinal (0-23)", "7")
    owner_email = _ask("Ton email (destinataire par défaut, optionnel)", "")

    print("\n— Cerveau (LLM) —")
    print("  Kaley parle via OpenRouter. Crée une clé sur openrouter.ai/keys")
    or_key = _ask_secret("Clé OPENROUTER_API_KEY")

    print("\n— Canal Telegram (recommandé) —")
    print("  Crée un bot avec @BotFather, récupère le token. Ton chat_id : @userinfobot")
    tg_token = _ask_secret("TELEGRAM_BOT_TOKEN")
    if tg_token:
        _check_bot_free(tg_token)
    tg_chat = _ask("Ton TELEGRAM_OWNER_CHAT_ID (optionnel)", "")

    # — Capacités OPTIONNELLES (retour test VM 29/07 : l'assistant s'arrêtait aux
    # 2 clés vitales sans même DIRE que le reste existe — l'utilisateur découvrait
    # les capacités en fouillant .env.example). On propose, on n'impose jamais :
    # Entrée = plus tard, et chaque clé absente laisse l'outil inerte, sans erreur.
    optional: list[tuple[str, str]] = []
    print("\n— Capacités optionnelles — (Entrée = configurer plus tard)")
    print("  Le détail et l'obtention de chaque clé : docs/GUIDE_CLES_API.md")

    if _ask("  Recherche web (Tavily, 1000 crédits gratuits) ? (o/N)", "N").lower() in ("o", "oui", "y"):
        optional.append(("TAVILY_API_KEY", _ask_secret("  TAVILY_API_KEY")))

    if _ask("  Email de l'assistante (IMAP/SMTP, lecture+envoi) ? (o/N)", "N").lower() in ("o", "oui", "y"):
        optional.append(("KALEY_EMAIL_ADDRESS", _ask("  Adresse email dédiée")))
        optional.append(("KALEY_EMAIL_PASSWORD", _ask_secret("  Mot de passe d'APPLICATION (pas celui du compte)")))
        optional.append(("KALEY_IMAP_HOST", _ask("  Hôte IMAP", "imap.zoho.com")))
        optional.append(("KALEY_SMTP_HOST", _ask("  Hôte SMTP", "smtp.zoho.com")))

    if _ask("  Téléphonie Twilio (SMS + appels réels, payant) ? (o/N)", "N").lower() in ("o", "oui", "y"):
        optional.append(("TWILIO_ACCOUNT_SID", _ask_secret("  TWILIO_ACCOUNT_SID")))
        optional.append(("TWILIO_AUTH_TOKEN", _ask_secret("  TWILIO_AUTH_TOKEN")))
        optional.append(("TWILIO_NUMBER", _ask("  Numéro Twilio (+33…)")))
        optional.append(("TWILIO_OWNER_NUMBER", _ask("  TON numéro (+33…, seul autorisé)")))

    if _ask("  Autres (DeepL / Todoist / GitHub / Obsidian) ? (o/N)", "N").lower() in ("o", "oui", "y"):
        optional.append(("DEEPL_API_KEY", _ask_secret("  DEEPL_API_KEY")))
        optional.append(("TODOIST_API_TOKEN", _ask_secret("  TODOIST_API_TOKEN")))
        optional.append(("GITHUB_TOKEN", _ask_secret("  GITHUB_TOKEN")))
        optional.append(("OBSIDIAN_VAULT_PATH", _ask("  Chemin du vault Obsidian")))

    for key, val in [
        ("KALEY_ASSISTANT_NAME", assistant),
        ("KALEY_OWNER_NAME", owner),
        ("KALEY_TZ", tz),
        ("KALEY_BRIEF_HOUR", brief_h),
        ("KALEY_OWNER_EMAIL", owner_email),
        ("OPENROUTER_API_KEY", or_key),
        ("TELEGRAM_BOT_TOKEN", tg_token),
        ("TELEGRAM_OWNER_CHAT_ID", tg_chat),
        *optional,
    ]:
        text = _set_env_line(text, key, val)

    env_path.write_text(text, encoding="utf-8")
    print(f"\n  ✓ .env écrit ({env_path})")

    # Personnalité de départ
    soul_example = ROOT / "SOUL.example.md"
    workspace = Path(os.environ.get("KALEY_WORKSPACE") or (ROOT / "workspace"))
    soul_dst = workspace / "SOUL.md"
    if soul_example.exists() and not soul_dst.exists():
        ans = _ask("\nSemer une personnalité de départ (workspace/SOUL.md) ? (O/n)", "O")
        if ans.lower() in ("o", "oui", "y", "yes", ""):
            workspace.mkdir(parents=True, exist_ok=True)
            shutil.copy2(soul_example, soul_dst)
            print(f"  ✓ {soul_dst} — édite-la pour donner son caractère à {assistant}")

    print("\n=== Prêt ===")
    missing = [k for k, v in [("OPENROUTER_API_KEY", or_key),
                              ("TELEGRAM_BOT_TOKEN", tg_token)] if not v]
    if missing:
        print(f"  ⚠️  À compléter dans .env avant de démarrer : {', '.join(missing)}")
    done = {k for k, v in optional if v}
    skipped = []
    if "TAVILY_API_KEY" not in done: skipped.append("recherche web (TAVILY_API_KEY)")
    if "KALEY_EMAIL_ADDRESS" not in done: skipped.append("email (KALEY_EMAIL_*)")
    if "TWILIO_ACCOUNT_SID" not in done: skipped.append("téléphonie (TWILIO_*)")
    if not done & {"DEEPL_API_KEY", "TODOIST_API_TOKEN", "GITHUB_TOKEN", "OBSIDIAN_VAULT_PATH"}:
        skipped.append("DeepL/Todoist/GitHub/Obsidian")
    skipped.append("Google Gmail/Agenda/Drive (OAuth, pas une simple clé : docs/GUIDE_CLES_API.md § 2)")
    if skipped:
        print("  Capacités en attente (chaque clé absente = outil inerte, jamais d'erreur) :")
        for s in skipped:
            print(f"    · {s}")
        print("  → .env (tout y est commenté) + docs/GUIDE_CLES_API.md ; relance : python -m kaley setup")
    print(f"  {assistant} t'appellera « {owner} », fuseau {tz}.")
    print("  Démarrer :  python -m kaley.main")
    print("  (ou en service 24/7 : bash scripts/install.sh puis")
    print("   systemctl --user start kaley)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
