# Required capability traceability

The brief lists twelve things the agent must do. Each row names the code that
implements it and the test that proves it, so completeness can be checked
rather than taken on trust.

| # | Required capability | Implemented in | Proven by |
|---|---|---|---|
| 1 | Initiate an outbound conversation | `agent.CallSession.open_call()`; compliance gate evaluated in `__init__` **before** any model call | `GUARD` DNC never in call list; `demo_cli.py R001` blocks |
| 2 | Identify the retailer | `tools.get_retailer_context`; absolute rule 8 forbids disclosure to anyone else | `CS15` wrong person — no data disclosure |
| 3 | Speak the retailer's preferred language | `prompts.build_system(language)`; `config.LANG_CODES` covers all 10 languages in the data | `CS05` language switch; live Hindi call |
| 4 | Understand stock / replenishment needs | `business_logic.call_priority` (overdue vs each retailer's own `Purchase_Frequency_Days`), `suggest_quantity` | `CS01`; 18 of 100 retailers flagged overdue |
| 5 | Recommend from purchase history | `business_logic.recommend_basket` → `due_basket` | `CS01`; `scripts/demo_cli.py --list` |
| 6 | Answer product / pricing / pack-size questions | `tools.get_product_info` — pack size, selling unit, MOQ, retailer rate, MRP, margin, availability | `GUARD` quotes billing rate and margin, never MRP as cost |
| 7 | Understand colloquial quantities | `business_logic.resolve_quantity`; case-word detection, litre→pack conversion | `CS07`, `CS11`, `SP1`; `GUARD` litre conversion |
| 8 | Cross-sell / upsell | `tools.get_cross_sell_suggestion`, stock-gated, one per call | `CS14` suppressed when stock is zero |
| 9 | Capture and summarise the order | `order_state.set_line` (replace semantics), `summarise_order_for_readback` | `CS04`, `CS17`; property `I7` |
| 10 | Seek explicit confirmation | `order_state.confirm()` refuses unless status is `awaiting_confirmation` | `GUARD` no confirmation without read-back; property `I8` |
| 11 | Generate a structured OMS order record | `order_state.to_order_record()`; `oms.post_order` — idempotent, retried, outbox on failure | `GUARD` complete OMS record, outage queues, idempotent repost |
| 12 | Recognise and escalate what it cannot handle | `request_human_escalation`, `log_complaint`, `schedule_callback`, `record_do_not_call`; `dispatch` turns any tool fault into a refusal | `CS02`, `CS06`, `CS08`, `CS10`, `CS16`, `SP2` |

## Gaps found by doing this audit

Writing the matrix is what surfaced these; neither was visible from the
example tests.

- **Capability 6 had no implementation.** There was no tool exposing price,
  pack size, MOQ or margin. Because absolute rule 1 forbids stating a
  commercial fact from memory, a retailer asking *"rate kya hai?"* would have
  been met with a refusal, or an invented number. `get_product_info` closes it.
- **Capability 11 could silently lose a confirmed order.** `post_order` was a
  single unguarded file write. If it failed, the retailer had already been told
  the order was placed and the record simply vanished. Delivery is now
  idempotent, retried, and queued to an outbox that `drain_outbox()` replays —
  the agent is told the truth and tells the retailer something true.

## A note on margin

Every SKU in the catalogue carries exactly 20% margin — billing price is
precisely 0.8 × MRP on all twenty. So any "recommend the higher-margin
product" logic would be meaningless on this data. What does differ is the
absolute rupee margin per unit, from ₹4 on a Masala Oats sachet to ₹205 on
Saffola Gold 5 litre, and that is the lever a real telecaller actually uses.
