# Marico AI-Powered General Trade Telecalling Agent

An AI sales representative that phones a General Trade retailer, talks to them in their
own language, works out what they need to restock, recommends **only what the distributor
can actually ship**, takes the order, reads it back, and posts a structured record to the
order management system.

Built for the **Marico × IIT Madras AI Sales Transformation** build challenge by **Anurag Dhiman**.

---

## Start here — pick one

| | What you get | What it costs you |
|---|---|---|
| **1. Open the live demo** <br> <https://claude.ai/artifact/Q5xvHtNzqm74SxAhsdW1WL> | Press the mic and **talk to the agent** as a retailer. It replies in Hindi, out loud. Or click the six red buttons and try to break it. | Nothing. A browser. |
| **2. Prove it can't be broken** <br> `python3 tests/test_properties.py` | 50,000 hostile tool calls against the order engine, nine invariants checked after every one. | ~30 seconds. **No API key.** |
| **3. Run the real console** <br> see [Full install](#full-install) | The actual prototype: ranked call queue, live microphone, every tool call shown as it happens. | ~2 minutes + an API key. |

**If you only do one thing, do #1.** It runs the real decision engine in the page — the
refusals are genuinely computed against the supplied workbook, not mocked.

```bash
./demo.sh      # same demo, offline, straight from this repo — no Python, no key
```

---

## Contents

- [The one idea](#the-one-idea) — why this agent is different
- [What's in the submission](#whats-in-the-submission)
- [Full install](#full-install) and [all the commands](#every-command)
- [What the data actually says](#what-the-data-actually-says) — four traps in the workbook
- [Business logic](#business-logic) — who to call, what to pitch, how much, when to stop
- [Proving it cannot break](#proving-it-cannot-break) — the fuzzer, and the bugs it found
- [What the agent *says*](#what-the-agent-says-not-just-what-it-books) — speech grounding
- [Licensed LLM platform](#licensed-llm-platform) — three vendors, one seam
- [Demand the network cannot fill](#demand-the-network-cannot-fill) — the by-product
- [Unit economics](#unit-economics) · [Order record](#structured-order-record) · [Layout](#repository-layout) · [Assumptions](#assumptions)

---

## The one idea

> **The language model runs the conversation. It is never allowed to decide a commercial fact.**

Stock levels, pricing, pack-size resolution, unit conversion, quantity caps and order
state all live in deterministic Python. The model can only *propose*; the tool layer
*rules*.

A prompt-only agent will cheerfully sell out-of-stock Livon to a retailer whose
distributor has zero units of it — and it will do that live, in front of an evaluator.
**This one structurally cannot.** That single choice is what makes it survive the
surprise scenarios rather than merely demo well.

```
  Retailer voice
        │
   ┌────▼─────┐   browser Web Speech API today
   │ STT / TTS│   (pluggable → Sarvam / Deepgram / ElevenLabs in production)
   └────┬─────┘
        │ text
   ┌────▼──────────────────────────────┐
   │ Conversation layer (swappable)    │  language, empathy, negotiation, read-back
   │ Gemini · Groq · Claude            │  17 tools · retry + model failover
   └────┬──────────────────────────────┘
        │ tool calls only
   ┌────▼──────────────────────────────┐
   │ DETERMINISTIC TOOL LAYER          │  ← the authority boundary
   │ resolve_sku · resolve_quantity    │     nothing commercial crosses it unverified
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

## What's in the submission

| Deliverable | Where |
|---|---|
| **Solution presentation** — 5 slides: architecture, stack, integrations | [docs/01_Solution_Presentation_Anurag_Dhiman.pdf](docs/01_Solution_Presentation_Anurag_Dhiman.pdf) |
| **Scalability approach** — 3 slides: pilot → 5 lakh retailers | [docs/02_Scalability_Approach_Anurag_Dhiman.pdf](docs/02_Scalability_Approach_Anurag_Dhiman.pdf) |
| Combined deck · editable source | [.pdf](docs/Anurag_Dhiman_Marico_AI_Telecalling.pdf) · [.pptx](docs/Anurag_Dhiman_Marico_AI_Telecalling.pptx) |
| **Live demo**, hosted | <https://claude.ai/artifact/Q5xvHtNzqm74SxAhsdW1WL> |
| **Working prototype** | `app/` (voice console) + `src/marico_agent/` |
| Every required capability, traced to its code and its test | [docs/CAPABILITIES.md](docs/CAPABILITIES.md) |
| **What was verified, and what was not** | [docs/VALIDATION.md](docs/VALIDATION.md) |
| Runbook for the live demo | [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md) |

---

## Full install

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

cp .env.example .env          # add GEMINI_API_KEY (or GROQ_API_KEY / ANTHROPIC_API_KEY)
.venv/bin/uvicorn app.server:app --reload --port 8000
```

Then open <http://localhost:8000> in **Chrome or Edge** — the Web Speech API needs a
Chromium browser. Typing works in any browser.

Pick a retailer from the ranked queue and the agent places the call. Speak or type as the
retailer. The right-hand panel shows the order state and every deterministic tool call as
it happens, **including the ones that block the model**.

### Every command

These two need **no API key** and finish in under a minute:

```bash
.venv/bin/python tests/test_guardrails.py    # 23 commercial invariants
.venv/bin/python tests/test_properties.py    # 50,000 hostile tool calls
```

These need a key:

```bash
.venv/bin/python tests/run_scenarios.py                            # 19 end-to-end scenarios
MARICO_PROVIDER=groq      .venv/bin/python tests/run_scenarios.py  # same suite, other vendor
MARICO_PROVIDER=anthropic .venv/bin/python tests/run_scenarios.py
.venv/bin/python scripts/latency_bench.py                          # measure vendor latency
```

These are analysis, no key needed:

```bash
.venv/bin/python scripts/demand_report.py        # unmet demand, national
.venv/bin/python scripts/demand_report.py D005   # one distributor's reorder list
.venv/bin/python scripts/economics.py            # unit economics + 5-lakh capacity model
```

> **Free-tier warning.** A free Gemini key allows 20 requests per day **per model**, and
> one live call costs 10–20. Enable billing before any demo — this is the ~₹2,000
> subscription the brief reimburses.

---

## What the data actually says

Auditing the workbook before writing any code surfaced four traps that shaped the design.

**1. The case study's own demo script violates its own data.**
The illustrative "Sharma ji" call in the brief is unmistakably **R001 Sharma Traders**
(Jaipur, Hindi, Saffola Gold cross-sell). Two problems:

- `R001.Do_Not_Call_Flag = Yes` — that call should never have been placed.
- The script says *"aapne pichhli baar 500 ml ke 12 pieces liye the"*, but **P001
  (Parachute 500 ml) does not appear in R001's purchase history at all.**

So there is a **hard compliance gate before the model is ever invoked**. R001, R025 and
R082 appear in the console under "Blocked by compliance" and cannot be called. Try it.

**2. `Cross_Sell_Opportunity` is a trap, not an instruction.**
For **R042, R046** (Saffola Gold → D005 holds 0 of both P006 and P007) and **R056**
(Parachute 500 ml → D006 holds 0), the recommended product is unsupplyable; 14 more are
stock-constrained. Every cross-sell is filtered through live distributor stock before it
is spoken.

**3. Stated preference ≠ revealed preference.**
For **32 of 100 retailers**, a brand in `Preferred_Brands` never appears in their purchase
history (R001 "prefers" Nihar but has never bought it). Recommendations are driven by
purchase history; the preference column is a weak prior only.

**4. "10 boxes" is deliberately unanswerable.**
No case-pack conversion exists anywhere in `Product_Master` — `MOQ_Units` is 1 for all 20
SKUs and `Selling_Unit` is piece / 1-litre pack / 5-litre pack / sachet. **The agent asks.**
It never invents a 12-per-case factor.

---

## Business logic

**When to call.** A hard do-not-call gate, then a priority score:

```
score = 0.5 × min(days_since_last_order / purchase_frequency_days, 3)
      + 0.3 × min(typical_order_value / 10000, 1)
      + 0.2 × serviceable_fill_rate
```

The third term is the one most solutions miss: there is no point calling a retailer whose
distributor cannot currently fill their basket. **18 of 100 retailers are overdue** against
their own reorder cycle.

**What and how much to recommend.** Replenishment basket ranked by
`days_since_last_order / purchase_frequency_days`, quantity scaled by how far through the
cycle the retailer is:

```
suggested = max(last_order_qty, avg_monthly_qty) × clamp(days/freq, 0.75, 1.5)
```

capped at 50% of distributor stock, so one outlet cannot strip a distributor bare.

**When to cross-sell.** At most **one** per call, after replenishment is settled, only if
the distributor has stock, preferring a SKU the outlet has bought before. A refusal is
accepted immediately and never re-pitched.

**When to escalate.** Explicit request for a human · discount, credit or commercial-terms
negotiation · disputed complaint · anything outside order-taking · low confidence.
Escalation is a first-class structured outcome, not a failure.

---

## Proving it cannot break

The final evaluation runs **unseen** scenarios. Nineteen passing examples say nothing
about the twentieth, so the stronger claim is a property, not a demo.

A language model can emit any tool call, in any order, with any arguments — a jailbreak, a
hallucination, a mangled transcription and a genuinely novel retailer all reduce to the
same thing. So [tests/test_properties.py](tests/test_properties.py) generates random
hostile tool-call sequences directly against `ToolBox.dispatch` — the exact surface the
model touches — and asserts nine invariants after **every single call**.

```bash
.venv/bin/python tests/test_properties.py                      # 50,000 calls, ~30s
.venv/bin/python tests/test_properties.py --n 40000 --len 40   # 1.6M call soak (passes)
.venv/bin/python tests/test_properties.py --seed 12345         # reproduce a failure
```

| | Invariant |
|---|---|
| I1 | Every order line references a real SKU |
| I2 | Quantities are always positive integers |
| I3 | An order can **never** exceed distributor stock |
| I4 | An out-of-stock SKU can **never** enter an order |
| I5 | Pricing is always `Distributor_Billing_Price`, never MRP |
| I6 | Order status is always a legal state |
| I7 | Order value always equals the sum of its lines |
| I8 | A confirmed order is complete **and** was read back since its last edit |
| I9 | Do-not-call retailers never enter the call list |

**It found two real bugs the example tests missed**, both of which would have surfaced live:

1. **A tool crashed instead of refusing.** `set_order_line` with `units=inf` raised
   `OverflowError` on the fuzzer's *first* generated sequence. An exception mid-call drops
   a live retailer. Tool arguments are now treated as untrusted input, and `dispatch`
   degrades any tool fault into a refusal the agent can talk about.
2. **A confirmed order was still mutable.** `_touch()` only downgraded
   `awaiting_confirmation → draft`, so a `set_order_line` *after* confirmation edited a
   submitted order while the status still read `confirmed` — the distributor ships one
   thing, the retailer agreed to another. A confirmed order is now immutable; an amendment
   is a new order. This is precisely the *"actually, add one more thing"* surprise scenario.

A third bug fell out of the demand work: `sanity_check_quantity` waved through **any**
quantity for a SKU the retailer had never bought, because it had no personal average to
compare against. It now falls back to the catalogue-wide 99th percentile (34 units —
nothing in the book exceeds 45), so a mis-heard "fifty" for "fifteen" is caught on first
orders too.

### The guardrail suite

`tests/test_guardrails.py` asserts the commercial invariants the model cannot break,
mapped to the `Pass_Criteria` column of the supplied `Call_Scenarios` sheet. **23/23 pass,
with no API key** — the guarantees live in the tool layer, not in prompt obedience.

| From the workbook's own scenarios | Beyond the workbook |
|---|---|
| CS01 Order captured accurately | No confirmation without a read-back |
| CS03 Out-of-stock SKU rejected, alternatives offered | Confirmed order emits a complete OMS record |
| CS04 Quantity change → final order shows 15 | Pricing uses billing price, never MRP |
| CS07 Box vs piece clarified, never guessed | DNC retailers never enter the call list |
| CS11 Vague quantity never inferred | 10 litres → 10 × 1L packs, but 2 × 5L packs |
| CS12 Ambiguous SKU surfaces clarification options | OMS outage queues the order instead of losing it |
| CS13 Order can never exceed available stock | Queued orders deliver when the OMS recovers |
| CS14 Cross-sell suppressed when stock is zero | Re-posting an order is idempotent |
| CS16 Do-not-call recorded | Product info quotes rate and margin, never MRP as cost |
| CS17 Edit after read-back forces a fresh read-back | Invented numbers are flagged; markup never reaches TTS |
| | SKU resolver: specific resolves, vague asks, never guesses (9/9) |

---

## What the agent *says*, not just what it books

Conversation quality is 20% of the rubric and is normally argued rather than measured. The
tool layer keeps the *order* correct — it does not stop the model from speaking an invented
price while the order record stays perfect, and **a retailer acts on what they hear**.

So [speech_audit.py](src/marico_agent/speech_audit.py) checks every agent turn against the
tool results that existed when it was spoken, and flags any commercially significant number
that appears in none of them. Plus markup (a TTS engine reads asterisks aloud) and
over-long turns.

Live, on an unscripted pricing question the scenario scripts don't cover:

> **Retailer:** Saffola Gold 5 litre ka rate kya hai? Aur usme mujhe kitna bachta hai?
> **Priya:** Saffola Gold 5 litre aapko **820 rupees** ka padega, aur ismein aapko
> **205 rupees per pack ka margin** milta hai, MRP **1025 rupees** hai.

`get_retailer_context` → `resolve_product` → `get_product_info`.
**4 turns audited, 0 findings.** Every figure correct against the workbook, and every one
from a tool rather than from the model. Full transcript in [docs/VALIDATION.md](docs/VALIDATION.md).

---

## Licensed LLM platform

Three are wired up behind one interface (`src/marico_agent/llm.py`):

| | Platform | Default model | Role |
|---|---|---|---|
| Primary | **Google Gemini API** | `gemini-3.5-flash` | Conversation, tool calling |
| Failover | **Groq** | `openai/gpt-oss-20b` | Separate quota; also serves `whisper-large-v3` for production STT |
| Failover | **Anthropic Claude API** | `claude-sonnet-5-5` | Same suite, different vendor |

Switching vendors changes no business logic, because there is none in the model. That is
the clearest proof the authority boundary is real: if the guardrails held only because one
vendor follows instructions well, swapping vendors would break them.

### A benchmark that measured the wrong thing

Groq was added expecting a large latency win — on a phone call, latency *is* the product.
On a 2-tool toy prompt it delivered exactly what Groq is known for: **0.20 s** per turn.
Against the real payload — 17 tool schemas plus the full system prompt — the result inverted:

| Model | Opening turn | Order turn (3 model calls) |
|---|---|---|
| `qwen/qwen3.8-27b` | 40.1 s | 63.1 s |
| `openai/gpt-oss-20b` | 1.15 s | 19.0 s |
| `openai/gpt-oss-120b` | 1.19 s | 19.2 s |
| **`gemini-3.5-flash`** | **3.0 s** | **1.5–4.4 s** |

Groq reaches first token faster and is far slower once a turn needs several tool
round-trips — which is most real turns. So Gemini stayed primary and **the 0.20 s figure
was deleted rather than quoted**. The lesson is about benchmarking, not about Groq: a toy
prompt was wrong by two orders of magnitude, and wrong in the flattering direction.

### Model capacity is treated as a routable resource

Hosted model tiers ration and brown out. Measured on this project's quota on 2026-11-28:

| Model | Availability | Latency |
|---|---|---|
| `gemini-3.5-flash` | 6/6 | p50 **2.73 s**, max 3.92 s |
| `gemini-3.8-flash` | 2/6 | p50 **125 s** (HTTP 503) |
| `gemini-4-*` | 0/6 | HTTP 429 (quota) |

So the primary model is the **measured** one, not the newest one, and vendor errors are
classified rather than blanket-retried:

- **429 / 404** → this model is unusable; move to the next **immediately**. Gemini meters
  per day *per model*, and the observed 429 carried `retryDelay=2001s` — waiting would
  strand a live call. A pool of eight models is eight quota buckets.
- **500 / 502 / 503 / 504** → transient load shedding; short jittered backoff, then fail over.
- **400 / 401 / 403** → our bug or a bad credential. Raised, never masked.
- **Timeout (20 s default)** → a slow vendor is operationally identical to a down one, so
  the request is abandoned and failed over. A live retailer will not hold the line.
  `MARICO_LLM_TIMEOUT_S` raises it for batch runs.

During the live scenario run this layer absorbed **36 vendor incidents** — including two
model-to-model failovers mid-call — and every scenario still passed. Incidents are printed
after each run and shown on the operator console, because an operations team needs to see
degradation it is living through. Full record: [docs/VALIDATION.md](docs/VALIDATION.md).

---

## Demand the network cannot fill

Capturing orders is the visible job. The by-product is that **every refusal is measured**.
When a human telecaller hits a stock-out they say "sorry, not available" and the
information dies on the call. This agent refuses in a structured way, every time — which
makes the stock-out itself a demand signal.

```bash
.venv/bin/python scripts/demand_report.py        # national picture
.venv/bin/python scripts/demand_report.py D005   # one distributor's reorder list
```

Computed from the supplied workbook, pricing demand at the price Marico actually realises:

| | |
|---|---|
| Distributor-SKU lines below one month of cover | **125** |
| Hard stock-outs (zero units) | 16 |
| Retailer-SKU relationships affected | 651 |
| **Revenue at risk, per month** | **₹7,68,912** |
| of which hard stock-outs | ₹2,01,136 |

D005 alone cannot supply ₹76,260/month of Saffola Gold 5 L. It also holds zero P006 and
P007 — the exact SKUs the workbook's own `Cross_Sell_Opportunity` column tells the agent
to pitch at R042 and R046.

Two deliberate pieces of discipline:

- **Implausible quantities are quarantined** before they reach the forecast. One mis-heard
  "fifty" must never move a supply plan, so the ledger counts only quantities that pass the
  sanity check and caps the rest at the retailer's own credible ceiling.
- **This is a 100-retailer sample and is not multiplied up to 5 lakh.** Stock-outs are
  specific to a distributor's replenishment cycle and this book is a snapshot. The
  defensible claim is the mechanism: at 5 lakh retailers the same agent measures the real
  number continuously, per distributor, per SKU, per day — which no human telecalling floor
  can produce.

---

## Unit economics

Full model and assumptions in `scripts/economics.py` — every input is editable.

| Route | INR / call |
|---|---|
| `gemini-3.5-flash-lite` — simple replenishment, ~70% | 4.96 |
| `gemini-3.8-flash` — complex negotiation, ~30% | 6.15 |
| **Blended (Gemini primary)** | **5.32** |
| Blended (Claude failover route) | 5.83 |
| Human telecaller (₹25k/mo, 55 calls/day) | 20.66 |

**74% lower cost per call.** At 5 lakh calls/day that is **₹80 crore/year** against
₹273 crore/year for the ~9,100 telecallers it would otherwise take.

Prompt caching matters here: the system prompt and 17 tool schemas are byte-identical on
every turn of every call, so after the first request they are served at ~1/20th of input
price.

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

Delivery is **idempotent, retried, and queued to an outbox on failure**. Losing a confirmed
order is worse than refusing one, because nobody finds out until the retailer complains.

The `audit_trail` is deliberate: an autonomous agent placing commercial orders needs to be
answerable for every one of them.

---

## Repository layout

```
src/marico_agent/
  config.py          assumptions, model, effort, language codes
  data_layer.py      workbook → queryable repository
  business_logic.py  prioritisation, recommendation, SKU + quantity resolvers
  order_state.py     order cart state machine
  tools.py           17 deterministic tools exposed to the model
  speech_audit.py    every spoken number traced to a tool result
  demand_signal.py   lost-demand ledger and replenishment report
  prompts.py         system prompt
  agent.py           provider-agnostic conversation loop
  llm.py             LLM boundary: Gemini + Groq + Claude, retry/failover
  oms.py             mock OMS sink: idempotent, retried, outbox
app/
  server.py          FastAPI + WebSocket
  static/index.html  call console
demo/index.html      standalone click-through demo, no build step
tests/
  test_guardrails.py 23 invariants, no API key
  test_properties.py 50,000-call fuzzer, no API key
  run_scenarios.py   19 end-to-end scenarios
scripts/             economics · demand report · latency bench · deck build
```

---

## Assumptions

- **`DATA_AS_OF = 2026-11-20`.** The inventory snapshot carries that date, so "today" is
  frozen to it to keep `Days_Since_Last_Order`, stock and calling windows internally
  consistent. Change one constant in `config.py` to re-base against a newer extract.
- **No case-pack conversion exists**, so box quantities are always clarified.
- **Pricing uses `Distributor_Billing_Price_INR`**; MRP is reference only.
- **Stock is a snapshot**, not a live feed. Production needs an ATP check at confirmation
  time with a soft reservation — see the scalability slides.
- All contact identifiers are synthetic; **no real outbound calling is performed**.
