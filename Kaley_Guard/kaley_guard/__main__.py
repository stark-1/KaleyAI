# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""CLI Kaley_Guard : `python -m kaley_guard [serve|keygen|vault|rekey]` (config KG_*).

  serve                 lancer le proxy local (défaut)
  keygen [--hex]        générer la clé AES-256 locale (ou l'imprimer en hex pour KG_KEY)
  vault add <valeur> [--label L] [--kind K]   protéger une valeur (chiffrée en local)
  vault list            lister le coffre (sans révéler les valeurs)
  vault rm <label|valeur>   retirer du coffre
  rekey                 tourner la clé AES : re-chiffre coffre + table (sauvegarde l'ancienne)
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import sys

from kaley_guard.config import GuardConfig


def _keygen(as_hex: bool) -> int:
    if as_hex:
        print(os.urandom(32).hex())
        return 0
    cfg = GuardConfig()
    if cfg.key_path.exists():
        print(f"Refus : une clé existe déjà ({cfg.key_path}) — la remplacer rendrait "
              "coffre et table illisibles. Supprime-la d'abord si c'est voulu.")
        return 1
    from kaley_guard import crypto
    k = crypto.load_or_create_key(cfg.key_path)
    print(f"Clé AES-256 générée : {cfg.key_path} (chmod 600)")
    print(f"Empreinte SHA-256   : {hashlib.sha256(k).hexdigest()[:16]}…")
    return 0


def _vault(args) -> int:
    from kaley_guard.engine import GuardEngine
    eng = GuardEngine(GuardConfig())
    if args.vcmd == "add":
        ok = eng.vault.add(args.value, args.label or "", args.kind or "SECRET")
        print(f"🔐 Protégé : « {args.label or args.value[:2]+'…'} »" if ok
              else "Valeur trop courte (min 3 caractères).")
        return 0 if ok else 1
    if args.vcmd == "rm":
        n = eng.vault.remove(args.key)
        print(f"🗑️  Retiré du coffre ({n}).") if n else print("Rien trouvé sous ce nom.")
        return 0
    # list
    items = eng.vault.list_masked()
    if not items:
        print("Coffre vide.")
        return 0
    print(f"Coffre ({len(items)}) :")
    for i in items:
        print(f"  • {i['label']} [{i['kind']}] {i['apercu']}")
    return 0


def _rekey() -> int:
    cfg = GuardConfig()
    if cfg.key_hex:
        print("Rotation impossible avec KG_KEY (clé fournie par vous) — tournez-la côté "
              "gestionnaire de secrets, puis re-chiffrez avec l'ancienne et la nouvelle.")
        return 1
    if not cfg.key_path.exists():
        print("Aucune clé locale à faire tourner.")
        return 1
    from kaley_guard import crypto
    from kaley_guard.mapping import EncryptedMapping
    from kaley_guard.vault import Vault
    v = Vault(cfg.vault_path, cfg.key_path)
    m = EncryptedMapping(cfg.key_path, cfg.map_path, cfg.ttl_days)
    items = v.items()          # déchiffrés avec l'ANCIENNE clé
    mdata = m._load()          # idem (dict complet version/counters/entries)
    backup = cfg.key_path.with_name(cfg.key_path.name + ".bak")
    backup.write_bytes(cfg.key_path.read_bytes())
    try:
        os.chmod(backup, 0o600)
    except OSError:
        pass
    crypto.atomic_write(cfg.key_path, os.urandom(32))   # NOUVELLE clé
    try:
        os.chmod(cfg.key_path, 0o600)
    except OSError:
        pass
    if items:
        v._save(items)         # re-chiffrés avec la nouvelle clé
    if mdata.get("entries"):
        m._save(mdata)
    print(f"✅ Clé tournée : coffre + table re-chiffrés. Ancienne clé sauvegardée : {backup}")
    print("   (garde-la jusqu'à confirmation que tout se relit, puis supprime-la.)")
    return 0


def _serve() -> int:
    import uvicorn

    from kaley_guard.proxy import create_app
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    cfg = GuardConfig()
    logging.getLogger("kaley_guard").info(
        "Kaley_Guard proxy sur http://%s:%s/v1 → %s (profil %s, sujets %s, %s%s)",
        cfg.host, cfg.port, cfg.upstream_url, cfg.profile, cfg.topics_mode,
        "fail-closed" if cfg.fail_closed else "fail-open",
        ", ÉPHÉMÈRE" if cfg.ephemeral else "")
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="warning")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(prog="kaley-guard",
                                description="Pare-feu de confidentialité local pour l'IA.")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="lancer le proxy local (défaut)")
    kg = sub.add_parser("keygen", help="générer une clé AES-256")
    kg.add_argument("--hex", action="store_true",
                    help="imprimer la clé en hex (pour KG_KEY) au lieu d'écrire le fichier")
    sub.add_parser("rekey", help="tourner la clé AES (re-chiffre coffre + table)")
    vp = sub.add_parser("vault", help="gérer le coffre local")
    vsub = vp.add_subparsers(dest="vcmd")
    va = vsub.add_parser("add", help="protéger une valeur")
    va.add_argument("value")
    va.add_argument("--label", default="")
    va.add_argument("--kind", default="SECRET")
    vsub.add_parser("list", help="lister le coffre (sans révéler les valeurs)")
    vr = vsub.add_parser("rm", help="retirer du coffre")
    vr.add_argument("key")
    args = p.parse_args()
    if args.cmd == "keygen":
        sys.exit(_keygen(args.hex))
    if args.cmd == "rekey":
        sys.exit(_rekey())
    if args.cmd == "vault":
        if not getattr(args, "vcmd", None):
            vp.print_help()
            sys.exit(1)
        sys.exit(_vault(args))
    sys.exit(_serve())


if __name__ == "__main__":
    main()
