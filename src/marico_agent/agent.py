"""The conversation loop.

Provider-agnostic by design: the loop below contains no vendor API call. It
asks a `Provider` (llm.py) for one step, dispatches whatever tool calls came
back through the authority layer (tools.py), and feeds the results back.

Read this loop closely and note what is NOT in it: no price, no stock figure,
no SKU, no unit conversion. The model proposes; `ToolBox.dispatch` rules.
Licensed LLM platforms: Google Gemini API and Anthropic Claude API.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable

from .config import resolve_model, resolve_provider
from .data_layer import Repo, load_repo
from .llm import Provider, ToolCall, make_provider
from .order_state import OrderState
from .prompts import build_system
from .speech_audit import SpeechAudit
from .tools import TOOLS, ToolBox


@dataclass
class Turn:
    role: str
    text: str
    tool_calls: list[dict] = field(default_factory=list)


class CallSession:
    """One telephone call with one retailer."""

    def __init__(self, retailer_id: str, repo: Repo | None = None,
                 llm: Provider | None = None, model: str | None = None,
                 provider: str | None = None,
                 allow_dnc_override: bool = False):
        self.repo = repo or load_repo()
        r = self.repo.retailer(retailer_id)
        if r is None:
            raise ValueError(f"Unknown retailer {retailer_id}")
        self.retailer = r

        # Compliance gate: enforced OUTSIDE the model so it cannot be talked around.
        self.blocked = (
            str(r.get("Do_Not_Call_Flag", "No")).strip().lower() == "yes"
            and not allow_dnc_override
        )
        self.block_reason = (
            f"{r['Retailer_Name']} ({retailer_id}) is flagged Do-Not-Call. "
            f"No outbound call may be placed."
        ) if self.blocked else None

        self.state = OrderState(repo=self.repo, retailer_id=retailer_id)
        self.tools = ToolBox(self.repo, self.state)
        self.provider_name = provider or resolve_provider()
        self.model = model or resolve_model(self.provider_name)
        self.llm = llm or make_provider(self.provider_name, self.model)
        self.system = build_system(r["Preferred_Language"], r["Retailer_Name"])
        self.llm.begin(self.system, TOOLS)
        self.transcript: list[Turn] = []
        # Audits what the agent SAYS against what it was told. The tool layer
        # keeps the order correct; this keeps the speech honest.
        self.speech = SpeechAudit()
        self.usage = {"input": 0, "output": 0, "cache_read": 0,
                      "cache_write": 0, "requests": 0}

    # ------------------------------------------------------------------
    @property
    def ended(self) -> bool:
        return self.tools.call_ended is not None

    def open_call(self, on_tool: Callable | None = None) -> str:
        """Agent speaks first (outbound call)."""
        if self.blocked:
            return self.block_reason
        self.llm.user("[SYSTEM] The retailer has picked up the phone. Greet them.")
        return self._run(on_tool)

    def say(self, retailer_text: str, on_tool: Callable | None = None) -> str:
        """Feed one retailer utterance; return the agent's spoken reply."""
        if self.blocked:
            return self.block_reason
        self.speech.observe_retailer(retailer_text)
        self.llm.user(retailer_text)
        return self._run(on_tool)

    # ------------------------------------------------------------------
    def _run(self, on_tool: Callable | None = None, max_iters: int = 12) -> str:
        spoken: list[str] = []
        for _ in range(max_iters):
            step = self.llm.step()
            for k, v in step.usage.items():
                self.usage[k] = self.usage.get(k, 0) + v
            spoken.extend(step.text)

            if not step.tool_calls:
                break

            # The model has PROPOSED these calls. The tool layer decides.
            pairs: list[tuple[ToolCall, dict]] = []
            for call in step.tool_calls:
                out = self.tools.dispatch(call.name, dict(call.args))
                self.speech.observe_tool_result(out)
                if on_tool:
                    on_tool(call.name, dict(call.args), out)
                self.transcript.append(
                    Turn("tool", call.name,
                         [{"input": dict(call.args), "output": out}]))
                pairs.append((call, out))
            self.llm.tool_results(pairs)

        reply = " ".join(spoken).strip()
        self.speech.audit_agent_turn(reply)
        self.transcript.append(Turn("agent", reply))
        return reply

    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        return {
            "retailer": {
                "id": self.retailer["Retailer_ID"], "name": self.retailer["Retailer_Name"],
                "city": self.retailer["City"], "language": self.retailer["Preferred_Language"],
                "distributor_id": self.retailer["Distributor_ID"],
                "segment": self.retailer["Retailer_Segment"],
            },
            "order": self.state.summary(),
            "exceptions": {
                "complaints": self.state.complaints, "callbacks": self.state.callbacks,
                "escalations": self.state.escalations, "insights": self.state.insights,
                "dnc_requested": self.state.dnc_requested,
            },
            # Every refusal is a measurement, not just a dead end.
            "unmet_demand": self.state.lost_demand.summary(),
            "speech_audit": self.speech.summary(),
            "call_ended": self.tools.call_ended,
            "order_id": self.state.order_id,
            "usage": self.usage,
            "llm": {
                "provider": self.provider_name,
                "model": self.model,
                # The model actually serving right now - may differ from the
                # configured one after a failover.
                "active_model": getattr(self.llm, "active_model", self.model),
                "incidents": list(getattr(self.llm, "incidents", [])),
            },
        }
