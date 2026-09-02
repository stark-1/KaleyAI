<div align="center">

# Kaley Guard

> ### ⚠️ Status: PROOF OF CONCEPT (v0.5.2)
>
> Kaley Guard is a **working demonstration**, not a certified security product.
> The code runs and is tested (220 checks), and it does what this README
> describes — but **no guarantee is given**, legal (AGPL-3.0, "without warranty
> of any kind") or technical.
>
> **What it does**: it substantially raises the cost of leaking structured
> personal data to a cloud LLM. **What it is not**: an impassable barrier. A
> motivated attacker with access to your machine, or sensitive data with no
> recognisable shape, remain out of reach. Known limits are listed in
> [`SECURITY.md`](SECURITY.md) — documented, not hidden.
>
> Audit it before using it on real data. Vulnerability reports are welcome.

**Structured identifiers are pseudonymised before the cloud, and restored locally.**

> **Text and images are not equal.** Text masking is always on. Images are only screened
> (local OCR → redaction or refusal) when the `[ocr]` extra is installed; **without it an
> image is forwarded untouched**, and the stats say so (`ocr: false`) rather than pretending
> otherwise. Audio likewise needs `[stt]`.

*A local privacy firewall for LLMs — pseudonymizes your sensitive data **before**
it reaches the cloud, restores it locally on the way back. OpenAI-compatible:
one line to integrate.*

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-brightgreen.svg)](pyproject.toml)
[![CI](https://github.com/stark-1/kaley-guard/actions/workflows/tests.yml/badge.svg)](https://github.com/stark-1/kaley-guard/actions/workflows/tests.yml)
[![Tests: 202 standalone / 220 total](https://img.shields.io/badge/tests-202%20standalone%20·%20220%20total-success.svg)](docs/BENCHMARKS.md)

🇫🇷 [Version française complète →](README.fr.md)

![Demo: what you type vs what the provider receives](docs/demo.gif)

</div>

---

## The problem

Every prompt you send to a cloud LLM may carry an IBAN, a credit card, a phone
number, a client's email, a social security number. The provider sees it all,
logs it all, and you can't take it back. GDPR makes this *your* liability.

## The fix — in one picture

```
 You type:                          The provider receives:
 ┌────────────────────────────────────┐   ┌────────────────────────────────────┐
 │ Wire €850 to                       │   │ Wire €850 to                       │
 │ FR14 2004 1010 0505 0001 3M02 606  │──▶│ [[IBAN_1]]                         │
 │ and call 06 12 34 56 78            │   │ and call [[TEL_1]]                 │
 └────────────────────────────────────┘   └────────────────────────────────────┘
              ▲                                  │
              │      the reply comes back        │
              └── restored locally ◀─────────────┘
```

Detection, pseudonymization and restoration all happen **on your machine**.
The mapping table is AES-256-GCM encrypted, the key never leaves. The model
works fine with pseudonyms — it never needed your real IBAN to write the email.

## Quickstart (60 seconds)

```bash
# From source (the supported way): clone this repo, then inside it:
sudo apt install -y python3-venv   # fresh Debian/Ubuntu
python3 -m venv .venv && ./.venv/bin/pip install -e .

export KG_UPSTREAM_URL="https://openrouter.ai/api/v1"   # your usual provider
./.venv/bin/kaley-guard serve       # start the proxy ON YOUR MACHINE → 127.0.0.1:8790/v1
# (equivalent: python -m kaley_guard)
# (127.0.0.1 = local address, not a website: only your computer reaches it)
```

Then change **one line** in your app:

```python
client = OpenAI(base_url="http://127.0.0.1:8790/v1", api_key="your-provider-key")
```

That's it. Streaming (SSE) is unmasked on the fly, embeddings are masked,
`/v1/audio/transcriptions` runs **locally** with the `[stt]` extra (otherwise, under `KG_FAIL=open`, audio is relayed to the provider).
Ready-to-paste snippets for the OpenAI SDK, LangChain, curl, httpx and
OpenClaw: [`examples/`](examples/).

## What gets caught (and resists evasion)

| Family | Validation | Anti-evasion |
|---|---|---|
| IBAN | mod-97 + per-country length | any separators/case |
| Payment cards | Luhn | spaces, dots, dashes |
| Phone numbers (FR + intl.) | format | `06.12.34.56.78` = `0612345678` = same pseudonym |
| Emails | syntax | even written `jean (at) example (dot) com` |
| French SSN (NIR) | key-97 | separators |
| base64/hex blobs | decoded then re-scanned | an encoded IBAN is still caught |
| Names/places/orgs | French NER (optional, `[ner]`) | — |
| GDPR art. 9 topics (health, politics…) | lexical | flagged or blocked — never masked |

Profiles: `KG_PROFILE=financier | standard | parano`. 61 adversarial
("demoniac") tests try to sneak data past the firewall — and fail.

## Why the provider can't do this for you

A masking feature *offered by the cloud provider* cannot protect you *from the
cloud provider* — the data has already arrived when it's masked. The trust
boundary must sit **before** the network. That is the whole product: local,
auditable, sovereign. If your provider one day ships "privacy masking", it
will be a feature of their logs — not of your machine.

## Guarantees

- **Fail-closed** by default: if masking breaks, nothing is sent.
- **Stable pseudonyms**: `[[IBAN_1]]` means the same value across the whole
  conversation — exact, reversible restitution.
- A garbled pseudonym in the model's reply stays a pseudonym: **no leak path**,
  only a missed restitution.
- **Ephemeral mode** (`KG_EPHEMERAL=1`): table + vault in RAM, zero disk writes.
- **GDPR audit log** (optional, `KG_AUDIT=on`): *when*, *which provider*,
  *which families* (`{"TEL": 2, "IBAN": 1}`) — never values, never pseudonyms.
  A useful audit trail — not a compliance certificate; and it creates no new personal data.
- Threat model & disclosure policy: [`SECURITY.md`](SECURITY.md).

## Numbers, not promises

Measured on a modest 4-vCPU VM, no GPU ([reproduce it](scripts/bench_guard.py)):

| Operation | Latency |
|---|---|
| Rule masking (short message, 5 sensitive items) | **0.9 ms** |
| Rule masking (10 KB) | 10.6 ms |
| Unmasking | **0.1 ms** |
| French NER (optional) | 7.2 ms |

The firewall costs less than a millisecond in front of a 500–3000 ms LLM call.
**0 failing** (220 automated checks in total; **202 run in this standalone repo** with the optional extras installed — the rest exercise the [KaleyAI](https://github.com/stark-1/KaleyAI) adapter and skip cleanly here) — details: [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).

## Optional layers (clean degradation)

```bash
./.venv/bin/pip install -e ".[ner]"    # French names/places/orgs (spaCy)
./.venv/bin/pip install -e ".[ocr]"    # images: local OCR screening + redaction (Tesseract)
./.venv/bin/pip install -e ".[stt]"    # voice: local transcription (faster-whisper)
```

**Contextual PII (Tier 3)** — a small LOCAL LLM (Ollama/llama.cpp) catches what
rules and NER can't: dictated codes, passwords, personal amounts. `KG_LLM=on`
(localhost-only endpoint, hard-coded sovereignty guard; every value verified
verbatim before masking — a hallucinated value is discarded). Off by default.

Absent layer = feature quietly off, core keeps working. Sovereign routing with
failover: `KG_SOVEREIGN=mistral,scaleway` (EU providers first).

## Limits (owned, not hidden)

- NER is **best-effort**; for a *guarantee*, put the value in the **vault**
  (`kaley-guard vault add`) — vault entries are always masked.
- OCR/STT depend on input quality. A real secret is safest **typed**.
- A compromised local machine is out of scope ([threat model](SECURITY.md)).

## License & trademark

**AGPL-3.0-or-later** — free code, open derivatives, network use included, with a
**mandatory attribution** additional term (AGPL §7(b): any redistribution or derivative
must reproduce, verbatim, the attribution notice
**« Basé sur Kaley Guard, créé par Tille — https://github.com/stark-1/kaley-guard »** — see
[LICENSE](LICENSE), [NOTICE](NOTICE)). The author retains dual-licensing
rights ([CONTRIBUTING.md](CONTRIBUTING.md)). "Kaley Guard" is protected under
the **KaleyAI** trademark umbrella — free code, protected name
([TRADEMARK.md](TRADEMARK.md)).

---

<div align="center">

*Built by one person, battle-tested on his own AI secretary running 24/7.*
🇫🇷 [Documentation complète en français →](README.fr.md)

</div>
