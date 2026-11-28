# Validation record

Two independent layers of evidence. Run them yourself; both commands are below.

## 1. Guardrail invariants — 15/15 passing, no API key required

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
