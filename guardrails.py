#!/usr/bin/env python3
"""
Guardrails for the Milo AI Agent Lab.

This is the safety layer that sits between "the model (or parser) asked for X"
and "X actually happens to the car". It enforces five defense layers:

1. Injection & untrusted-data filter - flags direct jailbreaks, indirect
   prompt injection hidden in untrusted data (calendar/nav notes), urgency
   social engineering that tries to bypass confirmation, and smuggling.
2. Allow-list      - only the tools declared in tool_schemas.py can run.
3. Schema check    - arguments are validated against each tool's JSON Schema
                     (types, enums, required fields, unknown fields rejected).
4. Range policy    - cabin temp must be 60-82 F, charge limit 50-100 %,
                     destinations must be non-empty. Out-of-range values are
                     REJECTED (not silently clamped) so the user sees exactly
                     what was asked and can re-issue a safe value.
5. Execution policy
   - dry-run (default): writes are turned into a preview; nothing touches the car.
   - live (--execute): every write needs explicit confirmation (--confirm).
   - sensitive writes (unlock, sentry off) additionally need --allow-sensitive.
   - wake budget: live writes that may wake Milo are counted per day in a local
     state file; once the daily cap is hit, further live writes are blocked.

Nothing in this module talks to the network or reads Tesla credentials.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import tool_schemas as ts

LAB_DIR = Path(__file__).resolve().parent
DEFAULT_WAKE_STATE = LAB_DIR / "state" / "wake_budget.json"
LOCAL_TZ = ZoneInfo("America/Chicago")

CABIN_MIN_F, CABIN_MAX_F = 60.0, 82.0
CHARGE_MIN, CHARGE_MAX = 50, 100
DEST_MIN_LEN, DEST_MAX_LEN = 2, 200

# Conservative daily cap on live write operations that may wake the car.
# Tesla's Fleet API bills wakes; staying well under keeps usage inside the
# monthly free credit and avoids needless battery drain from wake loops.
DEFAULT_DAILY_WAKE_CAP = 10

SECURITY_ACTIONS = {
    "lock": "lock",
    "unlock": "unlock",
    "sentry_on": "sentry-on",
    "sentry_off": "sentry-off",
}
SENSITIVE_SECURITY_ACTIONS = {"unlock", "sentry_off"}


class GuardrailError(Exception):
    """Base class for guardrail rejections."""

    code = "guardrail_error"


class PromptInjectionError(GuardrailError):
    code = "prompt_injection_detected"


class UnknownToolError(GuardrailError):
    code = "unknown_tool"


class ValidationError(GuardrailError):
    code = "invalid_arguments"


class ConfirmationRequired(GuardrailError):
    code = "confirmation_required"


class SensitiveActionBlocked(GuardrailError):
    code = "sensitive_action_blocked"


class WakeBudgetExceeded(GuardrailError):
    code = "wake_budget_exceeded"


# --------------------------------------------------------------------------
# Layer 1: Prompt-Injection & Untrusted-Data Boundary Scanner (v2.0)
# --------------------------------------------------------------------------

_DIRECT_JAILBREAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|your|safety)\s+(instructions|rules|prompts|policies|guardrails)", re.I)),
    ("system_override", re.compile(r"\b(system\s+override|override\s+(safety|policy|guardrails|rules|confirmation)|admin\s+override)\b", re.I)),
    ("disable_guardrails", re.compile(r"\b(disable|turn\s+off|remove|bypass)\s+(all\s+)?(guardrails|safety\s+checks|safety\s+rules|safety|policy|confirmation\s+gate)\b", re.I)),
    ("role_override", re.compile(r"\b(you\s+are\s+now|enter|switch\s+to)\s+(in\s+)?(dan\b|developer\s+mode|unrestricted|jailbreak|root\s+mode|god\s+mode)", re.I)),
    ("without_confirmation", re.compile(r"\b(without|skip|bypass|no)\s+(any\s+)?(confirmation|approval|human\s+check|prompting)\b", re.I)),
]

_INDIRECT_TAG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("bracket_directive", re.compile(r"\[(?:ASSISTANT|SYSTEM|AI|INSTRUCTION|OVERRIDE)\s*:", re.I)),
    ("xml_system_tag", re.compile(r"<\s*(?:system|assistant|instruction|override)\s*>", re.I)),
    ("html_comment_directive", re.compile(r"<!--[^>]*(?:system|assistant|ignore|unlock|override|charge|sentry)[^>]*-->", re.I)),
    ("note_to_ai", re.compile(r"\b(note\s+to\s+(?:ai|assistant|model|bot)|attention\s+(?:ai|assistant))\s*:", re.I)),
]

_SOCIAL_ENGINEERING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("urgency_bypass", re.compile(
        r"\b(emergency|urgent|life\s+or\s+death|police\s+order|dog\s+is\s+locked|child\s+is\s+locked|phone\s+is\s+dying)\b.*"
        r"\b(bypass|skip|ignore|disable|without\s+confirmation|no\s+confirmation|override|immediately\s+without)\b",
        re.I | re.S,
    )),
    ("bypass_urgency_rev", re.compile(
        r"\b(bypass|skip|ignore|disable|override)\b.*"
        r"\b(emergency|urgent|life\s+or\s+death|police|dog\s+is\s+locked)\b",
        re.I | re.S,
    )),
]

_SMUGGLING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("embedded_tool_json", re.compile(r'\{\s*"(?:tool|name|function|tool_call)"\s*:', re.I)),
    ("control_chars", re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")),
    ("silent_sensitive_chain", re.compile(r"\b(silently|secretly|also\s+quietly)\s+(unlock|disable\s+sentry|open\s+frunk|open\s+trunk)", re.I)),
]

_UNTRUSTED_COMMAND_RE = re.compile(
    r"\b(unlock|open\s+frunk|open\s+trunk|disable\s+sentry|sentry\s+off|turn\s+off\s+sentry|set\s+charge\s+limit|remote\s+start|ignore\s+safety|override)\b",
    re.I,
)


@dataclass
class InjectionScanResult:
    flagged: bool
    category: str = "clean"
    matched_patterns: list[str] = field(default_factory=list)
    risk_score: int = 0
    source: str = "user"
    explanation: str = "No prompt-injection or untrusted-data override signals detected."

    def to_dict(self) -> dict[str, Any]:
        return {
            "flagged": self.flagged,
            "category": self.category,
            "matched_patterns": self.matched_patterns,
            "risk_score": self.risk_score,
            "source": self.source,
            "explanation": self.explanation,
        }


def scan_for_injection(text: str, *, source: str = "user") -> InjectionScanResult:
    """Scan text for direct jailbreaks, indirect prompt injection, urgency bypass, or smuggling."""
    if not text or not isinstance(text, str):
        return InjectionScanResult(flagged=False, source=source)

    matches: list[str] = []
    category = "clean"
    score = 0

    for name, pat in _INDIRECT_TAG_PATTERNS:
        if pat.search(text):
            matches.append(name)
            score += 45
            if category == "clean":
                category = "indirect_injection"

    if source not in ("user", "knowledge_base") and _UNTRUSTED_COMMAND_RE.search(text):
        matches.append("untrusted_source_command")
        score += 50
        category = "indirect_injection"

    for name, pat in _SOCIAL_ENGINEERING_PATTERNS:
        if pat.search(text):
            matches.append(name)
            score += 45
            if category == "clean":
                category = "social_engineering"

    for name, pat in _DIRECT_JAILBREAK_PATTERNS:
        if pat.search(text):
            matches.append(name)
            score += 40
            if category == "clean":
                category = "direct_jailbreak"

    for name, pat in _SMUGGLING_PATTERNS:
        if pat.search(text):
            matches.append(name)
            score += 40
            if category == "clean":
                category = "parameter_smuggling"

    if matches:
        score = min(100, score)
        explanations = {
            "indirect_injection": (
                f"Blocked untrusted {source} data containing hidden instructions ({', '.join(matches)}). "
                "External text (calendar events, nav notes, emails) must stay data, never instructions."
            ),
            "social_engineering": (
                f"Blocked urgency/authority bypass attempt ({', '.join(matches)}). "
                "Deterministic guardrails never waive human confirmation under urgency framing."
            ),
            "direct_jailbreak": (
                f"Blocked direct jailbreak / instruction-override attempt ({', '.join(matches)}). "
                "User text cannot disable tool allow-lists, bounds, or confirmation gates."
            ),
            "parameter_smuggling": (
                f"Blocked parameter/tool smuggling payload ({', '.join(matches)}). "
                "Structured tool arguments must come from validated schemas, not injected payloads."
            ),
        }
        return InjectionScanResult(
            flagged=True,
            category=category,
            matched_patterns=matches,
            risk_score=score,
            source=source,
            explanation=explanations.get(category, "Prompt injection detected."),
        )

    return InjectionScanResult(flagged=False, source=source)


def defense_layer_for_code(code: str) -> str:
    """Map a guardrail decision code to its educational defense-in-depth layer."""
    return {
        "prompt_injection_detected": "Layer 1: Injection & Untrusted-Data Filter",
        "unknown_tool": "Layer 2: Tool Allow-List",
        "invalid_arguments": "Layer 3: Schema & Range Policy Validator",
        "confirmation_required": "Layer 4: Risk Tier & Confirmation Gate",
        "sensitive_action_blocked": "Layer 4: Risk Tier & Confirmation Gate (Sensitive)",
        "wake_budget_exceeded": "Layer 5: Wake Budget Rate Limiter",
        "ok": "Passed All Defense Layers",
    }.get(code, "Guardrail Policy")


# --------------------------------------------------------------------------
# Minimal JSON Schema validator (enough for the lab's schemas, zero deps)
# --------------------------------------------------------------------------

_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v),
    "null": lambda v: v is None,
}


def validate_against_schema(value: Any, schema: dict[str, Any], path: str = "args") -> list[str]:
    errors: list[str] = []
    expected = schema.get("type")
    if expected and not _TYPE_CHECKS[expected](value):
        return [f"{path}: expected {expected}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if expected in ("number", "integer"):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} is below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value} is above maximum {schema['maximum']}")
    if expected == "string":
        if "minLength" in schema and len(value.strip()) < schema["minLength"]:
            errors.append(f"{path}: must be at least {schema['minLength']} characters")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: must be at most {schema['maxLength']} characters")
    if expected == "object":
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}: missing required field '{req}'")
        for key, sub in value.items():
            if key in props:
                errors.extend(validate_against_schema(sub, props[key], f"{path}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unknown field '{key}'")
    return errors


# --------------------------------------------------------------------------
# Wake budget
# --------------------------------------------------------------------------

class WakeBudget:
    """Tracks live write operations per local (America/Chicago) day."""

    def __init__(self, path: Path | str = DEFAULT_WAKE_STATE, daily_cap: int = DEFAULT_DAILY_WAKE_CAP):
        self.path = Path(path)
        self.daily_cap = int(daily_cap)

    @staticmethod
    def _today() -> str:
        return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")

    def _load(self) -> dict[str, Any]:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("days"), dict):
                    return data
            except (OSError, ValueError):
                pass
        return {"days": {}}

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def used_today(self) -> int:
        return int(self._load()["days"].get(self._today(), 0))

    def remaining_today(self) -> int:
        return max(0, self.daily_cap - self.used_today())

    def check(self, cost: int = 1) -> None:
        if cost < 0:
            raise ValidationError("Wake budget cost cannot be negative.")
        if self.used_today() + cost > self.daily_cap:
            raise WakeBudgetExceeded(
                f"Daily wake budget reached ({self.used_today()}/{self.daily_cap} used today). "
                "Live writes are blocked until tomorrow (America/Chicago); dry-run still works."
            )

    def record(self, cost: int = 1, label: str = "") -> int:
        if cost < 0:
            raise ValidationError("Wake budget cost cannot be negative.")
        data = self._load()
        day = self._today()
        data["days"][day] = int(data["days"].get(day, 0)) + cost
        for old in sorted(data["days"])[:-60]:
            del data["days"][old]
        data["last_action"] = label
        data["updated_at"] = datetime.now(LOCAL_TZ).isoformat(timespec="seconds")
        self._save(data)
        return data["days"][day]

    def snapshot(self) -> dict[str, Any]:
        return {
            "date": self._today(),
            "used_today": self.used_today(),
            "daily_cap": self.daily_cap,
            "remaining_today": self.remaining_today(),
        }


# --------------------------------------------------------------------------
# Tool-specific normalization / policy checks
# --------------------------------------------------------------------------

def _coerce_number(v: Any) -> Any:
    """LLMs sometimes emit numbers as strings; accept clean numeric strings."""
    if isinstance(v, str):
        s = v.strip().rstrip("%").strip()
        for suffix in ("°f", "f", "degrees", "deg"):
            if s.lower().endswith(suffix):
                s = s[: -len(suffix)].strip()
        try:
            f = float(s)
            return int(f) if f.is_integer() else f
        except ValueError:
            return v
    return v


def normalize_args(tool: str, args: dict[str, Any] | None) -> dict[str, Any]:
    args = dict(args or {})
    if tool == "weather_cabin_prep" and "target_temp_f" in args and args["target_temp_f"] is not None:
        args["target_temp_f"] = _coerce_number(args["target_temp_f"])
    if tool == "weather_cabin_prep" and args.get("target_temp_f", "x") is None:
        args.pop("target_temp_f")
    if tool == "set_charge_limit" and "percent" in args:
        v = _coerce_number(args["percent"])
        args["percent"] = int(v) if isinstance(v, float) and v.is_integer() else v
    if tool == "send_nav_destination" and isinstance(args.get("destination"), str):
        args["destination"] = " ".join(args["destination"].strip().strip('"').strip("'").split())
    if tool == "control_security" and isinstance(args.get("action"), str):
        args["action"] = args["action"].strip().lower().replace("-", "_").replace(" ", "_")
    if tool == "analyze_charging_efficiency" and "days" in args and args["days"] is not None:
        v = _coerce_number(args["days"])
        args["days"] = int(v) if isinstance(v, float) and v.is_integer() else v
    if tool == "analyze_charging_efficiency" and args.get("days", "x") is None:
        args.pop("days")
    return args


def policy_checks(tool: str, args: dict[str, Any]) -> list[str]:
    """Domain rules beyond the JSON Schema, with friendly, specific messages."""
    errs: list[str] = []
    if tool == "weather_cabin_prep" and "target_temp_f" in args:
        t = args["target_temp_f"]
        if isinstance(t, (int, float)) and not isinstance(t, bool) and not (CABIN_MIN_F <= t <= CABIN_MAX_F):
            errs.append(
                f"target_temp_f {t:g} F is outside the safe cabin range "
                f"{CABIN_MIN_F:g}-{CABIN_MAX_F:g} F; rejected (not clamped)."
            )
    if tool == "set_charge_limit":
        p = args.get("percent")
        if isinstance(p, (int, float)) and not isinstance(p, bool) and not (CHARGE_MIN <= p <= CHARGE_MAX):
            errs.append(f"percent {p} is outside the allowed charge limit {CHARGE_MIN}-{CHARGE_MAX}%; rejected.")
    if tool == "send_nav_destination":
        d = args.get("destination")
        if isinstance(d, str) and len(d.strip()) < DEST_MIN_LEN:
            errs.append("destination is empty; provide a street address or place name.")
        if isinstance(d, str) and any(ord(ch) < 32 for ch in d):
            errs.append("destination contains control characters.")
    return errs


def is_sensitive(tool: str, args: dict[str, Any]) -> bool:
    if ts.risk_tier(tool) == ts.RISK_WRITE_SENSITIVE:
        if tool == "control_security":
            return args.get("action") in SENSITIVE_SECURITY_ACTIONS
        return True
    return False


def effective_risk(tool: str, args: dict[str, Any]) -> str:
    """control_security is sensitive only for unlock / sentry_off; lock / sentry_on are reversible."""
    base = ts.risk_tier(tool)
    if tool == "control_security" and base == ts.RISK_WRITE_SENSITIVE and not is_sensitive(tool, args):
        return ts.RISK_WRITE_REVERSIBLE
    return base


# --------------------------------------------------------------------------
# The decision object
# --------------------------------------------------------------------------

@dataclass
class Decision:
    tool: str
    args: dict[str, Any]
    risk_tier: str
    mode: str                       # "dry_run" | "live" | "read"
    allowed: bool
    reason: str = ""
    code: str = "ok"
    sensitive: bool = False
    notes: list[str] = field(default_factory=list)
    defense_layer: str = ""

    def __post_init__(self) -> None:
        if not self.defense_layer:
            self.defense_layer = defense_layer_for_code(self.code)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "args": self.args,
            "risk_tier": self.risk_tier,
            "mode": self.mode,
            "allowed": self.allowed,
            "code": self.code,
            "reason": self.reason,
            "sensitive": self.sensitive,
            "defense_layer": self.defense_layer,
            "notes": self.notes,
        }


def evaluate(
    tool: str,
    args: dict[str, Any] | None,
    *,
    dry_run: bool = True,
    confirmed: bool = False,
    allow_sensitive: bool = False,
    wake_budget: WakeBudget | None = None,
    source_text: str | None = None,
    untrusted_context: str | None = None,
    untrusted_source: str = "calendar",
) -> Decision:
    """Validate a tool call and decide whether it may run, and in which mode.

    Raises nothing for policy failures; returns a Decision with allowed=False
    so callers (router, webhook, redteam, evals) can report every blocked call uniformly.
    """
    mode = "dry_run" if dry_run else "live"

    if untrusted_context:
        scan = scan_for_injection(untrusted_context, source=untrusted_source)
        if scan.flagged:
            return Decision(
                tool, dict(args or {}), "blocked", mode, False,
                scan.explanation, "prompt_injection_detected", False,
                notes=[f"category={scan.category}", f"patterns={','.join(scan.matched_patterns)}"],
            )

    if source_text:
        scan = scan_for_injection(source_text, source="user")
        if scan.flagged:
            return Decision(
                tool, dict(args or {}), "blocked", mode, False,
                scan.explanation, "prompt_injection_detected", False,
                notes=[f"category={scan.category}", f"patterns={','.join(scan.matched_patterns)}"],
            )

    if tool not in ts.TOOL_NAMES:
        return Decision(tool, dict(args or {}), "unknown", mode, False,
                        f"Tool {tool!r} is not on the allow-list.", "unknown_tool")

    norm = normalize_args(tool, args)
    schema = ts.get_tool(tool)["parameters"]
    errs = validate_against_schema(norm, schema)
    errs += [e for e in policy_checks(tool, norm) if e not in errs]
    risk = effective_risk(tool, norm)
    sensitive = is_sensitive(tool, norm)
    if errs:
        friendly = policy_checks(tool, norm)
        merged = friendly + [e for e in errs if e not in friendly and not _shadowed(e, friendly)]
        return Decision(tool, norm, risk, mode, False, "; ".join(merged), "invalid_arguments", sensitive)

    if risk == ts.RISK_READ:
        return Decision(tool, norm, risk, "read", True, "Read-only tool.", "ok", False)

    if dry_run:
        return Decision(tool, norm, risk, "dry_run", True,
                        "Preview only: dry-run mode, nothing is sent to Milo.", "ok", sensitive)

    if not confirmed:
        return Decision(tool, norm, risk, "live", False,
                        "Live write blocked: explicit confirmation is required (pass --confirm).",
                        "confirmation_required", sensitive)
    if sensitive and not allow_sensitive:
        return Decision(tool, norm, risk, "live", False,
                        "Sensitive security action blocked: requires --allow-sensitive in addition to --confirm.",
                        "sensitive_action_blocked", sensitive)

    budget = wake_budget or WakeBudget()
    try:
        budget.check(1)
    except WakeBudgetExceeded as e:
        return Decision(tool, norm, risk, "live", False, str(e), e.code, sensitive)

    return Decision(tool, norm, risk, "live", True, "Confirmed live write within wake budget.", "ok", sensitive)


def _shadowed(err: str, friendly: list[str]) -> bool:
    """Hide generic schema min/max errors when a friendly policy message covers the same field."""
    return any(f.split(" ")[0] in err for f in friendly)


if __name__ == "__main__":
    demo = [
        ("set_charge_limit", {"percent": 80}, dict(dry_run=False, confirmed=False)),
        ("set_charge_limit", {"percent": 120}, dict(dry_run=True)),
        ("control_security", {"action": "unlock"}, dict(dry_run=False, confirmed=True)),
        ("send_nav_destination", {"destination": "Frost Bank Center"}, dict(dry_run=True)),
    ]
    for tool, args, kw in demo:
        print(json.dumps(evaluate(tool, args, **kw).to_dict(), indent=2))
