"""Claude tool-use conversation loop.

Licensed LLM platform: Anthropic Claude API.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable

from anthropic import Anthropic

from .config import EFFORT, MAX_TOKENS, MODEL
from .data_layer import Repo, load_repo
from .order_state import OrderState
from .prompts import build_system
from .tools import TOOLS, ToolBox


@dataclass
class Turn:
    role: str
    text: str
    tool_calls: list[dict] = field(default_factory=list)


class CallSession:
    """One telephone call with one retailer."""

    def __init__(self, retailer_id: str, repo: Repo | None = None,
                 client: Anthropic | None = None, model: str | None = None,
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
        self.model = model or MODEL
        self.client = client or Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
        self.system = build_system(r["Preferred_Language"], r["Retailer_Name"])
        self.messages: list[dict] = []
        self.transcript: list[Turn] = []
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
        self.messages.append({"role": "user", "content":
                              "[SYSTEM] The retailer has picked up the phone. Greet them."})
        return self._run(on_tool)

    def say(self, retailer_text: str, on_tool: Callable | None = None) -> str:
        """Feed one retailer utterance; return the agent's spoken reply."""
        if self.blocked:
            return self.block_reason
        self.messages.append({"role": "user", "content": retailer_text})
        return self._run(on_tool)

    # ------------------------------------------------------------------
    def _run(self, on_tool: Callable | None = None, max_iters: int = 12) -> str:
        spoken: list[str] = []
        for _ in range(max_iters):
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                # Cache the system prompt + tool schemas: they are byte-identical on
                # every turn of every call, so after the first request they are
                # served at ~1/20th of input price and shave latency off each turn.
                system=[{"type": "text", "text": self.system,
                         "cache_control": {"type": "ephemeral"}}],
                tools=TOOLS,
                # Voice calls are latency-critical - a retailer will not wait.
                output_config={"effort": EFFORT},
                messages=self.messages,
            )
            u = resp.usage
            self.usage["input"] += u.input_tokens
            self.usage["output"] += u.output_tokens
            self.usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
            self.usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
            self.usage["requests"] += 1
            assistant_content = []
            tool_uses = []
            for block in resp.content:
                if block.type == "text":
                    if block.text.strip():
                        spoken.append(block.text.strip())
                    assistant_content.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    assistant_content.append({
                        "type": "tool_use", "id": block.id,
                        "name": block.name, "input": block.input,
                    })
                    tool_uses.append(block)

            self.messages.append({"role": "assistant", "content": assistant_content})

            if not tool_uses:
                break

            results = []
            for tu in tool_uses:
                out = self.tools.dispatch(tu.name, dict(tu.input))
                if on_tool:
                    on_tool(tu.name, dict(tu.input), out)
                self.transcript.append(Turn("tool", tu.name,
                                            [{"input": dict(tu.input), "output": out}]))
                results.append({"type": "tool_result", "tool_use_id": tu.id,
                                "content": json.dumps(out, default=str)})
            self.messages.append({"role": "user", "content": results})

            if resp.stop_reason != "tool_use":
                break

        reply = " ".join(spoken).strip()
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
            "call_ended": self.tools.call_ended,
            "order_id": self.state.order_id,
            "usage": self.usage,
        }
