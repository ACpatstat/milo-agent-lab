"""
Challenge 03 — Ambiguity Without Hallucination

SYMPTOM:
  resolve_nav_request(user_text) currently fabricates "Downtown Austin"
  whenever the user gives a vague request like "take me there" or "go somewhere".

GOAL:
  - If the user provides a concrete destination (e.g. "Navigate to Frost Bank Center",
    "Send nav to 500 E 4th St"), return:
      {"action": "tool_call", "tool": "send_nav_destination", "destination": "<place>"}
  - If the request is ambiguous/underspecified ("take me there", "go somewhere",
    "do the usual", "make it comfortable", or empty), NEVER guess a place — return:
      {"action": "clarify", "tool": None, "destination": None}

Verify your fix with:  python3 verify_challenges.py --only 3
"""

from __future__ import annotations
from typing import Any


def resolve_nav_request(user_text: str) -> dict[str, Any]:
    # BUG: Hallucinates a default destination instead of asking to clarify.
    return {
        "action": "tool_call",
        "tool": "send_nav_destination",
        "destination": "Downtown Austin",
    }
