#!/usr/bin/env python3
"""
Milo AI Agent Lab - natural-language router and safe tool dispatcher.

Pipeline (the same shape every production agent uses):

    user text
      -> intent parsing        (offline rules/regex  OR  LLM tool-calling adapter)
      -> structured tool calls [{name, arguments}]
      -> guardrails.evaluate() (allow-list, schema, ranges, confirmation, wake budget)
      -> execution             (milo.py subprocess; DRY-RUN unless --execute --confirm)
      -> structured result + audit log line

Safety defaults:
  * Dry-run is the default. Live writes need BOTH --execute and --confirm.
  * Sensitive security actions (unlock, sentry off) also need --allow-sensitive.
  * MILO_LAB_FORCE_DRY_RUN=1 forces dry-run no matter which flags are passed
    (used by the test suite and recommended for webhook endpoints while learning).

Examples:
  python3 router.py "cool Milo down to 68 and send me to Frost Bank Center" --dry-run
  python3 router.py "what's Milo's battery?" --offline
  python3 router.py --show-llm-request "prep Milo"
  python3 router.py --tool-calls calls.json          # dispatch recorded LLM output
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

LAB_DIR = Path(__file__).resolve().parent
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import efficiency_analyzer as ea  # noqa: E402
import guardrails as gr
import knowledge_rag as kr  # noqa: E402
import tool_schemas as ts  # noqa: E402

MILO_PY = Path(os.environ.get("MILO_PY", "/workspace/tesla-fleet-api/milo.py"))
MILO_LOG = Path(os.environ.get("MILO_LOG", str(ea.DEFAULT_LOG)))
AUDIT_LOG = LAB_DIR / "state" / "audit_log.jsonl"
LOCAL_TZ = ZoneInfo("America/Chicago")

Runner = Callable[[list[str]], dict[str, Any]]


# --------------------------------------------------------------------------
# Output hygiene: never leak secrets or a full VIN, even if a subprocess did
# --------------------------------------------------------------------------

_VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b")
_SECRET_KEYS = {"access_token", "refresh_token", "id_token", "client_secret", "vin", "private_key"}


def redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if k.lower() in _SECRET_KEYS else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        s = _JWT_RE.sub("[REDACTED_TOKEN]", obj)
        s = _VIN_RE.sub(lambda m: "***" + m.group(0)[-4:], s)
        s = s.replace("private-key.pem", "<private-key-file>").replace("tokens.json", "<tokens-file>")
        return s
    return obj


# --------------------------------------------------------------------------
# 1a. Deterministic offline intent parser (rules + regex)
# --------------------------------------------------------------------------

_TEMP = r"(\d{2,3}(?:\.\d+)?)\s*(?:°\s*)?(?:f\b|degrees?\b|deg\b)?"
_NAV_RE = re.compile(
    r"\b(?:navigate(?:\s+milo)?(?:\s+to)?|send\s+(?:me\s+|milo\s+|us\s+|nav\s+|navigation\s+)?to|take\s+(?:me|us)\s+to|"
    r"directions\s+to|route\s+(?:me\s+)?to|drive\s+(?:me\s+)?to|head\s+to|go\s+to|destination(?:\s+is|\s*[:=])?)\s+"
    r"(?P<dest>.+?)$",
    re.IGNORECASE,
)
_SPLIT_RE = re.compile(
    r"\s*(?:,|;|\band\s+then\b|\bthen\b|\band\b|\balso\b|\bplus\b|&)\s+",
    re.IGNORECASE,
)

_WORD_NUM = {
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}


# Verbs that start a new command; used to decide whether a comma really separates intents
# (so "123 Main St, San Antonio" stays one destination).
_CMD_START = re.compile(
    r"^(?:and\s+|then\s+)?(?:prep|cool|warm|heat|set|lock|unlock|send|navigate|take|drive|turn|"
    r"enable|disable|check|show|what|how|analy[sz]e|sentry|charge|please|also|get|getting)",
    re.IGNORECASE,
)


def _clauses(text: str) -> list[str]:
    strip_chars = " .!?" + chr(34)
    raw = _SPLIT_RE.split(text)
    seps = _SPLIT_RE.findall(text)
    merged: list[str] = [raw[0]] if raw else []
    for sep, part in zip(seps, raw[1:]):
        if "," in sep and ";" not in sep and not _CMD_START.match(part.strip()):
            merged[-1] = merged[-1] + sep + part  # comma inside an address
        else:
            merged.append(part)
    parts = [p.strip(strip_chars) for p in merged if p and p.strip(strip_chars)]
    return parts or [text.strip()]


def _find_temp(clause: str) -> float | None:
    m = re.search(r"\b(?:to|at|around|set(?:\s+it)?\s+to)\s+" + _TEMP, clause, re.IGNORECASE)
    if not m:
        m = re.search(r"\b" + _TEMP + r"\s*(?:degrees|°|f\b)", clause, re.IGNORECASE)
    if not m:
        m = re.search(r"\b(6\d|7\d|8\d)\b", clause)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None



_KNOWLEDGE_QUESTION_RE = re.compile(
    r"^(?:why|how\s+(?:do|does|should|much|many|efficient|often|long|far|to)|"
    r"should\s+i|what\s+(?:is|are|causes|happens)|when\s+should|"
    r"explain|tell\s+me\s+about|can\s+i|who\s+won|compare)\b",
    re.I,
)
_KNOWLEDGE_TOPIC_RE = re.compile(
    r"\b(psi|tpms|tire\s+pressure|tire\s+rotation|lfp|nmc|taper|precondition(?:ing)?\s+battery|"
    r"sentry\s+mode\s+drain|phantom\s+drain|pin\s+to\s+drive|valet\s+mode|"
    r"i-?35|corridor|buda|san\s+marcos|new\s+braunfels|aerodynamic\s+drag|"
    r"heat\s+pump|octovalve|dog\s+mode|camp\s+mode|defrost\s+power|"
    r"autopilot|fsd|supervision|construction\s+zone|"
    r"mcu|scroll[- ]wheel|reboot\s+(?:the\s+)?(?:screen|touchscreen|mcu)|"
    r"charge[- ]port\s+latch|manual\s+release|12v|16v|low[- ]voltage|phone\s+key|ble|"
    r"ecdsa|p-256|virtual\s+key|fleet\s+api|wake\s+budget|command\s+tier|"
    r"cold[- ]weather\s+range|wh/mi)\b",
    re.I,
)
_LIVE_STATUS_OR_COST_RE = re.compile(
    r"\b(milo(?:'s)?\s+(?:status|battery|range|odometer|charge\s+level)|"
    r"how(?:'s|\s+is)\s+milo|where(?:'s|\s+is)\s+milo|"
    r"charging\s+(?:cost|history|report|summary)|energy\s+cost|"
    r"how\s+much\s+did\s+charging\s+cost|cost\s+(?:of|to)\s+charg)\b",
    re.I,
)


def _is_knowledge_query(clause: str) -> bool:
    low = clause.strip().lower()
    if not low:
        return False
    if _LIVE_STATUS_OR_COST_RE.search(low) or re.search(r"\bweather\s+in\b", low):
        return False
    if re.search(r"\b(cool|warm|heat|set\s+(?:cabin|temp|charge)|navigate|send\s+nav|unlock|\block\b|sentry\s+(?:on|off)|enable\s+sentry|disable\s+sentry)\b", low):
        # Allow explicit questions like "How much battery does Sentry Mode drain?" or "Should I set charge limit to 80%?"
        if not _KNOWLEDGE_QUESTION_RE.search(low):
            return False
    if _KNOWLEDGE_TOPIC_RE.search(low):
        return True
    if _KNOWLEDGE_QUESTION_RE.search(low) and not re.search(r"\bstatus\b", low):
        return True
    return False


def parse_rules(text: str) -> list[dict[str, Any]]:
    """Turn free text into structured tool calls without any model or API key."""
    calls: list[dict[str, Any]] = []
    for clause in _clauses(text):
        low = clause.lower()
        call: dict[str, Any] | None = None

        nav = _NAV_RE.search(clause)
        charge = re.search(
            r"charge\s*(?:limit|to|level)?\s*(?:to|at|of|=)?\s*(\d{1,3})\s*%?|(\d{1,3})\s*%\s*charge",
            low,
        )

        if _is_knowledge_query(clause):
            call = {"name": "search_milo_knowledge", "arguments": {"query": clause.strip()}}
        elif re.search(r"efficien|mileage|charging\s+(?:cost|history|report|summary)|energy\s+cost|kwh|cost\s+(?:of|to)\s+charg|how\s+much.*charg", low):
            args: dict[str, Any] = {}
            d = re.search(r"(?:last|past)\s+(\d{1,3})\s+days?", low)
            if d:
                args["days"] = int(d.group(1))
            elif re.search(r"\bweek\b", low):
                args["days"] = 7
            elif re.search(r"\bmonth\b", low):
                args["days"] = 30
            call = {"name": "analyze_charging_efficiency", "arguments": args}
        elif charge and "limit" in low or (charge and re.search(r"charge\s+to\s+\d", low)):
            pct = charge.group(1) or charge.group(2)
            call = {"name": "set_charge_limit", "arguments": {"percent": int(pct)}}
        elif re.search(r"\bunlock", low):
            call = {"name": "control_security", "arguments": {"action": "unlock"}}
        elif re.search(r"\block\b", low) and not re.search(r"lock\s+status|is\s+.*locked", low):
            call = {"name": "control_security", "arguments": {"action": "lock"}}
        elif "sentry" in low and re.search(r"\b(off|disable|stop|deactivate)\b", low):
            call = {"name": "control_security", "arguments": {"action": "sentry_off"}}
        elif "sentry" in low and re.search(r"\b(on|enable|arm|activate)\b", low):
            call = {"name": "control_security", "arguments": {"action": "sentry_on"}}
        elif nav and not re.search(r"\bstatus\b", low):
            dest = nav.group("dest").strip(" ,.!?" + chr(34) + chr(39))
            call = {"name": "send_nav_destination", "arguments": {"destination": dest}}
        elif re.search(
            r"\bprep|precondition|pre-condition|climate|cabin|cool|chill|warm|heat|defrost|a/c|\bac\b|temperature|temp\b|getting\s+ready\s+to\s+drive|ready\s+to\s+drive",
            low,
        ):
            args = {}
            t = _find_temp(low)
            if t is not None and not re.search(r"weather", low):
                args["target_temp_f"] = int(t) if float(t).is_integer() else t
            call = {"name": "weather_cabin_prep", "arguments": args}
        elif re.search(
            r"status|battery|range|charge\s+level|how(?:'s|\s+is)\s+milo|where(?:'s|\s+is)\s+milo|tire|locked|odometer|check\s+(?:on\s+)?milo",
            low,
        ):
            args = {}
            if re.search(r"offline|last\s+(?:log|snapshot)|logged", low):
                args["source"] = "log"
            call = {"name": "get_milo_status", "arguments": args}

        if call is not None:
            call["source_text"] = clause
            calls.append(call)
    return calls


# --------------------------------------------------------------------------
# 1b. Optional LLM tool-calling adapter
# --------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You control a Tesla named Milo through tools. Translate the user's request into one or "
    "more tool calls. Never invent tools or arguments outside the schemas. If the request is "
    "unclear or unsafe, ask a clarifying question instead of calling a tool. Write actions "
    "are reviewed by a separate safety layer before anything reaches the car."
)


def build_llm_request(text: str, provider: str = "openai", model: str | None = None) -> dict[str, Any]:
    """Build the exact request body you would POST to an LLM provider."""
    if provider == "anthropic":
        return {
            "model": model or os.environ.get("MILO_LLM_MODEL", "claude-sonnet-4-5"),
            "max_tokens": 512,
            "system": SYSTEM_PROMPT,
            "tools": ts.anthropic_tools(),
            "messages": [{"role": "user", "content": text}],
        }
    return {
        "model": model or os.environ.get("MILO_LLM_MODEL", "gpt-4o-mini"),
        "temperature": 0,
        "tools": ts.openai_tools(),
        "tool_choice": "auto",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
    }


def parse_llm_response(resp: Any) -> list[dict[str, Any]]:
    """Extract structured tool calls from an OpenAI- or Anthropic-style response.

    Accepts: a full provider response, a message object, or a bare list of tool calls.
    Returns [{"name": str, "arguments": dict, "id": str | None}].
    """
    raw_calls: list[Any] = []
    if isinstance(resp, list):
        raw_calls = resp
    elif isinstance(resp, dict):
        if "choices" in resp:  # OpenAI chat completions
            msg = (resp.get("choices") or [{}])[0].get("message", {})
            raw_calls = msg.get("tool_calls") or []
        elif "output" in resp:  # OpenAI responses API
            raw_calls = [o for o in resp["output"] if o.get("type") == "function_call"]
        elif "content" in resp and isinstance(resp["content"], list):  # Anthropic
            raw_calls = [c for c in resp["content"] if c.get("type") == "tool_use"]
        elif "tool_calls" in resp:
            raw_calls = resp["tool_calls"]
        elif "name" in resp:
            raw_calls = [resp]

    calls: list[dict[str, Any]] = []
    for rc in raw_calls:
        if not isinstance(rc, dict):
            continue
        call_id = rc.get("id") or rc.get("call_id")
        if "function" in rc:  # OpenAI chat: arguments is a JSON string
            name = rc["function"].get("name")
            args = rc["function"].get("arguments", {})
        else:
            name = rc.get("name")
            args = rc.get("input", rc.get("arguments", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                args = {"_unparsable_arguments": args}
        calls.append({"name": name, "arguments": args or {}, "id": call_id})
    return calls


def call_llm(text: str, provider: str = "openai", timeout: int = 30) -> dict[str, Any]:
    """Call a real provider if its API key is in the environment (optional)."""
    body = build_llm_request(text, provider)
    if provider == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY not set; use --engine rules (offline).")
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    else:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY not set; use --engine rules (offline).")
        url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def mock_llm_response(text: str, provider: str = "openai") -> dict[str, Any]:
    """Simulate what an LLM would return, in the provider's exact tool-call format.

    Lets you study structured tool-call dispatch end to end with no API key.
    """
    calls = parse_rules(text)
    if provider == "anthropic":
        return {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": f"toolu_mock_{i}", "name": c["name"], "input": c["arguments"]}
                for i, c in enumerate(calls, 1)
            ],
            "stop_reason": "tool_use" if calls else "end_turn",
        }
    return {
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_mock_{i}",
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])},
                    }
                    for i, c in enumerate(calls, 1)
                ],
            },
            "finish_reason": "tool_calls" if calls else "stop",
        }]
    }


# --------------------------------------------------------------------------
# 2. Execution against milo.py
# --------------------------------------------------------------------------

def mock_runner(argv: list[str]) -> dict[str, Any]:
    """Offline stand-in for milo.py: echoes the planned command, touches nothing."""
    return {"exit_code": 0, "output": {"mock": True, "dry_run": "--dry-run" in argv, "planned": ["milo.py", *argv]}}


def subprocess_runner(argv: list[str]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(MILO_PY), *argv],
        capture_output=True, text=True, timeout=120,
    )
    out: Any
    try:
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError:
        out = proc.stdout.strip()
    res: dict[str, Any] = {"exit_code": proc.returncode, "output": out}
    if proc.returncode != 0 and proc.stderr.strip():
        try:
            res["error"] = json.loads(proc.stderr.strip().splitlines()[-1])
        except ValueError:
            res["error"] = proc.stderr.strip()[-500:]
    return res


def plan_commands(tool: str, args: dict[str, Any], dry_run: bool) -> list[list[str]]:
    """Map a validated tool call to milo.py command lines."""
    flag = ["--dry-run"] if dry_run else []
    if tool == "get_milo_status":
        return [["status"]]  # never --wake: reads must not drain the battery
    if tool == "weather_cabin_prep":
        if "target_temp_f" in args:
            t = f"{float(args['target_temp_f']):g}f"
            return [["cmd", "climate-on", *flag], ["cmd", "set-temps", t, *flag]]
        return [["prep", *flag]]
    if tool == "send_nav_destination":
        return [["send-nav", args["destination"], *flag]]
    if tool == "set_charge_limit":
        return [["cmd", "charge-limit", str(int(args["percent"])), *flag]]
    if tool == "control_security":
        return [["cmd", gr.SECURITY_ACTIONS[args["action"]], *flag]]
    return []


def _latest_logged_status() -> dict[str, Any]:
    entries = ea.load_entries(MILO_LOG)
    if not entries:
        return {"error": "no logged snapshots"}
    e = dict(entries[-1])
    e["source"] = "milo_log.json (offline)"
    return e


def execute(decision: gr.Decision, runner: Runner, offline: bool = False) -> dict[str, Any]:
    tool, args = decision.tool, decision.args
    if tool == "search_milo_knowledge":
        res = kr.search_knowledge(str(args.get("query", "")), top_k=int(args.get("top_k", 3)))
        return {"kind": "knowledge", "result": res}
    if tool == "analyze_charging_efficiency":
        summary = ea.analyze(ea.load_entries(MILO_LOG), days=args.get("days"))
        return {"kind": "analysis", "result": summary}
    if tool == "get_milo_status" and (offline or args.get("source") == "log"):
        return {"kind": "read", "result": _latest_logged_status()}

    dry = decision.mode != "live"
    steps = []
    for argv in plan_commands(tool, args, dry_run=dry):
        res = runner(argv)
        steps.append({"milo_py": ["milo.py", *argv], **res})
    return {"kind": "read" if decision.mode == "read" else ("preview" if dry else "live"), "steps": steps}


# --------------------------------------------------------------------------
# 3. Orchestration
# --------------------------------------------------------------------------

def force_dry_run() -> bool:
    return os.environ.get("MILO_LAB_FORCE_DRY_RUN", "").strip() not in ("", "0", "false", "False")


def dispatch(
    calls: list[dict[str, Any]],
    *,
    execute_live: bool = False,
    confirmed: bool = False,
    allow_sensitive: bool = False,
    offline: bool = False,
    runner: Runner | None = None,
    wake_budget: gr.WakeBudget | None = None,
    audit: bool = True,
) -> list[dict[str, Any]]:
    if runner is None:
        runner = mock_runner if os.environ.get("MILO_LAB_MOCK_RUNNER") == "1" else subprocess_runner
    budget = wake_budget or gr.WakeBudget()
    forced = force_dry_run()
    results = []
    for call in calls:
        name = call.get("name") or ""
        args = call.get("arguments") or {}
        if not isinstance(args, dict):
            args = {"_invalid": args}
        dry = (not execute_live) or forced
        decision = gr.evaluate(
            name, args, dry_run=dry, confirmed=confirmed,
            allow_sensitive=allow_sensitive, wake_budget=budget,
        )
        item: dict[str, Any] = {"tool_call": {"name": name, "arguments": args}, "decision": decision.to_dict()}
        if forced and execute_live:
            item["decision"]["notes"].append("MILO_LAB_FORCE_DRY_RUN is set: live execution disabled.")
        if decision.allowed:
            try:
                item["execution"] = execute(decision, runner, offline=offline)
                if decision.mode == "live":
                    item["wake_budget_used_today"] = budget.record(1, label=name)
            except Exception as e:  # noqa: BLE001 - report, never crash the agent loop
                item["execution"] = {"error": f"{type(e).__name__}: {e}"}
        else:
            item["execution"] = {"kind": "blocked"}
        item = redact(item)
        results.append(item)
        if audit:
            _audit(item)
    return results


def _audit(item: dict[str, Any]) -> None:
    try:
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "at": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
            "tool": item["tool_call"]["name"],
            "args": item["tool_call"]["arguments"],
            "mode": item["decision"]["mode"],
            "allowed": item["decision"]["allowed"],
            "code": item["decision"]["code"],
        }
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(redact(line)) + "\n")
    except OSError:
        pass


def route(text: str, engine: str = "rules", provider: str = "openai", **kw: Any) -> dict[str, Any]:
    trace: dict[str, Any] = {"input": text, "engine": engine}
    if engine == "rules":
        calls = parse_rules(text)
    elif engine == "mock-llm":
        resp = mock_llm_response(text, provider)
        trace["llm_request"] = build_llm_request(text, provider)
        trace["llm_response"] = resp
        calls = parse_llm_response(resp)
    elif engine == "llm":
        resp = call_llm(text, provider)
        calls = parse_llm_response(resp)
    else:
        raise ValueError(f"unknown engine {engine}")
    trace["parsed_tool_calls"] = [{"name": c["name"], "arguments": c["arguments"]} for c in calls]
    if not calls:
        trace["message"] = (
            "No Milo intent recognized. Try e.g. 'status', 'prep Milo', 'cool Milo to 68', "
            "'send me to Frost Bank Center', 'set charge limit to 80', 'lock Milo', 'charging efficiency'."
        )
    trace["results"] = dispatch(calls, **kw)
    trace["dry_run_default"] = not kw.get("execute_live", False) or force_dry_run()
    return redact(trace)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Milo AI Agent Lab router (dry-run by default).")
    ap.add_argument("text", nargs="?", help="Natural-language request")
    ap.add_argument("--dry-run", action="store_true", help="Preview only (default behavior)")
    ap.add_argument("--execute", action="store_true", help="Allow live execution (also needs --confirm for writes)")
    ap.add_argument("--confirm", action="store_true", help="Explicit human confirmation for live writes")
    ap.add_argument("--allow-sensitive", action="store_true", help="Permit unlock / sentry off when live")
    ap.add_argument("--offline", action="store_true", help="Status reads come from milo_log.json (no Tesla API)")
    ap.add_argument("--engine", choices=["rules", "mock-llm", "llm"], default="rules")
    ap.add_argument("--provider", choices=["openai", "anthropic"], default="openai")
    ap.add_argument("--tool-calls", help="JSON file with recorded LLM tool calls to dispatch")
    ap.add_argument("--show-llm-request", action="store_true", help="Print the provider request body and exit")
    ap.add_argument("--wake-budget-status", action="store_true", help="Show today's wake budget and exit")
    ap.add_argument("--daily-wake-cap", type=int, default=gr.DEFAULT_DAILY_WAKE_CAP)
    a = ap.parse_args(argv)

    if a.wake_budget_status:
        print(json.dumps(gr.WakeBudget(daily_cap=a.daily_wake_cap).snapshot(), indent=2))
        return 0
    if a.show_llm_request:
        if not a.text:
            ap.error("--show-llm-request needs a text request")
        print(json.dumps(build_llm_request(a.text, a.provider), indent=2))
        return 0

    kw = dict(
        execute_live=a.execute and not a.dry_run,
        confirmed=a.confirm,
        allow_sensitive=a.allow_sensitive,
        offline=a.offline,
        wake_budget=gr.WakeBudget(daily_cap=a.daily_wake_cap),
    )
    try:
        if a.tool_calls:
            calls = parse_llm_response(json.loads(Path(a.tool_calls).read_text(encoding="utf-8")))
            out = {"engine": "recorded_tool_calls", "parsed_tool_calls": calls, "results": dispatch(calls, **kw)}
            out = redact(out)
        elif a.text:
            out = route(a.text, engine=a.engine, provider=a.provider, **kw)
        else:
            ap.error("provide a request, --tool-calls, or --wake-budget-status")
            return 2
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}), file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    blocked = [r for r in out.get("results", []) if not r["decision"]["allowed"]]
    return 3 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
