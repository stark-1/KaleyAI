# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""LangChain + Kaley_Guard : UNE ligne change (openai_api_base).

pip install langchain-openai ; proxy lancé (python -m kaley_guard).
"""
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(
    openai_api_base="http://127.0.0.1:8790/v1",   # ← Kaley_Guard
    openai_api_key="ta-cle-fournisseur",
    model="mistralai/mistral-small-3.2-24b-instruct",
)

print(llm.invoke(
    "Résume : le client Jean Dupont (jean.dupont@example.com, "
    "06 12 34 56 78) demande un remboursement sur sa carte 4974 1234 5678 9010."
).content)
# Email, téléphone et carte sont pseudonymisés avant l'envoi, restitués au retour.
