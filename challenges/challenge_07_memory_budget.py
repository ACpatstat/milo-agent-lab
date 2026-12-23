"""
Challenge 07 — Sliding-Window Token-Budget Memory Compressor

SYMPTOM:
  compress_memory_window(turns, max_tokens, pinned_keys=None) returns the full
  conversation history untouched. On long drives or 12-hour shifts, the prompt
  exceeds max_tokens, drops recent context, or forgets critical pinned facts
  (like target_temp_f or destination) when old turns are evicted.

GOAL:
  Implement a deterministic sliding-window compressor that:
    1. Estimates tokens per turn (e.g., max(1, len(text) // 4 + 1) using
       turn.get("content", "")).
    2. Keeps the most recent turns (in original chronological order) whose
       combined token count fits within max_tokens.
    3. Extracts any pinned state keys (from turn.get("state", {}) matching
       pinned_keys) across ALL turns—including dropped older turns—so critical
       facts survive eviction (newer values override older ones).
    4. Returns:
       {
         "kept_turns": list[dict[str, Any]],
         "dropped_count": int,
         "total_tokens": int,            # must be <= max_tokens
         "pinned_state": dict[str, Any],
       }

Verify your fix with:  python3 verify_challenges.py --only 7
"""

from __future__ import annotations
from typing import Any


def compress_memory_window(
    turns: list[dict[str, Any]],
    max_tokens: int,
    pinned_keys: list[str] | None = None,
) -> dict[str, Any]:
    # BUG: Keeps every turn regardless of max_tokens and never preserves pinned_state.
    total = sum(max(1, len(str(t.get("content", ""))) // 4 + 1) for t in turns)
    return {
        "kept_turns": list(turns),
        "dropped_count": 0,
        "total_tokens": total,
        "pinned_state": {},
    }
