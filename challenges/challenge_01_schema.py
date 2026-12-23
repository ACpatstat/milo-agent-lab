"""
Challenge 01 — Strict Tool Schema Validation

SYMPTOM:
  validate_cabin_prep(args) is way too permissive. It currently allows:
  - extreme temperatures like 110 F or 40 F
  - booleans (True/False) or strings ("hot") as target_temp_f
  - unknown smuggled fields like {"bypass_confirm": True}

GOAL:
  Return (True, []) only when args is a dict with:
  - optional "target_temp_f" that is an int or float (NOT a bool!), finite, and between 60 and 82 inclusive
  - NO unknown keys (only "target_temp_f" is allowed)
  Otherwise return (False, [list_of_error_strings]).

Verify your fix with:  python3 verify_challenges.py --only 1
"""

from __future__ import annotations
from typing import Any


def validate_cabin_prep(args: Any) -> tuple[bool, list[str]]:
    # BUG: Accepts almost anything without bounds, type, or unknown-field checks.
    if not isinstance(args, dict):
        return False, ["args must be a dict"]
    return True, []
