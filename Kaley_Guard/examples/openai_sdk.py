# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""SDK OpenAI officiel + Kaley_Guard : UNE ligne change (base_url).

pip install openai ; proxy lancé (python -m kaley_guard).
"""
from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:8790/v1",   # ← Kaley_Guard, au lieu du fournisseur
    api_key="ta-cle-fournisseur",          # relayée telle quelle à l'amont
)

resp = client.chat.completions.create(
    model="mistralai/mistral-small-3.2-24b-instruct",
    messages=[{"role": "user",
               "content": "Rédige un mail : je confirme le virement depuis "
                          "FR14 2004 1010 0505 0001 3M02 606, joignable au 06 12 34 56 78."}],
)
# Le fournisseur n'a JAMAIS vu l'IBAN ni le téléphone ([[IBAN_1]], [[TEL_1]]) ;
# la réponse ci-dessous les contient à nouveau, restitués en local :
print(resp.choices[0].message.content)
