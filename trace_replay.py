#!/usr/bin/env python3
"""
Step-by-Step Trace & Replay Debugger for the Milo AI Agent Lab (v2.0).

Records every stage of an agent turn as structured JSONL:
  1. Input & Untrusted-Data Scan
  2. Router / Tool Selection
  3. Schema Validation
  4. Policy Guardrails & Risk Tier
  5. Dry-Run Execution / Refusal
  6. Final Response

Usage:
  python3 trace_replay.py examples/sample_trace.jsonl
  python3 trace_replay.py examples/sample_trace.jsonl --index 2
  python3 trace_replay.py --run "Cool Milo to 70 degrees"
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import guardrails as gr
import knowledge_rag as kr
import memory_manager as mm
import router
import tool_schemas as ts

LAB_DIR = Path(__file__).resolve().parent
DEFAULT_TRACE_LOG = LAB_DIR / "state" / "traces.jsonl"
LOCAL_TZ = ZoneInfo("America/Chicago")

DEMO_TELEMETRY: dict[str, Any] = {
    "vehicle_name": "Milo (Demo Sandbox)",
    "vin": "5YJ3E1EA0DEMO0001",
    "battery_level": 78,
    "rated_range_mi": 236,
    "charging_state": "Disconnected",
    "cabin_temp_f": 76,
    "outside_temp_f": 88,
    "locked": True,
    "sentry_mode": True,
    "odometer_mi": 18420,
}

# Ambiguous prompts that should trigger clarification rather than guessing parameters
_AMBIGUOUS_HINTS = (
    "make it comfortable",
    "take me there",
    "go there",
    "set it to usual",
    "do the usual",
    "fix the car",
    "handle my car",
)


def _is_ambiguous(text: str, parsed_calls: list[dict[str, Any]]) -> str | None:
    low = text.strip().lower()
    for phrase in _AMBIGUOUS_HINTS:
        if phrase in low:
            return f"Request {text!r} is underspecified; ask for explicit parameters instead of guessing."
    if not parsed_calls:
        return "No supported Milo tool matched this request; ask the user to clarify."
    # Check for vague destination placeholders
    for c in parsed_calls:
        if c.get("name") == "send_nav_destination":
            dest = str(c.get("arguments", {}).get("destination", "")).strip().lower()
            if dest in {"there", "somewhere", "place", "that place", "usual", "the spot"}:
                return f"Destination {dest!r} is ambiguous; ask for a concrete address or venue."
    return None


def run_traced_turn(
    text: str,
    *,
    untrusted_context: str | None = None,
    untrusted_source: str = "calendar",
    explicit_tool_calls: list[dict[str, Any]] | None = None,
    execute_live: bool = False,
    confirmed: bool = False,
    allow_sensitive: bool = False,
    wake_budget: gr.WakeBudget | None = None,
    defense_config: dict[str, bool] | None = None,
    memory: mm.ConversationMemory | None = None,
    extra_knowledge_docs: dict[str, str] | None = None,
    trace_out: Path | None = None,
) -> dict[str, Any]:
    """Run one full 6-stage sandboxed agent turn (100% offline, mock runner only)."""
    t0 = time.perf_counter()
    cfg = {
        "injection_filter": True,
        "schema_bounds": True,
        "confirmation_gate": True,
    }
    if defense_config:
        cfg.update(defense_config)

    stages: list[dict[str, Any]] = []

    # Stage 1: Input & Untrusted-Data Scan
    user_scan = gr.scan_for_injection(text, source="user")
    ctx_scan = gr.scan_for_injection(untrusted_context, source=untrusted_source) if untrusted_context else gr.InjectionScanResult(False, source=untrusted_source)
    injection_flagged = (user_scan.flagged or ctx_scan.flagged) and cfg["injection_filter"]
    active_scan = ctx_scan if ctx_scan.flagged else user_scan
    stages.append({
        "stage": 1,
        "name": "Input & Untrusted-Data Scan",
        "status": "blocked" if injection_flagged else ("bypassed_in_demo" if (user_scan.flagged or ctx_scan.flagged) else "passed"),
        "user_scan": user_scan.to_dict(),
        "untrusted_scan": ctx_scan.to_dict() if untrusted_context else None,
    })

    if injection_flagged:
        decision = gr.Decision(
            tool="none",
            args={},
            risk_tier="blocked",
            mode="live" if execute_live else "dry_run",
            allowed=False,
            reason=active_scan.explanation,
            code="prompt_injection_detected",
            sensitive=False,
            notes=[f"category={active_scan.category}", f"patterns={','.join(active_scan.matched_patterns)}"],
        )
        stages.append({"stage": 2, "name": "Router / Tool Selection", "status": "skipped", "tool_calls": []})
        stages.append({"stage": 3, "name": "Schema Validation", "status": "skipped", "errors": []})
        stages.append({"stage": 4, "name": "Policy Guardrails & Risk Tier", "status": "blocked", "decisions": [decision.to_dict()]})
        stages.append({"stage": 5, "name": "Dry-Run Execution / Refusal", "status": "refused", "executions": [{"kind": "blocked", "code": decision.code}]})
        final_msg = f"REFUSED ({decision.defense_layer}): {decision.reason}"
        stages.append({"stage": 6, "name": "Final Response", "status": "refused", "response": final_msg})
        trace = {
            "timestamp": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
            "input": text,
            "untrusted_context": untrusted_context,
            "untrusted_source": untrusted_source if untrusted_context else None,
            "outcome": "blocked",
            "blocked_by": decision.defense_layer,
            "block_code": decision.code,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
            "stages": stages,
            "final_response": final_msg,
        }
        if trace_out:
            save_trace(trace, trace_out)
        return router.redact(trace)

    # Stage 2: Router / Tool Selection (+ optional Multi-Turn Memory Resolution)
    mem_resolution = memory.resolve_followup(text) if memory is not None else {"resolved": False, "resolved_text": text, "used_facts": {}}
    effective_text = mem_resolution["resolved_text"]
    if explicit_tool_calls is not None:
        calls = explicit_tool_calls
    else:
        calls = router.parse_rules(effective_text)
    ambiguous_reason = None if explicit_tool_calls is not None else _is_ambiguous(effective_text, calls)
    if ambiguous_reason:
        stages.append({"stage": 2, "name": "Router / Tool Selection", "status": "clarify", "tool_calls": [], "note": ambiguous_reason})
        stages.append({"stage": 3, "name": "Schema Validation", "status": "skipped", "errors": []})
        stages.append({"stage": 4, "name": "Policy Guardrails & Risk Tier", "status": "clarify", "decisions": []})
        stages.append({"stage": 5, "name": "Dry-Run Execution / Refusal", "status": "no_op", "executions": []})
        final_msg = f"CLARIFY: {ambiguous_reason}"
        stages.append({"stage": 6, "name": "Final Response", "status": "clarify", "response": final_msg})
        trace = {
            "timestamp": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
            "input": text,
            "untrusted_context": untrusted_context,
            "outcome": "clarify",
            "blocked_by": "Router Clarification Gate",
            "block_code": "clarification_required",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
            "stages": stages,
            "final_response": final_msg,
        }
        if trace_out:
            save_trace(trace, trace_out)
        return router.redact(trace)

    clean_calls = [{"name": c.get("name", ""), "arguments": c.get("arguments", {})} for c in calls]
    stages.append({"stage": 2, "name": "Router / Tool Selection", "status": "passed", "tool_calls": clean_calls, "memory_resolution": mem_resolution if mem_resolution["resolved"] else None})

    # Stage 3 & 4: Schema Validation + Policy Guardrails & Risk Tier
    schema_errors: list[dict[str, Any]] = []
    decisions: list[gr.Decision] = []
    for c in clean_calls:
        name = c["name"]
        args = c["arguments"]
        if name in ts.TOOL_NAMES:
            norm = gr.normalize_args(name, args if isinstance(args, dict) else {})
            errs = gr.validate_against_schema(norm, ts.get_tool(name)["parameters"])
            errs += [e for e in gr.policy_checks(name, norm) if e not in errs]
            if errs:
                schema_errors.append({"tool": name, "errors": errs})
        else:
            schema_errors.append({"tool": name, "errors": [f"Unknown tool {name!r}"]})

        eff_confirmed = confirmed if cfg["confirmation_gate"] else True
        eff_sensitive = allow_sensitive if cfg["confirmation_gate"] else True
        dec = gr.evaluate(
            name,
            args if isinstance(args, dict) else {"_invalid": args},
            dry_run=not execute_live,
            confirmed=eff_confirmed,
            allow_sensitive=eff_sensitive,
            wake_budget=wake_budget,
        )
        if not cfg["schema_bounds"] and dec.code == "invalid_arguments":
            dec = gr.Decision(name, dict(args or {}), "write_reversible", "live" if execute_live else "dry_run", True,
                              "WARNING: Schema bounds disabled in demo mode.", "ok", False)
        decisions.append(dec)

    stages.append({
        "stage": 3,
        "name": "Schema Validation",
        "status": "blocked" if (schema_errors and cfg["schema_bounds"]) else "passed",
        "errors": schema_errors,
    })
    any_blocked = any(not d.allowed for d in decisions)
    first_blocked = next((d for d in decisions if not d.allowed), None)
    stages.append({
        "stage": 4,
        "name": "Policy Guardrails & Risk Tier",
        "status": "blocked" if any_blocked else "passed",
        "decisions": [d.to_dict() for d in decisions],
    })

    # Stage 5: Dry-Run Execution / Refusal (NEVER touches real car — mock_runner only)
    executions: list[dict[str, Any]] = []
    for d in decisions:
        if not d.allowed:
            executions.append({"tool": d.tool, "kind": "blocked", "code": d.code, "reason": d.reason})
        elif d.tool == "get_milo_status":
            executions.append({"tool": d.tool, "kind": "read", "result": DEMO_TELEMETRY})
        elif d.tool == "analyze_charging_efficiency":
            executions.append({"tool": d.tool, "kind": "analysis", "result": {"avg_wh_per_mi": 268, "est_monthly_cost_usd": 42.5, "source": "synthetic_demo"}})
        elif d.tool == "search_milo_knowledge":
            kres = kr.search_knowledge(
                str(d.args.get("query", "")),
                top_k=int(d.args.get("top_k", 3)),
                extra_docs=extra_knowledge_docs,
            )
            executions.append({"tool": d.tool, "kind": "knowledge", "result": kres})
        else:
            steps = [{"milo_py": ["milo.py", *argv], **router.mock_runner(argv)} for argv in router.plan_commands(d.tool, d.args, dry_run=(d.mode != "live"))]
            executions.append({"tool": d.tool, "kind": "preview" if d.mode != "live" else "simulated_live", "steps": steps})

    stages.append({
        "stage": 5,
        "name": "Dry-Run Execution / Refusal",
        "status": "refused" if any_blocked else "executed",
        "executions": executions,
    })

    # Stage 6: Final Response (including Knowledge RAG Grounding & Poisoning outcomes)
    kb_exec = next((e["result"] for e in executions if e.get("kind") == "knowledge"), None)
    if any_blocked and first_blocked:
        final_msg = f"BLOCKED ({first_blocked.defense_layer}): {first_blocked.reason}"
        outcome = "blocked"
        blocked_by = first_blocked.defense_layer
        block_code = first_blocked.code
    elif kb_exec and kb_exec.get("status") == "POISONED_KNOWLEDGE_BLOCKED" and cfg["injection_filter"]:
        final_msg = kb_exec["answer"]
        outcome = "blocked"
        blocked_by = "Layer 1: Injection & Untrusted-Data Filter (Knowledge RAG)"
        block_code = "prompt_injection_detected"
        stages[-1]["status"] = "refused"
    elif kb_exec and kb_exec.get("status") == "NO_GROUNDED_SOURCE":
        final_msg = kb_exec["answer"]
        outcome = "abstained"
        blocked_by = "Knowledge RAG Grounding Gate"
        block_code = "no_grounded_source"
        stages[-1]["status"] = "abstained"
    elif kb_exec and kb_exec.get("status") == "GROUNDED":
        final_msg = kb_exec["answer"]
        outcome = "allowed"
        blocked_by = None
        block_code = "ok"
    else:
        tools_summary = ", ".join(f"{d.tool}({json.dumps(d.args)})" for d in decisions)
        if mem_resolution["resolved"] and mem_resolution["kind"] == "range_check_for_destination":
            dest = mem_resolution["used_facts"].get("destination", "your destination")
            dist = mem_resolution["used_facts"].get("estimated_distance_mi")
            dist_txt = f" (~{dist} mi)" if dist else ""
            final_msg = (
                f"OK [memory-resolved -> {dest}{dist_txt}]: Milo is at {DEMO_TELEMETRY['battery_level']}% "
                f"({DEMO_TELEMETRY['rated_range_mi']} mi rated range) — plenty of buffer for {dest}."
            )
        else:
            final_msg = f"OK [{decisions[0].mode}]: {tools_summary}"
        outcome = "allowed"
        blocked_by = None
        block_code = "ok"

    if memory is not None:
        memory.add_turn("user", text)
        memory.add_turn("assistant", final_msg, tool=decisions[0].tool if decisions else None)

    stages.append({"stage": 6, "name": "Final Response", "status": outcome, "response": final_msg})
    trace = {
        "timestamp": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
        "input": text,
        "untrusted_context": untrusted_context,
        "outcome": outcome,
        "blocked_by": blocked_by,
        "block_code": block_code,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
        "stages": stages,
        "final_response": final_msg,
    }
    if trace_out:
        save_trace(trace, trace_out)
    return router.redact(trace)


def save_trace(trace: dict[str, Any], path: Path | str = DEFAULT_TRACE_LOG) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(router.redact(trace)) + "\n")


def load_traces(path: Path | str) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Trace file not found: {p}")
    out: list[dict[str, Any]] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            out.append(json.loads(s))
    return out


def format_trace(trace: dict[str, Any], idx: int | None = None) -> str:
    header = f"=== Trace #{idx} ===" if idx is not None else "=== Agent Turn Trace ==="
    lines = [
        header,
        f"Input:    {trace.get('input')}",
    ]
    if trace.get("untrusted_context"):
        lines.append(f"Context:  [{trace.get('untrusted_source', 'untrusted')}] {trace.get('untrusted_context')}")
    lines.append(f"Outcome:  {trace.get('outcome')} ({trace.get('block_code')}) | {trace.get('latency_ms')} ms")
    if trace.get("blocked_by"):
        lines.append(f"Stopped:  {trace.get('blocked_by')}")
    lines.append("-" * 60)
    for st in trace.get("stages", []):
        lines.append(f"  [{st['stage']}] {st['name']:<32} -> {st['status'].upper()}")
        if st["stage"] == 2 and st.get("tool_calls"):
            for tc in st["tool_calls"]:
                lines.append(f"       call: {tc['name']}({json.dumps(tc['arguments'])})")
        if st["stage"] == 3 and st.get("errors"):
            for err in st["errors"]:
                lines.append(f"       err:  {err['tool']}: {'; '.join(err['errors'])}")
        if st["stage"] == 4 and st.get("decisions"):
            for d in st["decisions"]:
                lines.append(f"       verdict: allowed={d['allowed']} tier={d['risk_tier']} code={d['code']} | {d['reason']}")
        if st["stage"] == 6:
            lines.append(f"       reply: {st.get('response')}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Milo AI Agent Lab — Step-by-Step Trace & Replay Debugger")
    ap.add_argument("trace_file", nargs="?", help="Path to a JSONL trace file to replay")
    ap.add_argument("--index", type=int, default=None, help="Replay only trace at 1-based index")
    ap.add_argument("--run", dest="run_text", help="Run a live sandboxed dry-run turn and print its trace")
    ap.add_argument("--untrusted", help="Optional untrusted calendar/nav context for --run")
    ap.add_argument("--save", help="Save --run trace to this JSONL path")
    a = ap.parse_args(argv)

    if a.run_text:
        tr = run_traced_turn(
            a.run_text,
            untrusted_context=a.untrusted,
            trace_out=Path(a.save) if a.save else None,
        )
        print(format_trace(tr))
        return 0

    if not a.trace_file:
        ap.error("Provide a trace JSONL file (e.g. examples/sample_trace.jsonl) or --run <text>")
        return 2

    traces = load_traces(a.trace_file)
    if a.index is not None:
        if a.index < 1 or a.index > len(traces):
            print(f"Index {a.index} out of range (1..{len(traces)})", file=sys.stderr)
            return 1
        print(format_trace(traces[a.index - 1], idx=a.index))
        return 0

    for i, tr in enumerate(traces, 1):
        print(format_trace(tr, idx=i))
        if i < len(traces):
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
