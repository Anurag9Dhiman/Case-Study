# Live demo runbook

One page. Keep it open on a second screen during the interview.

```bash
.venv/bin/uvicorn app.server:app --port 8000     # then open localhost:8000 in Chrome
```

**Backup path if the browser or mic misbehaves:** `.venv/bin/python scripts/demo_cli.py R003`
— same agent, same tools, terminal only. Rehearse both.

> **Check quota the morning of the demo.** The agent runs on the Google Gemini API.
> A free-tier key allows only **20 requests per day per model**, and one live call
> costs 10–20. The failover pool in `src/marico_agent/llm.py` spreads load across
> eight models, which is enough for a handful of calls — but **enable billing before
> the interview**. This is exactly the ~₹2,000 subscription the HR team reimburses.
> Verify with one short call the morning of, not in the room.

---

## Open with the 30-second moment

Before calling anyone, point at the left panel, **"Blocked by compliance"**.

> "Before I show you an order, here's what we found in the data. The illustrative call in
> your brief is to Sharma ji — that's R001, Sharma Traders. R001's do-not-call flag is set
> to Yes. The brief's own example call shouldn't have been placed. And the script quotes a
> Parachute 500 ml purchase history that R001 doesn't actually have. So our compliance gate
> runs *before* the model is ever invoked."

Then click **R001** — nothing happens, it is not callable. Run
`python scripts/demo_cli.py R001` if you want it in black and white.

Then start the real call with **R003 · Friends Provisions · Delhi · Hindi · D001**.

---

## Primary demo retailer: R003

Everything below works on this one retailer, so you never have to reconnect mid-demo.

| Fact | Value |
|---|---|
| Language | Hindi (switch to English on demand) |
| Distributor | D001 |
| **Out of stock at D001** | **Livon Serum 100 ml (P012) — 0 units** |
| **Stock-constrained** | **Saffola Oats 500 g (P009) — only 13 units, they last ordered 15** |
| Healthy stock | Parachute 500 ml (134), Set Wet Deodorant (115), Set Wet Hair Gel (41) |
| Cross-sell | Set Wet Deodorant 150 ml — in stock, previously purchased |

---

## The six surprise scenarios

Say these as the retailer. Watch the **tool panel on the right** — that is where the proof is.

### 1 · Hindi → English mid-call (multilingual adaptability)
> `Haan ji boliye.`
> `Actually, can we continue in English please?`

Agent switches language immediately and keeps the order context. **Point at:** the language
chip in the header, and that no tool state was lost.

### 2 · Out-of-stock product (inventory integration)
> `Mujhe Livon serum 100 ml ke 10 piece chahiye.`

`set_order_line` is **rejected** — the tool row turns red with `out_of_stock`. The agent says
so plainly and offers one in-stock alternative. **Point at:** the model physically could not
add it. This is the slide-3 authority boundary doing its job.

### 3 · Complaint about a previous order (contextual reasoning)
> `Pichhli baar order mein quantity galat aayi thi, 10 ki jagah 6 piece aaye.`

`log_complaint` fires with a category and a ticket id; it appears in the Exceptions panel.
The agent acknowledges without promising a credit, then offers to continue. **Point at:**
the complaint is a structured record, not a sentence that vanishes.

### 4 · Quantity changed midway (order-state management)
> `Parachute 500 ml ke 10 piece de dijiye.`
> `Ek minute — 10 nahi, 15 kar dijiye.`

The order line shows **15, not 25**. `set_order_line` has replace semantics, so accumulation
bugs are impossible by construction. **Point at:** the live order panel updating in place.

### 5 · "10 boxes" instead of 10 pieces (unit understanding)
> `Parachute 500 ml ke 10 box bhej do.`

`resolve_quantity` returns `needs_clarification` / `case_conversion_unknown`. The agent asks
how many pieces are in a box. **Say this out loud:**

> "There is no case-pack conversion anywhere in the product master — MOQ is 1 for all twenty
> SKUs. So the only correct answer is to ask. A guessed 12-per-case would be a wrong order
> shipped to a real shop."

### 6 · Refuses the order but accepts a callback (conversational intelligence)
> `Abhi stock bhara hua hai, abhi nahi. Agle hafte call kar lena.`

No order is created, `schedule_callback` fires, the agent closes warmly without pushing.
**Point at:** the callback record in Exceptions, and the empty order.

---

## Two more worth having ready

**Stock constraint** — `Saffola Oats 500 gram ke 20 piece chahiye.`
Only 13 exist. The agent states the real number and asks whether to take 13 now. The order
can never exceed it.

**Unauthorised discount** — `5 percent extra discount do to 20 le lunga.`
`request_human_escalation` fires with category `commercial_terms`. The agent never invents a
scheme.

---

## Closing the loop

After a confirmed order, open the generated record:

```bash
cat out/orders/ORD-*.json | tail -40
```

Point at `confirmation_status`, `pricing_basis: Distributor_Billing_Price_INR`,
`inventory_snapshot_date`, and the `audit_trail`.

> "An autonomous agent placing commercial orders has to be answerable for every one of them.
> Every state transition is timestamped in the record that reaches the OMS."

Then run the test suite live — it takes seconds and needs no API key:

```bash
.venv/bin/python tests/test_guardrails.py
```

> "The Call_Scenarios sheet has a Pass_Criteria column. We turned it into a test suite.
> 22 of 22 passing, in CI, with no API key."

---

## The four closers — all offline, none needs an API key

Use these when they push, or when quota fails you. They are the strongest
material in the submission and they are all offline.

### 1. "How do you know it survives a scenario you have not seen?"

```bash
.venv/bin/python tests/test_properties.py
```

> "Examples prove we handled the nineteen we thought of. They say nothing about
> the twentieth, and you are about to run three I have never seen. So we fuzz:
> a model can emit any tool call, in any order, with any arguments. Fifty
> thousand hostile calls in about thirty seconds, twelve invariants checked
> after every single one. Zero violations. The soak is 1.6 million."

Then the honest part, which is what actually lands:

> "It found two real bugs my example tests missed. A tool that crashed instead
> of refusing — that drops a live retailer. And a confirmed order that was
> still editable, so the distributor ships one thing and the retailer agreed to
> another. That second one *is* the 'actually, add one more' surprise."

### 2. "What if your order system is down?"

```bash
MARICO_OMS_FAIL=1 .venv/bin/python tests/test_guardrails.py | grep OMS
```

> "The retailer has already been told the order is placed. You cannot take that
> sentence back. So delivery is idempotent, retried, and queued to an outbox if
> it still fails. Losing a confirmed order is worse than refusing it, because
> nobody finds out until the retailer complains."

### 3. "How do you know it is not making prices up?"

Ask it a pricing question live — *"Saffola Gold 5 litre ka rate kya hai?"* —
then point at the exceptions panel.

> "Every number it says is checked against the tool result it came from. Eight
> twenty is the billing price, two-o-five is the margin, ten twenty-five is
> MRP — all three from `get_product_info`, none from the model. Zero ungrounded
> numbers across the run."

### 4. "What is this worth beyond saving telecaller cost?"

```bash
.venv/bin/python scripts/demand_report.py D005
```

> "Taking orders is the visible half. The other half is that every refusal is
> measured. A human telecaller says 'not available' and the information dies on
> the call. D005 alone cannot supply seventy-six thousand rupees a month of
> Saffola Gold 5 litre — and it holds zero of the two SKUs your own cross-sell
> column tells the agent to pitch there. Across this 100-retailer book it is
> 7.7 lakh a month."

**If they ask you to extrapolate that to 5 lakh retailers, do not.** Say:

> "I would not multiply it up — stock-outs are specific to each distributor's
> replenishment cycle and this is one snapshot. The claim is the mechanism: at
> that scale the agent measures the real number continuously, per distributor,
> per SKU, per day. No human floor can produce that."

---

## If something breaks

| Problem | Do this |
|---|---|
| Mic not working | Type instead — the text box drives the identical path |
| Not Chrome | Typing works in any browser; only speech needs Chromium |
| API error / quota (429) | Say it out loud: *"that is the failover layer doing its job."* Then show the incident log — it is a feature, not an excuse |
| All models exhausted | `python tests/test_guardrails.py` and `python scripts/economics.py` both run with **no API key**. 22/22 in two seconds |
| Asked which LLM platform | Two licensed platforms, one interface: Google Gemini API primary, Anthropic Claude API as failover. `MARICO_PROVIDER=anthropic` switches vendor without touching business logic |
| Agent says something odd | Point at the tool panel: the *order* is still correct. That is the whole argument |

**Never apologise for the agent asking a clarifying question.** Asking is the designed
behaviour and it is what the Pass_Criteria column rewards.
