"""Provider-agnostic LLM boundary.

Why this file exists
--------------------
Every commercial fact in this system - price, stock, SKU identity, unit
conversion, quantity caps, order state - is decided in `business_logic.py` and
`tools.py`, never by the language model. The model's only job is to hold a
natural conversation and call tools.

That design has a testable consequence: the model is a replaceable part. This
module is the seam. A provider must be able to (a) take a system prompt,
(b) hold a multi-turn conversation, (c) emit tool calls and accept tool
results. It is told nothing about Marico.

Licensed LLM platforms wired up: Google Gemini API and Anthropic Claude API.
Both are exercised by the same test suite, which is how we know the guardrails
live in the tool layer and not in one vendor's prompt-following behaviour.
"""
from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from .config import MAX_TOKENS

# A hosted model tier is a dependency that browns out. Measured against the
# Gemini API during this build: gemini-3.8-flash returned 503 "model is
# currently experiencing high traffic" and gemini-4-* returned 429 on the
# project quota. A telecalling agent cannot drop a live retailer call because
# a vendor shed load, so every request is retried with jittered backoff and
# then failed over down a chain of models. Each failover is recorded and
# surfaced on the operator console rather than hidden.
# Transient: the service is shedding load, so the SAME model will probably
# work in a moment. Worth a short backoff.
RETRYABLE_STATUS = {500, 502, 503, 504}
# Per-model exhaustion. Retrying the same model is pointless - the Gemini free
# tier meters 20 generate_content requests per DAY per MODEL, and the 429 we
# measured carried retryDelay=2001s. So quota errors move straight to a
# different model, which is a different quota bucket.
FAILOVER_STATUS = {404, 429}
# Anything else (400 malformed request, 401/403 bad key) is OUR bug or a
# credential problem. Failing over would only hide it, so it is raised.
MAX_ATTEMPTS_PER_MODEL = 3
BACKOFF_BASE_S = 0.8


# ---------------------------------------------------------------------------
# Neutral wire types
# ---------------------------------------------------------------------------
@dataclass
class ToolCall:
    """A tool invocation proposed by the model. It is only ever a proposal."""
    id: str
    name: str
    args: dict


@dataclass
class Step:
    """The result of exactly one model request."""
    text: list[str] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    thought: str = ""
    # Populated when a vendor error forced a retry or a model failover.
    incidents: list[str] = field(default_factory=list)


class Provider(Protocol):
    """What the agent loop needs from a model vendor, and nothing more."""
    name: str
    model: str

    def begin(self, system: str, tools: list[dict]) -> None: ...
    def user(self, text: str) -> None: ...
    def step(self) -> Step: ...
    def tool_results(self, pairs: list[tuple[ToolCall, dict]]) -> None: ...


def _jsonable(obj: Any) -> Any:
    """Tool outputs carry pandas/numpy scalars; make them wire-safe."""
    return json.loads(json.dumps(obj, default=str))


# ---------------------------------------------------------------------------
# Google Gemini
# ---------------------------------------------------------------------------
_JSON_TO_GEMINI = {
    "object": "OBJECT", "string": "STRING", "integer": "INTEGER",
    "number": "NUMBER", "boolean": "BOOLEAN", "array": "ARRAY",
}


def _to_gemini_schema(node: dict) -> dict:
    """Translate the JSON-Schema subset we use into Gemini's OpenAPI subset.

    Our tool schemas deliberately stay inside the intersection of both
    vendors' supported features (type/description/properties/required/enum),
    so this is a type-name uppercasing pass and not a rewrite.
    """
    out: dict = {}
    for k, v in node.items():
        if k == "type":
            out["type"] = _JSON_TO_GEMINI.get(v, str(v).upper())
        elif k == "properties":
            out["properties"] = {pk: _to_gemini_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out["items"] = _to_gemini_schema(v)
        elif k in ("description", "required", "enum"):
            out[k] = v
    return out


class GeminiProvider:
    """Google Gemini API, via the official `google-genai` SDK.

    Two Gemini-specific details that matter for a tool-using agent:

    1. `thought_signature` - Gemini 3.x returns an opaque signature alongside
       its function calls. It MUST be echoed back on the next request or the
       model loses its own reasoning across a multi-step tool chain. We get
       this for free by appending the returned `Content` object verbatim
       rather than reconstructing it from parts.
    2. Implicit context caching - Gemini 3.x caches a repeated prompt prefix
       automatically. Our system prompt and 16 tool schemas are byte-identical
       on every turn of every call, so they sit in that prefix by construction
       and are billed at the cached rate from the second turn onward.
    """

    name = "gemini"

    # Ordered failover chain. The primary is chosen for measured reliability
    # and sub-2s turn latency, not for peak benchmark scores: on a phone call
    # a fast correct answer beats a slow brilliant one.
    #
    # The pool is deliberately wide because quota is metered per model. On the
    # free tier that turns N models into N x 20 requests/day; on a paid tier
    # the same mechanism absorbs a single model's brownout. Either way, model
    # capacity is a routable resource rather than a constant - the same
    # assumption the 5-lakh capacity model in scripts/economics.py makes.
    FALLBACKS = (
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-flash-lite-latest",
        "gemini-3.1-flash-lite",
        "gemini-3.7-flash",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-flash-latest",
    )

    def __init__(self, model: str, api_key: str | None = None,
                 thinking_level: str = "low"):
        from google import genai  # imported lazily so the other provider works alone

        self.model = model
        self.thinking_level = thinking_level
        self._genai = genai
        # Pin v1beta: the current Gemini 3.x model ids and thinking_level are
        # not all served on v1, which fails with a confusing 404.
        self._client = genai.Client(
            api_key=api_key or os.environ.get("GEMINI_API_KEY"),
            http_options={"api_version": "v1beta"})
        self._contents: list = []
        self._cfg = None
        # model -> chain, de-duplicated, primary first
        self._chain = [model] + [m for m in self.FALLBACKS if m != model]
        self.active_model = model
        self.incidents: list[str] = []

    # -- resilience ---------------------------------------------------------
    @staticmethod
    def _status_of(exc: Exception) -> int | None:
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if isinstance(code, int):
            return code
        for n in RETRYABLE_STATUS:
            if str(n) in str(exc)[:80]:
                return n
        return None

    def _generate(self):
        """One logical request: retry, then fail over, then give up loudly."""
        last: Exception | None = None
        for model in self._chain:
            for attempt in range(MAX_ATTEMPTS_PER_MODEL):
                try:
                    r = self._client.models.generate_content(
                        model=model, contents=self._contents, config=self._cfg)
                    if model != self.active_model:
                        self.incidents.append(
                            f"failover: {self.active_model} -> {model}")
                        self.active_model = model
                    return r
                except Exception as e:  # noqa: BLE001 - vendor exceptions vary
                    last = e
                    status = self._status_of(e)
                    if status in FAILOVER_STATUS:
                        self.incidents.append(f"{model} HTTP {status}: unusable")
                        break                      # next model in the chain
                    if status not in RETRYABLE_STATUS:
                        raise                      # our bug - do not mask it
                    self.incidents.append(
                        f"{model} HTTP {status} (attempt {attempt + 1})")
                    if attempt < MAX_ATTEMPTS_PER_MODEL - 1:
                        base = (BACKOFF_RATE_LIMIT_S if status == 429
                                else BACKOFF_BASE_S)
                        time.sleep(base * (2 ** attempt) + random.uniform(0, 0.4))
        raise RuntimeError(
            f"All Gemini models in the failover chain are unavailable "
            f"({self._chain}). Last error: {last}") from last

    def begin(self, system: str, tools: list[dict]) -> None:
        from google.genai import types

        decls = [
            types.FunctionDeclaration(
                name=t["name"],
                description=t["description"],
                parameters=_to_gemini_schema(t["input_schema"]),
            )
            for t in tools
        ]
        kw: dict = dict(
            system_instruction=system,
            tools=[types.Tool(function_declarations=decls)],
            max_output_tokens=MAX_TOKENS,
            # A retailer will not wait on a phone call. Low thinking keeps
            # turn latency inside the window where speech feels live.
            thinking_config=types.ThinkingConfig(thinking_level=self.thinking_level),
            # We dispatch tools ourselves: the tool layer is the authority and
            # must be able to REFUSE a call. Never let the SDK auto-run them.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True),
        )
        self._cfg = types.GenerateContentConfig(**kw)
        self._contents = []

    def user(self, text: str) -> None:
        from google.genai import types
        self._contents.append(
            types.Content(role="user", parts=[types.Part(text=text)]))

    def step(self) -> Step:
        before = len(self.incidents)
        r = self._generate()

        cand = r.candidates[0] if r.candidates else None
        parts = (cand.content.parts if cand and cand.content else None) or []

        s = Step()
        for p in parts:
            if getattr(p, "function_call", None):
                fc = p.function_call
                s.tool_calls.append(ToolCall(
                    id=fc.id or f"call_{len(s.tool_calls)}",
                    name=fc.name, args=dict(fc.args or {})))
            elif getattr(p, "text", None):
                if getattr(p, "thought", False):
                    s.thought += p.text
                elif p.text.strip():
                    s.text.append(p.text.strip())

        # Append the model's turn VERBATIM - this is what carries
        # thought_signature forward. Rebuilding it would silently break
        # multi-step tool reasoning.
        if cand is not None and cand.content is not None:
            self._contents.append(cand.content)

        u = r.usage_metadata
        if u is not None:
            s.usage = {
                "input": u.prompt_token_count or 0,
                "output": (u.candidates_token_count or 0) + (u.thoughts_token_count or 0),
                "cache_read": u.cached_content_token_count or 0,
                "cache_write": 0,
                "requests": 1,
            }
        s.incidents = self.incidents[before:]
        return s

    def tool_results(self, pairs: list[tuple[ToolCall, dict]]) -> None:
        from google.genai import types
        parts = []
        for call, out in pairs:
            parts.append(types.Part(function_response=types.FunctionResponse(
                id=call.id,
                name=call.name,
                response=_jsonable(out),
            )))
        self._contents.append(types.Content(role="user", parts=parts))


# ---------------------------------------------------------------------------
# Anthropic Claude
# ---------------------------------------------------------------------------
class ClaudeProvider:
    """Anthropic Claude API, via the official `anthropic` SDK."""

    name = "anthropic"

    def __init__(self, model: str, api_key: str | None = None,
                 effort: str = "low"):
        from anthropic import Anthropic

        self.model = model
        self.effort = effort
        self._client = Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))
        self._messages: list[dict] = []
        self._system: list[dict] = []
        self._tools: list[dict] = []

    def begin(self, system: str, tools: list[dict]) -> None:
        # Cache the system prompt + tool schemas: byte-identical on every turn
        # of every call, so from the second request they are served at ~1/20th
        # of input price and shave latency off each turn.
        self._system = [{"type": "text", "text": system,
                         "cache_control": {"type": "ephemeral"}}]
        self._tools = tools
        self._messages = []

    def user(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    def step(self) -> Step:
        resp = self._client.messages.create(
            model=self.model, max_tokens=MAX_TOKENS,
            system=self._system, tools=self._tools,
            output_config={"effort": self.effort},
            messages=self._messages,
        )
        s = Step()
        assistant: list[dict] = []
        for block in resp.content:
            if block.type == "text":
                if block.text.strip():
                    s.text.append(block.text.strip())
                assistant.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                assistant.append({"type": "tool_use", "id": block.id,
                                  "name": block.name, "input": block.input})
                s.tool_calls.append(ToolCall(id=block.id, name=block.name,
                                             args=dict(block.input)))
        self._messages.append({"role": "assistant", "content": assistant})

        u = resp.usage
        s.usage = {
            "input": u.input_tokens, "output": u.output_tokens,
            "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
            "requests": 1,
        }
        return s

    def tool_results(self, pairs: list[tuple[ToolCall, dict]]) -> None:
        self._messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id,
             "content": json.dumps(out, default=str)}
            for call, out in pairs
        ]})


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------
def make_provider(provider: str | None = None, model: str | None = None) -> Provider:
    from .config import ANTHROPIC_MODEL, EFFORT, GEMINI_MODEL, resolve_provider

    name = (provider or resolve_provider()).lower()
    if name == "gemini":
        return GeminiProvider(model or GEMINI_MODEL, thinking_level=EFFORT)
    if name in ("anthropic", "claude"):
        return ClaudeProvider(model or ANTHROPIC_MODEL, effort=EFFORT)
    raise ValueError(f"Unknown LLM provider {name!r} (expected 'gemini' or 'anthropic')")
