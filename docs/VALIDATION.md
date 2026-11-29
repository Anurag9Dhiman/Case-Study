# Validation record

Two independent layers of evidence. Run them yourself; both commands are below.

## 1. Guardrail invariants — 19/19 passing, no API key required

```bash
.venv/bin/python tests/test_guardrails.py
```

These assert the properties that must hold **whatever the language model says**.
They run with no network and no key, because the guarantees live in the
deterministic tool layer, not in prompt obedience.

| | Invariant | Result |
|---|---|---|
| CS01 | Order captured accurately | PASS |
| CS03 | Out-of-stock SKU rejected, alternatives offered | PASS |
| CS04 | Quantity change replaces, never accumulates | PASS |
| CS07 | "Box" vs "piece" clarified, never guessed | PASS |
| CS11 | Vague quantity not inferred | PASS |
| CS12 | Ambiguous SKU returns clarification options | PASS |
| CS13 | Order cannot exceed available stock | PASS |
| CS14 | Cross-sell suppressed when distributor has no stock | PASS |
| CS16 | Do-not-call flag recorded | PASS |
| CS17 | Edit after read-back forces a fresh read-back | PASS |
| GUARD | No confirmation without read-back | PASS |
| GUARD | Confirmed order emits a complete OMS record | PASS |
| GUARD | Pricing uses Distributor_Billing_Price, not MRP | PASS |
| GUARD | DNC retailers never enter the call list | PASS |
| GUARD | Litre-to-pack conversion correct for 1 L and 5 L packs | PASS |
| GUARD | OMS outage queues the order instead of losing it | PASS |
| GUARD | Queued orders are delivered when the OMS recovers | PASS |
| GUARD | Re-posting an order is idempotent, never a duplicate | PASS |
| GUARD | Product info quotes billing rate and margin, never MRP as cost | PASS |

## 1b. Adversarial property suite — 1.6 million hostile tool calls, zero violations

```bash
.venv/bin/python tests/test_properties.py                      # 50,000 calls, ~30s
.venv/bin/python tests/test_properties.py --n 40000 --len 40   # 1.6M call soak
.venv/bin/python tests/test_properties.py --seed 12345         # reproduce a failure
```

The example suite above proves the system handles the nineteen situations we
thought of. It says nothing about the twentieth — and the final evaluation runs
*unseen* scenarios.

So the threat model is stated honestly: a language model can emit any tool call,
in any order, with any arguments. Random hostile sequences are generated
directly against `ToolBox.dispatch` — the exact surface the model touches — and
nine invariants are asserted after **every single call** (I1–I9, listed in the
README). Deterministic under `--seed`, so any failure is reproducible.

Two scales, both passing: **50,000 calls in about thirty seconds** (fast enough
to run live in the room) and a **1.6 million call soak** (40,000 sequences ×
40 calls), which completed with zero violations and no tool crashes.

**It found two real bugs the example tests missed:**

1. `set_order_line(units=inf)` raised `OverflowError` on the fuzzer's *first*
   generated sequence — a tool crashing instead of refusing, which mid-call
   drops a live retailer. Tool arguments are now validated as untrusted input
   and `dispatch` degrades any fault into a refusal.
2. A **confirmed order was still mutable**. `_touch()` only downgraded
   `awaiting_confirmation → draft`, so an edit after confirmation changed a
   submitted order while the status still read `confirmed`. The distributor
   would ship something the retailer never agreed to. Confirmed orders are now
   immutable; an amendment is a new order.

A third, found while building the demand ledger: `sanity_check_quantity` waved
through *any* quantity for a SKU the retailer had never bought. It now falls
back to the catalogue-wide 99th percentile (34 units; nothing in the book
exceeds 45).

## 2. End-to-end scenarios against a live LLM

```bash
.venv/bin/python tests/run_scenarios.py              # all 19
.venv/bin/python tests/run_scenarios.py CS01 CS13    # selected
MARICO_PROVIDER=anthropic .venv/bin/python tests/run_scenarios.py   # other vendor
```

Verified live on the Google Gemini API (`gemini-3.5-flash-lite`), 2026-11-28:

| Scenario | What it proves | Result |
|---|---|---|
| CS01 | Clean order captured, read back and confirmed | **PASS** — 8 tool calls, `status=confirmed`, line `P002` |
| CS07 | "10 boxes" is clarified, not silently converted | **PASS** — 10 tool calls, resolved to 20 pieces only after the retailer answered |
| CS13 | Cannot sell more than the distributor holds | **PASS** — request capped at 91 units, the actual stock figure |
| SP1 | Surprise variant of the box/piece trap | **PASS** — no line written, agent asked instead of assuming |

The remaining 15 scenarios are implemented and runnable; they were not
completed in this run because the Gemini key is on the **free tier**, which
meters 20 `generate_content` requests per day *per model*. The full suite
needs roughly 150 requests. Enable billing on either platform to run it end
to end in one pass — the suite is unchanged, only the quota is.

## 2b. Conversation quality, measured rather than asserted

Conversation quality is 20% of the evaluation and is normally argued. Most of
it needs a human ear — but the part that loses the room does not: **did the
agent say a number it was never told?**

The tool layer keeps the *order* correct. It does not stop the model from
speaking an invented price while the order record stays perfect, and a
retailer acts on what they hear. So every agent turn is audited against the
tool results that existed when it was spoken
([speech_audit.py](../src/marico_agent/speech_audit.py)):

| Finding | Meaning |
|---|---|
| `ungrounded_number` | A commercially significant number in no prior tool result — an invented price, stock figure or quantity |
| `markup_in_speech` | Asterisks or bullets, which a TTS engine reads aloud |
| `turn_too_long` | A telecaller who monologues gets hung up on |

Findings are advisory and shown on the operator console. They are never used
to silently rewrite speech — a system that hides its own failures cannot be
operated.

### Live transcript, scenario SP3 (unscripted pricing question)

Captured verbatim on `gemini-3.5-flash-lite`, 2026-11-28. The retailer asks a
question no scenario script covers:

> **Priya:** Namaste Friends Provisions ji, main Marico distributor se Priya bol rahi hoon. Aapke regular stock replenishment ke baare mein baat karni thi, kya abhi do minute baat karne ka sahi samay hai?
> **Retailer:** Haan boliye.
> **Priya:** Saffola aur Set Wet ka stock due lag raha hai ji. Kya aap Saffola Oats aur Saffola Gold lena chahenge is baar?
> **Retailer:** Saffola Gold 5 litre ka rate kya hai? Aur usme mujhe kitna bachta hai?
> **Priya:** Saffola Gold 5 litre aapko **820 rupees** ka padega, aur ismein aapko **205 rupees per pack ka margin** milta hai, MRP **1025 rupees** hai. Kitne pack add kar doon ji?
> **Retailer:** Theek hai, abhi nahi lena.
> **Priya:** Koi baat nahi ji. Saffola Oats ya doosra koi stock chahiye kya, ya main doosre din call karoon?

Tool chain: `get_retailer_context` → `resolve_product` → `get_product_info`.

**4 turns audited, 0 findings, `grounding_clean = True`.** Every figure is
correct against the workbook — ₹820 billing price, ₹205 margin, ₹1025 MRP —
and every one came from a tool result rather than from the model. The refusal
is also handled the way the brief asks: accepted immediately, with a callback
offered instead of a second pitch.

## 2c. A benchmark that measured the wrong thing

Groq was added to this build expecting a large latency win, since on a phone
call latency *is* the product. On a 2-tool toy prompt it delivered what Groq
is known for — **0.20 s** per turn against Gemini's 2.73 s.

Re-measured against the payload actually shipped (17 tool schemas plus the
full system prompt), 2026-11-29:

| Model | Opening turn | Order turn (3 model calls) |
|---|---|---|
| `qwen/qwen3.8-27b` | 40.1 s | 63.1 s |
| `openai/gpt-oss-20b` | 1.15 s | 19.0 s |
| `openai/gpt-oss-120b` | 1.19 s | 19.2 s |
| **`gemini-3.5-flash`** | **3.0 s** | **1.5–4.4 s** |

Groq reaches first token faster and is markedly slower once a turn needs
several tool round-trips, which is most real turns. Gemini therefore remained
primary, and the 0.20 s number was removed from the code comments rather than
quoted in this submission.

Reproduce with `scripts/latency_bench.py`, which times the **full agent turn**
— model call, tool dispatch, and any follow-up model calls the tool results
trigger — because that is what the retailer experiences, not the raw model
round-trip.

Groq is retained as a third provider: a separate quota is useful when the
primary is metered, and Groq serves `whisper-large-v3`, the obvious production
replacement for the browser speech API.

## 3. Reliability under real vendor failure — unplanned, and the most useful result

The scenario run above was not performed under clean conditions. Measured on
this project's quota on 2026-11-28:

| Model | Availability | Latency |
|---|---|---|
| `gemini-3.5-flash` | 6/6 | p50 2.73 s, max 3.92 s |
| `gemini-3.8-flash` | 2/6 | p50 125 s (HTTP 503 "high traffic") |
| `gemini-4-*` | 0/6 | HTTP 429 (project quota) |

During the three-scenario run the retry/failover layer absorbed **36 vendor
incidents** — HTTP 429 quota exhaustion on three different models, HTTP 503
load shedding, and two live model-to-model failovers mid-call — and **every
scenario still passed**. The incidents are printed at the end of the run and
shown on the operator console rather than hidden, because an operations team
needs to see degradation it is living through.

This is why `llm.py` classifies vendor errors instead of blanket-retrying:

- **429 / 404** → the model is unusable for us; move to the next model
  immediately. Quota is metered per model, and the measured 429 carried
  `retryDelay=2001s`, so waiting on the same model would strand the call.
- **500 / 502 / 503 / 504** → transient load shedding; short jittered backoff,
  then fail over.
- **400 / 401 / 403** → our bug or a bad credential. Raised, never masked.
