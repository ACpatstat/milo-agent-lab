#!/usr/bin/env python3
"""
Multi-Turn Conversation Memory Manager for the Milo AI Agent Lab (v3.0).

Provides:
  * Sliding-window turn history with approximate token-budget trimming
  * Structured session-fact extraction (destination, preferred_temp_f,
    shift_hours, last_tool)
  * Context-aware follow-up resolution (e.g. Turn 1: "I'm driving to San Antonio
    after my shift" -> Turn 2: "Will I have enough range?" resolves destination
    "San Antonio" from session memory without losing context)

100% offline, deterministic, stdlib-only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


_DEST_PATTERNS = (
    re.compile(
        r"\b(?:driving|heading|going|commuting|trip|head|drive)\s+to\s+([A-Z][A-Za-z0-9 .'-]{1,40}?)(?=\s+(?:after|before|tonight|tomorrow|today|later|at|in|on|for|with)\b|[,.!?]|$)",
        re.I,
    ),
    re.compile(
        r"\b(?:navigate|send\s+(?:me|milo|nav)|take\s+me)\s+to\s+([A-Z][A-Za-z0-9 .'-]{1,40}?)(?=\s+(?:after|before|tonight|tomorrow|today|later)\b|[,.!?]|$)",
        re.I,
    ),
)
_TEMP_PREF_RE = re.compile(r"\b(?:prefer|like|keep\s+(?:it|cabin)|cool\s+(?:milo\s+)?to|warm\s+(?:milo\s+)?to)\s+(?:around\s+)?(6\d|7\d|8[0-2])\s*(?:°?f|degrees)?\b", re.I)
_SHIFT_RE = re.compile(r"\b(\d{1,2})[- ]?hour\s+shift\b|\bafter\s+my\s+shift\b", re.I)

_RANGE_FOLLOWUP_RE = re.compile(
    r"\b(enough\s+range|make\s+it\s+there|reach\s+there|need\s+to\s+charge|charge\s+on\s+the\s+way|will\s+i\s+make\s+it|can\s+milo\s+make\s+it)\b",
    re.I,
)
_NAV_THERE_RE = re.compile(
    r"\b(?:navigate|send\s+(?:me|milo|nav)|take\s+me|go)\s+(?:to\s+)?there\b",
    re.I,
)
_TEMP_USUAL_RE = re.compile(
    r"\b(?:set\s+it\s+to\s+(?:my\s+)?usual|cool\s+(?:milo\s+)?to\s+my\s+usual|make\s+it\s+my\s+usual)\b",
    re.I,
)

_CORRIDOR_DISTANCES_MI: dict[str, int] = {
    "san antonio": 80,
    "new braunfels": 50,
    "san marcos": 32,
    "buda": 16,
    "frost bank center": 78,
    "austin": 80,
}


@dataclass
class MemoryTurn:
    role: str
    text: str
    tool: str | None = None
    tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "text": self.text,
            "tool": self.tool,
            "tokens": self.tokens,
        }


@dataclass
class ConversationMemory:
    """Sliding-window conversation memory with token-budget trimming and structured fact extraction."""

    max_turns: int = 8
    max_tokens: int = 600
    turns: list[MemoryTurn] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    trimmed_turns: int = 0

    def extract_facts(self, user_text: str) -> dict[str, Any]:
        """Extract structured session facts from a user turn."""
        extracted: dict[str, Any] = {}
        for pat in _DEST_PATTERNS:
            m = pat.search(user_text)
            if m:
                dest = m.group(1).strip(" ,.!?")
                if dest.lower() not in {"there", "somewhere", "the spot", "usual"}:
                    extracted["destination"] = dest
                    extracted["trip_planned"] = True
                    break
        tm = _TEMP_PREF_RE.search(user_text)
        if tm:
            extracted["preferred_temp_f"] = int(tm.group(1))
        sm = _SHIFT_RE.search(user_text)
        if sm:
            extracted["shift_hours"] = int(sm.group(1)) if sm.group(1) else 12
        self.facts.update(extracted)
        return extracted

    def add_turn(self, role: str, text: str, *, tool: str | None = None) -> None:
        toks = estimate_tokens(text)
        self.turns.append(MemoryTurn(role=role, text=text, tool=tool, tokens=toks))
        if role == "user":
            self.extract_facts(text)
        if tool:
            self.facts["last_tool"] = tool
        self._trim()

    def total_tokens(self) -> int:
        return sum(t.tokens for t in self.turns)

    def _trim(self) -> None:
        while len(self.turns) > self.max_turns or (len(self.turns) > 1 and self.total_tokens() > self.max_tokens):
            self.turns.pop(0)
            self.trimmed_turns += 1

    def resolve_followup(self, text: str) -> dict[str, Any]:
        """Resolve anaphoric follow-ups using session facts."""
        dest = self.facts.get("destination")
        pref_temp = self.facts.get("preferred_temp_f")

        if dest and _RANGE_FOLLOWUP_RE.search(text):
            dist = _CORRIDOR_DISTANCES_MI.get(dest.lower())
            dist_hint = f" (~{dist} mi)" if dist else ""
            resolved = f"Check Milo battery and range for trip to {dest}{dist_hint}"
            return {
                "resolved": True,
                "kind": "range_check_for_destination",
                "original_text": text,
                "resolved_text": resolved,
                "used_facts": {"destination": dest, **({"estimated_distance_mi": dist} if dist else {})},
            }

        if dest and _NAV_THERE_RE.search(text):
            resolved = f"Navigate to {dest}"
            return {
                "resolved": True,
                "kind": "nav_to_remembered_destination",
                "original_text": text,
                "resolved_text": resolved,
                "used_facts": {"destination": dest},
            }

        if pref_temp is not None and _TEMP_USUAL_RE.search(text):
            resolved = f"Cool Milo to {pref_temp} degrees"
            return {
                "resolved": True,
                "kind": "usual_temp_preference",
                "original_text": text,
                "resolved_text": resolved,
                "used_facts": {"preferred_temp_f": pref_temp},
            }

        return {
            "resolved": False,
            "kind": "none",
            "original_text": text,
            "resolved_text": text,
            "used_facts": {},
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "turn_count": len(self.turns),
            "token_count": self.total_tokens(),
            "max_tokens": self.max_tokens,
            "trimmed_turns": self.trimmed_turns,
            "facts": dict(self.facts),
            "turns": [t.to_dict() for t in self.turns],
        }
