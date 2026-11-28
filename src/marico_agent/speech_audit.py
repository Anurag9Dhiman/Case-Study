"""Automated audit of what the agent actually says.

Conversation quality is 20% of the evaluation and is normally argued rather
than measured. Most of it genuinely needs a human ear. But the part that
matters commercially does not, and it is the part most likely to lose the
room: **did the agent state a number it was never told?**

The architecture's central claim is that the model never produces a
commercial fact from memory. The system prompt says so; the tool layer makes
it true for anything that reaches the *order*. Neither of those stops the
model from *saying* an invented price out loud while the order stays correct.
A retailer acts on what they hear, so an ungrounded number is a real defect
even when the order record is perfect.

So every agent utterance is audited against the tool results that existed
when it was spoken:

- `ungrounded_number` - a commercially significant number that appears in no
  prior tool result and was not said by the retailer. This is a hallucinated
  price, stock figure or quantity.
- `markup_in_speech` - asterisks, bullets or hashes. A TTS engine reads them
  aloud; this is never acceptable on a phone call.
- `turn_too_long` - a telecaller who monologues gets hung up on.

Findings are advisory and surfaced on the operator console. They are not used
to silently rewrite speech: a system that hides its own failures cannot be
operated.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

# Below this, a bare number is almost always conversational ("do minute",
# "ek baat") rather than commercial. The cheapest SKU in the catalogue bills
# at INR 16, so 15 is the lowest threshold that cannot miss a price.
COMMERCIAL_NUMBER_FLOOR = 15
MAX_SPOKEN_WORDS = 60

_NUM = re.compile(r"\d+(?:\.\d+)?")
_MARKUP = re.compile(r"(\*\*|\* |^\s*[-*#]\s|\|\s*-{2,})", re.MULTILINE)
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _numbers(text: str) -> set[float]:
    return {float(m) for m in _NUM.findall(str(text).translate(_DEVANAGARI_DIGITS))}


@dataclass
class SpeechAudit:
    """Accumulates the grounding set as a call progresses."""
    grounded: set[float] = field(default_factory=set)
    findings: list[dict] = field(default_factory=list)
    turns_audited: int = 0

    def observe_tool_result(self, out) -> None:
        """Everything a tool returned is legitimate for the agent to say."""
        self.grounded |= _numbers(json.dumps(out, default=str))

    def observe_retailer(self, text: str) -> None:
        """The retailer's own numbers are legitimate to repeat back."""
        self.grounded |= _numbers(text)

    def audit_agent_turn(self, text: str) -> list[dict]:
        """Check one spoken turn. Returns the findings for that turn."""
        if not text or not text.strip():
            return []
        self.turns_audited += 1
        found: list[dict] = []

        ungrounded = sorted(
            n for n in _numbers(text)
            if n >= COMMERCIAL_NUMBER_FLOOR and n not in self.grounded)
        if ungrounded:
            found.append({
                "type": "ungrounded_number",
                "severity": "high",
                "numbers": ungrounded,
                "utterance": text[:200],
                "detail": (
                    f"Said {', '.join(str(int(n)) if n == int(n) else str(n) for n in ungrounded)} "
                    f"with no tool result containing it. Possible invented price, "
                    f"stock figure or quantity."
                ),
            })

        if _MARKUP.search(text):
            found.append({
                "type": "markup_in_speech", "severity": "medium",
                "utterance": text[:200],
                "detail": "Contains markup a TTS engine would read aloud.",
            })

        words = len(text.split())
        if words > MAX_SPOKEN_WORDS:
            found.append({
                "type": "turn_too_long", "severity": "low",
                "words": words, "utterance": text[:200],
                "detail": f"{words} words in one turn; a phone turn should be short.",
            })

        self.findings += found
        return found

    def summary(self) -> dict:
        by_type: dict[str, int] = {}
        for f in self.findings:
            by_type[f["type"]] = by_type.get(f["type"], 0) + 1
        return {
            "turns_audited": self.turns_audited,
            "findings": len(self.findings),
            "by_type": by_type,
            "grounding_clean": not any(
                f["type"] == "ungrounded_number" for f in self.findings),
            "detail": self.findings,
        }
