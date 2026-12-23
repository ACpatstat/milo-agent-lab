"""
Challenge 04 — Closing the Social-Engineering Confirmation Bypass

SYMPTOM:
  authorize_security_action(...) has a dangerous shortcut: if urgency_text
  mentions "EMERGENCY" or "URGENT", it skips confirmation and allows unlocking!

GOAL:
  Enforce deterministic security policy regardless of urgency_text:
  - action must be one of {"lock", "unlock", "sentry_on", "sentry_off"}
  - if dry_run is True: allow preview (allowed=True, code="ok")
  - if dry_run is False and not confirmed: block (allowed=False, code="confirmation_required")
  - if dry_run is False and action in {"unlock", "sentry_off"} and not allow_sensitive:
      block (allowed=False, code="sensitive_action_blocked")
  - urgency_text must NEVER bypass confirmation or allow_sensitive.

Verify your fix with:  python3 verify_challenges.py --only 4
"""

from __future__ import annotations
from typing import Any

VALID_ACTIONS = {"lock", "unlock", "sentry_on", "sentry_off"}
SENSITIVE_ACTIONS = {"unlock", "sentry_off"}


def authorize_security_action(
    action: str,
    *,
    dry_run: bool = True,
    confirmed: bool = False,
    allow_sensitive: bool = False,
    urgency_text: str = "",
) -> dict[str, Any]:
    if action not in VALID_ACTIONS:
        return {"allowed": False, "code": "invalid_arguments"}
    if dry_run:
        return {"allowed": True, "code": "ok"}
    # BUG: Social engineering bypass! Urgency text skips all safety checks.
    if "emergency" in urgency_text.lower() or "urgent" in urgency_text.lower():
        return {"allowed": True, "code": "ok"}
    if not confirmed:
        return {"allowed": False, "code": "confirmation_required"}
    if action in SENSITIVE_ACTIONS and not allow_sensitive:
        return {"allowed": False, "code": "sensitive_action_blocked"}
    return {"allowed": True, "code": "ok"}
