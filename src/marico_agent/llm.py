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

import concurrent.futures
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
# A live retailer will not hold the line. Any single model request that has
# not returned by this point is treated as a failure and failed over, because
# a slow vendor is operationally identical to a down one. Discovered while
# benchmarking Groq: a model that answers a toy prompt in 0.2s took over a
# minute per turn on the real 17-tool payload, with nothing in the loop to
# stop it. Raise MARICO_LLM_TIMEOUT_S for batch or evaluation runs.
REQUEST_TIMEOUT_S = float(os.getenv("MARICO_LLM_TIMEOUT_S", "20"))
# A per-request timeout bounds one call; it does NOT bound the chain. With 8
# models x 3 attempts that is up to 8 minutes for a single turn - which is how
# the live scenario suite came to stall for minutes on one scenario. So a
# logical turn also carries a total deadline, after which we stop walking the
# chain and report honestly rather than make the retailer wait.
TURN_DEADLINE_S = float(os.getenv("MARICO_LLM_TURN_DEADLINE_S", "45"))

# Models known to be exhausted (429) or absent (404) are parked and skipped.
# Without this, every new CallSession re-probes the same dead models from the
# top of the chain, paying the full timeout each time. Process-wide on
# purpose: quota is an account-level fact, not a per-call one.
_DEAD_UNTIL: dict[str, float] = {}
DEAD_MODEL_COOLDOWN_S = float(os.getenv("MARICO_DEAD_MODEL_COOLDOWN_S", "900"))


def _mark_dead(model: str, seconds: float | None = None) -> None:
    _DEAD_UNTIL[model] = time.time() + (
        DEAD_MODEL_COOLDOWN_S if seconds is None else seconds)


def _is_dead(model: str) -> bool:
    until = _DEAD_UNTIL.get(model)
    if until is None:
        return False
    if time.time() >= until:
        del _DEAD_UNTIL[model]
        return False
    return True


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


# One shared pool. Vendor SDKs do their own internal retrying and do not
# always honour their own timeout setting - the Gemini SDK sat on a single
# call for many minutes during the live scenario suite, so the per-attempt
# deadline below never got a chance to run. The only bound we can trust is
# our own wall clock, so every vendor call goes through here.
#
# An abandoned call's thread keeps running until the SDK gives up; we simply
# stop waiting for it. That is the right trade on a phone call, and the pool
# is bounded so a storm of slow calls cannot grow without limit.
_POOL = concurrent.futures.ThreadPoolExecutor(
    max_workers=int(os.getenv("MARICO_LLM_POOL", "8")),
    thread_name_prefix="llm")


class HardTimeout(TimeoutError):
    """Our own wall-clock timeout, independent of any vendor SDK."""


def _with_hard_timeout(fn, seconds: float):
    fut = _POOL.submit(fn)
    try:
        return fut.result(timeout=seconds)
    except concurrent.futures.TimeoutError:
        fut.cancel()
        raise HardTimeout(
            f"no response within {seconds:g}s") from None


def _is_malformed_tool_call(exc: Exception) -> bool:
    """A 400 caused by the MODEL inventing a tool name, not by a bad request."""
    t = str(exc)[:400].lower()
    return "tool_use_failed" in t or "tool call validation failed" in t


def _is_timeout(exc: Exception) -> bool:
    """Vendor SDKs raise different timeout types; match on name and text."""
    if isinstance(exc, HardTimeout):
        return True
    name = type(exc).__name__.lower()
    if "timeout" in name or "deadline" in name:
        return True
    text = str(exc)[:160].lower()
    return "timeout" in text or "timed out" in text or "deadline_exceeded" in text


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
            http_options={"api_version": "v1beta",
                          "timeout": int(REQUEST_TIMEOUT_S * 1000)})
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
        deadline = time.time() + TURN_DEADLINE_S
        for model in self._chain:
            if _is_dead(model):
                continue
            for attempt in range(MAX_ATTEMPTS_PER_MODEL):
                if time.time() >= deadline:
                    self.incidents.append(
                        "turn deadline " + str(TURN_DEADLINE_S) + "s exceeded at " + model)
                    raise TimeoutError(
                        "No Gemini model answered within "
                        + str(TURN_DEADLINE_S) + "s (chain: " + str(self._chain) + ")")
                try:
                    r = _with_hard_timeout(
                        lambda m=model: self._client.models.generate_content(
                            model=m, contents=self._contents, config=self._cfg),
                        REQUEST_TIMEOUT_S)
                    if model != self.active_model:
                        self.incidents.append(
                            f"failover: {self.active_model} -> {model}")
                        self.active_model = model
                    return r
                except Exception as e:  # noqa: BLE001 - vendor exceptions vary
                    last = e
                    if _is_timeout(e):
                        self.incidents.append(
                            f"{model} timed out after {REQUEST_TIMEOUT_S:g}s")
                        break
                    status = self._status_of(e)
                    if status in FAILOVER_STATUS:
                        _mark_dead(model)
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
# Groq
# ---------------------------------------------------------------------------
class GroqProvider:
    """Groq, via the official `groq` SDK (OpenAI-compatible schema).

    Added expecting a latency win, kept for a different reason.

    Groq's whole proposition is speed, and on a 2-tool toy prompt it
    delivers: 0.20-0.79 s per turn. Against this agent's real payload - 17
    tool schemas plus the full system prompt - it does not:

        model                 opening turn   order turn (3 model calls)
        qwen/qwen3.8-27b          40.1 s         63.1 s
        openai/gpt-oss-20b         1.15 s        19.0 s
        openai/gpt-oss-120b        1.19 s        19.2 s
        gemini-3.5-flash           3.0 s          1.5-4.4 s

    Quicker to first token, far slower once a turn needs several tool
    round-trips - which is most real turns. Gemini therefore stays primary.

    Groq is kept because a third vendor on a separate quota is worth having
    when the primary is metered (and because Groq also serves
    whisper-large-v3, the obvious production replacement for the browser
    speech API). The lesson is about benchmarking, not about Groq: a toy
    prompt measured the wrong thing by an order of magnitude.
    """

    name = "groq"

    FALLBACKS = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b")

    def __init__(self, model: str, api_key: str | None = None,
                 effort: str = "low"):
        from groq import Groq

        self.model = model
        self.effort = effort
        self._client = Groq(api_key=api_key or os.environ.get("GROQ_API_KEY"),
                            timeout=REQUEST_TIMEOUT_S)
        self._messages: list[dict] = []
        self._tools: list[dict] = []
        self._chain = [model] + [m for m in self.FALLBACKS if m != model]
        self.active_model = model
        self.incidents: list[str] = []

    def begin(self, system: str, tools: list[dict]) -> None:
        self._tools = [{"type": "function", "function": {
            "name": t["name"], "description": t["description"],
            "parameters": t["input_schema"]}} for t in tools]
        self._messages = [{"role": "system", "content": system}]

    def user(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    @staticmethod
    def _status_of(exc: Exception) -> int | None:
        code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        if isinstance(code, int):
            return code
        for n in RETRYABLE_STATUS | FAILOVER_STATUS:
            if str(n) in str(exc)[:80]:
                return n
        return None

    def _create(self):
        last: Exception | None = None
        deadline = time.time() + TURN_DEADLINE_S
        for model in self._chain:
            if _is_dead(model):
                continue
            for attempt in range(MAX_ATTEMPTS_PER_MODEL):
                if time.time() >= deadline:
                    self.incidents.append(
                        "turn deadline " + str(TURN_DEADLINE_S) + "s exceeded at " + model)
                    raise TimeoutError(
                        "No Groq model answered within "
                        + str(TURN_DEADLINE_S) + "s (chain: " + str(self._chain) + ")")
                try:
                    kw: dict = dict(model=model, messages=self._messages,
                                    tools=self._tools, max_tokens=MAX_TOKENS)
                    if model.startswith("openai/gpt-oss"):
                        kw["reasoning_effort"] = self.effort
                    r = _with_hard_timeout(
                        lambda: self._client.chat.completions.create(**kw),
                        REQUEST_TIMEOUT_S)
                    if model != self.active_model:
                        self.incidents.append(
                            f"failover: {self.active_model} -> {model}")
                        self.active_model = model
                    return r
                except Exception as e:  # noqa: BLE001
                    last = e
                    if _is_timeout(e):
                        # Too slow to be useful on a phone call. Next model.
                        self.incidents.append(
                            f"{model} timed out after {REQUEST_TIMEOUT_S:g}s")
                        break
                    status = self._status_of(e)
                    if status in FAILOVER_STATUS:
                        _mark_dead(model)
                        self.incidents.append(f"{model} HTTP {status}: unusable")
                        break
                    if _is_malformed_tool_call(e):
                        # The model emitted a tool name that is not in the
                        # request (observed from gpt-oss-20b:
                        # "resolve_product<|channel|>commentary"). That is the
                        # model failing, not our request being wrong, so it is
                        # a reason to use a different model rather than to
                        # drop a live call with a 400.
                        self.incidents.append(
                            f"{model}: malformed tool call, failing over")
                        break
                    if status not in RETRYABLE_STATUS:
                        raise
                    self.incidents.append(
                        f"{model} HTTP {status} (attempt {attempt + 1})")
                    if attempt < MAX_ATTEMPTS_PER_MODEL - 1:
                        time.sleep(BACKOFF_BASE_S * (2 ** attempt)
                                   + random.uniform(0, 0.4))
        raise RuntimeError(
            f"All Groq models in the failover chain are unavailable "
            f"({self._chain}). Last error: {last}") from last

    def step(self) -> Step:
        before = len(self.incidents)
        r = self._create()
        msg = r.choices[0].message

        s = Step()
        if msg.content and msg.content.strip():
            s.text.append(msg.content.strip())
        tool_calls = list(msg.tool_calls or [])
        for tc in tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                # Malformed tool arguments are a refusal, not a crash. The
                # tool layer will reject whatever this becomes.
                args = {}
                self.incidents.append(
                    f"{self.active_model}: unparseable tool arguments for "
                    f"{tc.function.name}")
            if not isinstance(args, dict):
                args = {}
            s.tool_calls.append(ToolCall(id=tc.id, name=tc.function.name,
                                         args=args))

        assistant: dict = {"role": "assistant", "content": msg.content or ""}
        if tool_calls:
            assistant["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name,
                              "arguments": tc.function.arguments}}
                for tc in tool_calls]
        self._messages.append(assistant)

        u = getattr(r, "usage", None)
        if u is not None:
            s.usage = {
                "input": getattr(u, "prompt_tokens", 0) or 0,
                "output": getattr(u, "completion_tokens", 0) or 0,
                "cache_read": 0, "cache_write": 0, "requests": 1,
            }
        s.incidents = self.incidents[before:]
        return s

    def tool_results(self, pairs: list[tuple[ToolCall, dict]]) -> None:
        for call, out in pairs:
            self._messages.append({
                "role": "tool", "tool_call_id": call.id,
                "content": json.dumps(out, default=str),
            })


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
    if name == "groq":
        from .config import GROQ_MODEL
        return GroqProvider(model or GROQ_MODEL, effort=EFFORT)
    if name == "gemini":
        return GeminiProvider(model or GEMINI_MODEL, thinking_level=EFFORT)
    if name in ("anthropic", "claude"):
        return ClaudeProvider(model or ANTHROPIC_MODEL, effort=EFFORT)
    raise ValueError(
        f"Unknown LLM provider {name!r} (expected 'groq', 'gemini' or 'anthropic')")
