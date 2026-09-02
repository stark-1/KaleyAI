# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Téléphonie de Kaley (Twilio) : SMS + appels, entrants et sortants.

- server.py   : webhooks entrants (SMS, voix, media streams) sur starlette/uvicorn
- client.py   : sortant (send_sms, call_and_say)
- security.py : signature Twilio + whitelist propriétaire
- settings.py : secrets lus dans .env

Voir README.md pour la mise en place complète.
"""
