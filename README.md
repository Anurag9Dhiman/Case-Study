# Marico AI-Powered General Trade Telecalling Agent

An AI sales representative that calls a General Trade retailer, converses naturally in
their own language, understands what they need to restock, recommends only what the
distributor can actually ship, captures the order, reads it back, and posts a structured
record to the distributor's order management system.

Built for the **Marico × IIT Madras AI Sales Transformation** build challenge.

---

## The design decision that matters

> **The language model runs the conversation. It is never allowed to decide a commercial fact.**

Stock levels, pricing, pack-size resolution, unit conversion, quantity caps and order
state all live in deterministic Python. The model can only *propose*; the tool layer
*rules*. A prompt-only agent will cheerfully sell out-of-stock Livon to a retailer whose
distributor has zero units of it — and it will do that live, in front of an evaluator.
This one structurally cannot.

That single choice is what makes the agent survive the surprise scenarios rather than
merely demo well.

```
  Retailer voice
        │
   ┌────▼─────┐   browser Web Speech API today
   │ STT / TTS│   (pluggable → Sarvam / Deepgram / ElevenLabs in production)
   └────┬─────┘
        │ text
   ┌────▼──────────────────────────────┐
   │ Conversation layer (swappable)    │  language, empathy, negotiation, read-back
   │ Gemini 3.5 Flash │ Claude Sonnet  │  16 tools · retry + model failover
   └────┬──────────────────────────────┘
        │ tool calls only
   ┌────▼──────────────────────────────┐
   │ DETERMINISTIC TOOL LAYER          │  ← the authority boundary
   │ resolve_sku · resolve_quantity    │
   │ check_stock · set_order_line      │
   │ cross_sell · confirm_order        │
   └────┬──────────────────────────────┘
        │
   ┌────▼──────────┐   ┌──────────────┐   ┌──────────────┐
   │ Decision      │   │ Order state  │   │ Mock OMS     │
   │ engine        │   │ machine      │   │ (JSON sink)  │
   └────┬──────────┘   └──────────────┘   └──────────────┘
        │
   ┌────▼──────────────────────────────┐
   │ Data layer — the supplied workbook│
   └───────────────────────────────────┘
```

---

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

cp .env.example .env          # add GEMINI_API_KEY or ANTHROPIC_API_KEY
.venv/bin/uvicorn app.server:app --reload --port 8000
```

Open <http://localhost:8000> in **Chrome or Edge** (the Web Speech API needs a Chromium
browser; typing works in any browser).

Pick a retailer from the ranked queue and the agent places the call. Speak into your
microphone or type as the retailer. The right-hand panel shows the order state and every
deterministic tool call as it happens — including the ones that *block* the model.

### Tests

```bash
.venv/bin/python tests/test_guardrails.py   # 15 invariants, no API key needed
.venv/bin/python tests/run_scenarios.py     # 19 end-to-end scenarios, needs an API key
MARICO_PROVIDER=anthropic .venv/bin/python tests/run_scenarios.py   # same suite, other vendor
.venv/bin/python scripts/economics.py       # unit economics + 5-lakh capacity model
```

---

## Licensed LLM platform

Two are wired up behind one interface (`src/marico_agent/llm.py`):

| | Platform | Default model | Role |
|---|---|---|---|
| Primary | **Google Gemini API** | `gemini-3.5-flash` | Conversation, tool calling |
| Failover | **Anthropic Claude API** | `claude-sonnet-5-5` | Same suite, different vendor |

```bash
MARICO_PROVIDER=anthropic .venv/bin/python tests/run_scenarios.py
```

That switch changes no business logic, because there is none in the model. It is
the clearest proof the authority boundary is real: if the guardrails held only
because one vendor follows instructions well, swapping vendors would break them.

### Model capacity is treated as a routable resource

Hosted model tiers ration and brown out. Measured on this project's quota on
2026-11-28:

| Model | Availability | Latency |
|---|---|---|
| `gemini-3.5-flash` | 6/6 | p50 **2.73 s**, max 3.92 s |
| `gemini-3.8-flash` | 2/6 | p50 **125 s** (HTTP 503) |
| `gemini-4-*` | 0/6 | HTTP 429 (quota) |

So the primary model is the **measured** one, not the newest one, and vendor
errors are classified rather than blanket-retried:

- **429 / 404** → this model is unusable; move to the next one **immediately**.
  Gemini meters requests per day *per model*, and the observed 429 carried
  `retryDelay=2001s` — waiting would strand a live call. A pool of eight models
  is eight quota buckets.
- **500 / 502 / 503 / 504** → transient load shedding; short jittered backoff,
  then fail over.
- **400 / 401 / 403** → our bug or a bad credential. Raised, never masked.

During the live scenario run this layer absorbed **36 vendor incidents** —
including two model-to-model failovers mid-call — and every scenario still
passed. Incidents are printed after each run and shown on the operator console,
because an operations team needs to see degradation it is living through.
Full record: [docs/VALIDATION.md](docs/VALIDATION.md).

> **Free-tier note.** A free Gemini key allows 20 requests per day *per model*;
> one live call costs 10–20. Enable billing before any demo — this is the ~₹2,000
> subscription the brief reimburses.

---

## What the data actually says

Auditing the workbook before writing any code surfaced four traps that shape the design.

**1. The case study's own demo script violates its own data.**
The illustrative "Sharma ji" call in the brief is unmistakably **R001 Sharma Traders**
(Jaipur, Hindi, Saffola Gold cross-sell). Two problems:

- `R001.Do_Not_Call_Flag = Yes` — that call should never have been placed.
- The script says *"aapne pichhli baar 500 ml ke 12 pieces liye the"*, but **P001
  (Parachute 500 ml) does not appear in R001's purchase history at all.**

So the agent enforces a **hard compliance gate before the model is ever invoked**.
R001, R025 and R082 appear in the console under "Blocked by compliance" and cannot be
called. Try it.

**2. `Cross_Sell_Opportunity` is a trap, not an instruction.**
For **R042, R046** (Saffola Gold → D005 holds 0 of both P006 and P007) and **R056**
(Parachute 500 ml → D006 holds 0), the recommended product is unsupplyable; 14 more are
stock-constrained. Every cross-sell is filtered through live distributor stock before
it is ever spoken.

**3. Stated preference ≠ revealed preference.**
For **32 of 100 retailers**, a brand in `Preferred_Brands` never appears in their
purchase history (R001 "prefers" Nihar but has never bought it). Recommendations are
driven by purchase history; the preference column is a weak prior only.

**4. "10 boxes" is deliberately unanswerable.**
No case-pack conversion exists anywhere in `Product_Master` — `MOQ_Units` is 1 for all
20 SKUs and `Selling_Unit` is piece / 1-litre pack / 5-litre pack / sachet. The agent
asks. It never invents a 12-per-case factor.

---

## Business logic

### When to call
A hard **do-not-call gate**, then a priority score:

```
score = 0.5 × min(days_since_last_order / purchase_frequency_days, 3)
      + 0.3 × min(typical_order_value / 10000, 1)
      + 0.2 × serviceable_fill_rate
```

The third term is the one most solutions miss: there is no point calling a retailer
whose distributor cannot currently fill their basket. **18 of 100 retailers are
currently overdue** against their own reorder cycle.

### What and how much to recommend
Replenishment basket ranked by `days_since_last_order / purchase_frequency_days`, with
quantity scaled by how far through the cycle the retailer is:

```
suggested = max(last_order_qty, avg_monthly_qty) × clamp(days/freq, 0.75, 1.5)
```

capped at 50% of distributor stock so one outlet cannot strip a distributor bare.

### When to cross-sell
At most **one** per call, after the main replenishment is settled, only if the
distributor has stock, preferring a SKU the outlet has bought before. A refusal is
accepted immediately and never re-pitched.

### When to escalate
Explicit request for a human · discount, credit or commercial-terms negotiation ·
disputed complaint · anything outside order-taking · low confidence. Escalation is a
first-class structured outcome, not a failure.

---

## Reliability

`tests/test_guardrails.py` asserts the commercial invariants the model cannot break,
mapped to the `Pass_Criteria` column of the supplied `Call_Scenarios` sheet.

| | Invariant | Result |
|---|---|---|
| CS01 | Order captured accurately | PASS |
| CS03 | Out-of-stock SKU rejected, alternatives offered | PASS |
| CS04 | Quantity change → final order shows 15 | PASS |
| CS07 | Box vs piece clarified, never guessed | PASS |
| CS11 | Vague quantity never inferred | PASS |
| CS12 | Ambiguous SKU surfaces clarification options | PASS |
| CS13 | Order can never exceed available stock | PASS |
| CS14 | Cross-sell suppressed when distributor has no stock | PASS |
| CS16 | Do-not-call recorded | PASS |
| CS17 | Edit after read-back forces a fresh read-back | PASS |
| — | No confirmation without an explicit read-back | PASS |
| — | Confirmed order emits a complete OMS record | PASS |
| — | Pricing uses `Distributor_Billing_Price`, never MRP | PASS |
| — | DNC retailers never enter the call list | PASS |
| — | 10 litres → 10 × 1L packs, but 2 × 5L packs | PASS |

**15/15 passing**, with no API key required — these run in CI.

---

## Structured order record

Posted to the mock OMS at `out/orders/ORD-*.json`:

```json
{
  "order_id": "ORD-06B8D3656C",
  "channel": "AI_TELECALLING",
  "retailer_id": "R003",
  "distributor_id": "D001",
  "lines": [
    { "sku_id": "P002", "product": "Parachute Coconut Oil 200 ml",
      "quantity_units": 6, "selling_unit": "piece",
      "distributor_billing_price_inr": 84.0, "line_value_inr": 504.0 }
  ],
  "order_value_inr": 504.0,
  "confirmation_status": "CONFIRMED",
  "pricing_basis": "Distributor_Billing_Price_INR",
  "inventory_snapshot_date": "2026-11-20",
  "exceptions": { "complaints": [], "callbacks": [], "escalations": [],
                  "market_insights": [], "do_not_call_requested": false },
  "audit_trail": [ "...every state transition, timestamped..." ]
}
```

The `audit_trail` is deliberate: an autonomous agent placing commercial orders needs to
be answerable for every one of them.

---

## Unit economics

Full model and assumptions in `scripts/economics.py`.

| | INR / call |
|---|---|
| Claude Haiku 5.5 route (simple replenishment, ~70%) | 4.20 |
| Claude Sonnet 5.5 route (complex, ~30%) | 9.63 |
| **Blended** | **5.83** |
| Human telecaller (₹25k/mo, 55 calls/day) | 20.66 |

**72% lower cost per call.** At 5 lakh calls/day that is ₹87 crore/year against
₹273 crore/year for the ~9,100 telecallers it would otherwise take.

Prompt caching matters here: the system prompt and 16 tool schemas are byte-identical
on every turn of every call, so after the first request they are served at ~1/20th of
input price.

---

## Repository layout

```
src/marico_agent/
  config.py          assumptions, model, effort, language codes
  data_layer.py      workbook → queryable repository
  business_logic.py  prioritisation, recommendation, SKU + quantity resolvers
  order_state.py     order cart state machine
  tools.py           16 deterministic tools exposed to the model
  prompts.py         system prompt
  agent.py           provider-agnostic conversation loop
  llm.py             LLM boundary: Gemini + Claude providers, retry/failover
  oms.py             mock order management system sink
app/
  server.py          FastAPI + WebSocket
  static/index.html  call console
tests/
  test_guardrails.py 15 invariants, no API key
  run_scenarios.py   19 end-to-end scenarios
scripts/economics.py unit economics + capacity model
```

---

## Assumptions

- **`DATA_AS_OF = 2026-11-20`.** The inventory snapshot carries that date, so "today" is
  frozen to it to keep `Days_Since_Last_Order`, stock and calling windows internally
  consistent. Change one constant in `config.py` to re-base against a newer extract.
- **No case-pack conversion exists**, so box quantities are always clarified.
- **Pricing uses `Distributor_Billing_Price_INR`**; MRP is reference only.
- **Stock is a snapshot**, not a live feed. Production needs an ATP check at confirmation
  time with a soft reservation — see the roadmap slides.
- All contact identifiers are synthetic; no real outbound calling is performed.
