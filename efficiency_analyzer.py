#!/usr/bin/env python3
"""
Charging & mileage efficiency analyzer for Milo.

Reads the snapshot log written by `milo.py log` (default
/workspace/tesla-fleet-api/milo_log.json) and produces a JSON or Markdown summary:

* odometer progress (miles driven across the logged window)
* kWh added per charging session (peak `charge_energy_added` per session, so
  repeated snapshots of the same session are not double counted)
* estimated cost at home ($0.14/kWh) vs Supercharger ($0.36/kWh)
* tire-pressure (TPMS) health alerts
* projected monthly driving cost

Usage:
    python3 efficiency_analyzer.py                 # Markdown from the real log
    python3 efficiency_analyzer.py --json          # JSON
    python3 efficiency_analyzer.py --log other.json --days 30
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_LOG = Path("/workspace/tesla-fleet-api/milo_log.json")
LOCAL_TZ = ZoneInfo("America/Chicago")

HOME_RATE = 0.14
SUPERCHARGER_RATE = 0.36

# Tesla's recommended cold tire pressure for most Model 3/Y trims is ~42 psi.
TPMS_TARGET_PSI = 42.0
TPMS_LOW_PSI = 38.0
TPMS_CRITICAL_PSI = 30.0
TPMS_IMBALANCE_PSI = 3.0

# Fallback consumption when the log has no rated-miles-added data.
DEFAULT_KWH_PER_MILE = 0.25


def load_entries(path: Path | str = DEFAULT_LOG) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Log file not found: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        entries = data.get("entries", [])
    elif isinstance(data, list):
        entries = data
    else:
        entries = []
    entries = [e for e in entries if isinstance(e, dict)]
    entries.sort(key=lambda e: e.get("timestamp") or 0)
    return entries


def _local(ts: float | int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(LOCAL_TZ).strftime("%Y-%m-%d %I:%M %p %Z")


def _is_supercharger(e: dict[str, Any]) -> bool:
    if e.get("fast_charger_present") is True:
        return True
    return str(e.get("charger_type", "")).lower().startswith("super")


def _is_charging(e: dict[str, Any]) -> bool:
    return str(e.get("charging_state", "")).lower() in {"charging", "starting"}


def detect_sessions(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group snapshots into charging sessions.

    A session is a run of consecutive snapshots with charging_state == Charging.
    `charge_energy_added` resets between sessions, so the peak value inside a
    session is the energy that session delivered.
    """
    sessions: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []

    def close(run: list[dict[str, Any]]) -> None:
        if not run:
            return
        peak = max(run, key=lambda e: e.get("charge_energy_added") or 0.0)
        kwh = float(peak.get("charge_energy_added") or 0.0)
        if kwh <= 0:
            return
        sc = any(_is_supercharger(e) for e in run)
        miles = max((e.get("charge_miles_added_rated") or 0.0) for e in run)
        sessions.append({
            "start": _local(run[0].get("timestamp")),
            "end": _local(run[-1].get("timestamp")),
            "snapshots": len(run),
            "charger_type": "Supercharger" if sc else "Home/L2",
            "kwh_added": round(kwh, 2),
            "rated_miles_added": round(float(miles), 1),
            "rate_per_kwh_usd": SUPERCHARGER_RATE if sc else HOME_RATE,
            "cost_usd": round(kwh * (SUPERCHARGER_RATE if sc else HOME_RATE), 2),
            "in_progress": _is_charging(run[-1]) and run[-1] is entries[-1],
        })

    for e in entries:
        if _is_charging(e):
            current.append(e)
        else:
            close(current)
            current = []
    close(current)
    return sessions


def tpms_health(entries: list[dict[str, Any]]) -> dict[str, Any]:
    latest = None
    at = None
    for e in reversed(entries):
        t = e.get("tpms_psi")
        if isinstance(t, dict) and any(v is not None for v in t.values()):
            latest = {k: t.get(k) for k in ("fl", "fr", "rl", "rr")}
            at = e.get("timestamp_local") or _local(e.get("timestamp"))
            break
    if latest is None:
        return {"available": False, "alerts": [], "status": "unknown"}

    alerts: list[str] = []
    names = {"fl": "front-left", "fr": "front-right", "rl": "rear-left", "rr": "rear-right"}
    vals = {k: v for k, v in latest.items() if isinstance(v, (int, float))}
    for k, v in vals.items():
        if v <= TPMS_CRITICAL_PSI:
            alerts.append(f"{names[k]} tire critically low at {v} psi (target ~{TPMS_TARGET_PSI:g}).")
        elif v < TPMS_LOW_PSI:
            alerts.append(f"{names[k]} tire low at {v} psi (target ~{TPMS_TARGET_PSI:g}); top off soon.")
    if len(vals) >= 2:
        spread = max(vals.values()) - min(vals.values())
        if spread >= TPMS_IMBALANCE_PSI:
            alerts.append(f"Tire pressures differ by {spread:.1f} psi across wheels; check for a slow leak.")
    status = "ok"
    if any("critically" in a for a in alerts):
        status = "critical"
    elif alerts:
        status = "attention"
    return {
        "available": True,
        "measured_at": at,
        "psi": latest,
        "target_psi": TPMS_TARGET_PSI,
        "status": status,
        "alerts": alerts,
    }


def analyze(entries: list[dict[str, Any]], days: int | None = None) -> dict[str, Any]:
    if days is not None and entries:
        newest = entries[-1].get("timestamp") or 0
        cutoff = newest - days * 86400
        entries = [e for e in entries if (e.get("timestamp") or 0) >= cutoff]

    if not entries:
        return {"vehicle": "Milo", "entries": 0, "note": "No log entries to analyze."}

    odos = [e["odometer"] for e in entries if isinstance(e.get("odometer"), (int, float))]
    first_ts = entries[0].get("timestamp")
    last_ts = entries[-1].get("timestamp")
    span_days = round(((last_ts or 0) - (first_ts or 0)) / 86400, 2) if first_ts and last_ts else 0.0
    odo_start = odos[0] if odos else None
    odo_end = odos[-1] if odos else None
    miles_driven = round(odo_end - odo_start, 1) if len(odos) >= 2 else 0.0

    sessions = detect_sessions(entries)
    kwh_total = round(sum(s["kwh_added"] for s in sessions), 2)
    kwh_home = round(sum(s["kwh_added"] for s in sessions if s["charger_type"] == "Home/L2"), 2)
    kwh_sc = round(sum(s["kwh_added"] for s in sessions if s["charger_type"] == "Supercharger"), 2)
    actual_cost = round(sum(s["cost_usd"] for s in sessions), 2)
    rated_miles_added = round(sum(s["rated_miles_added"] for s in sessions), 1)

    kwh_per_mile = DEFAULT_KWH_PER_MILE
    efficiency_source = "default_assumption"
    if rated_miles_added > 0 and kwh_total > 0:
        kwh_per_mile = round(kwh_total / rated_miles_added, 3)
        efficiency_source = "rated_miles_added_in_log"

    projection_basis = None
    miles_per_day = None
    if span_days >= 1 and miles_driven > 0:
        miles_per_day = miles_driven / span_days
        projection_basis = "odometer_miles_per_day"
    elif span_days >= 1 and rated_miles_added > 0:
        miles_per_day = rated_miles_added / max(span_days, 1)
        projection_basis = "rated_miles_added_per_day"

    home_share = (kwh_home / kwh_total) if kwh_total > 0 else 1.0
    blended_rate = home_share * HOME_RATE + (1 - home_share) * SUPERCHARGER_RATE

    proj: dict[str, Any]
    if miles_per_day is not None:
        monthly_miles = miles_per_day * 30
        monthly_kwh = monthly_miles * kwh_per_mile
        proj = {
            "basis": projection_basis,
            "miles_per_day": round(miles_per_day, 1),
            "projected_monthly_miles": round(monthly_miles, 0),
            "projected_monthly_kwh": round(monthly_kwh, 1),
            "blended_rate_usd": round(blended_rate, 3),
            "projected_monthly_cost_usd": round(monthly_kwh * blended_rate, 2),
            "if_all_home_usd": round(monthly_kwh * HOME_RATE, 2),
            "if_all_supercharger_usd": round(monthly_kwh * SUPERCHARGER_RATE, 2),
        }
    else:
        proj = {
            "basis": "insufficient_history",
            "note": (
                "Need snapshots spanning a day or more of driving to project a monthly cost. "
                "Showing what-if costs for the energy logged so far instead."
            ),
            "logged_kwh_cost_if_all_home_usd": round(kwh_total * HOME_RATE, 2),
            "logged_kwh_cost_if_all_supercharger_usd": round(kwh_total * SUPERCHARGER_RATE, 2),
        }

    latest = entries[-1]
    return {
        "vehicle": "Milo",
        "entries": len(entries),
        "window": {
            "first_snapshot": entries[0].get("timestamp_local") or _local(first_ts),
            "last_snapshot": latest.get("timestamp_local") or _local(last_ts),
            "span_days": span_days,
            "days_filter": days,
        },
        "odometer": {
            "start": odo_start,
            "latest": odo_end,
            "miles_driven_in_window": miles_driven,
        },
        "charging": {
            "sessions": sessions,
            "session_count": len(sessions),
            "kwh_added_total": kwh_total,
            "kwh_added_home": kwh_home,
            "kwh_added_supercharger": kwh_sc,
            "rated_miles_added": rated_miles_added,
            "estimated_cost_usd": actual_cost,
            "cost_if_all_home_usd": round(kwh_total * HOME_RATE, 2),
            "cost_if_all_supercharger_usd": round(kwh_total * SUPERCHARGER_RATE, 2),
            "home_rate_usd": HOME_RATE,
            "supercharger_rate_usd": SUPERCHARGER_RATE,
        },
        "efficiency": {
            "kwh_per_mile": round(kwh_per_mile, 3),
            "miles_per_kwh": round(1 / kwh_per_mile, 2) if kwh_per_mile else None,
            "source": efficiency_source,
        },
        "monthly_projection": proj,
        "tpms": tpms_health(entries),
        "latest_status": {
            "battery_level": latest.get("battery_level"),
            "battery_range": latest.get("battery_range"),
            "charging_state": latest.get("charging_state"),
            "charge_limit_soc": latest.get("charge_limit_soc"),
            "locked": latest.get("locked"),
            "sentry_mode": latest.get("sentry_mode"),
        },
    }


def to_markdown(s: dict[str, Any]) -> str:
    if not s.get("entries"):
        return "# Milo Charging & Mileage Efficiency\n\nNo log entries to analyze.\n"
    w, o, c, ef, p, t = (s["window"], s["odometer"], s["charging"], s["efficiency"],
                         s["monthly_projection"], s["tpms"])
    lines = [
        "# Milo Charging & Mileage Efficiency",
        "",
        f"Snapshots: **{s['entries']}** | Window: {w['first_snapshot']} -> {w['last_snapshot']} ({w['span_days']} days)",
        "",
        "## Odometer",
        f"- Start: {o['start']} mi",
        f"- Latest: {o['latest']} mi",
        f"- Miles driven in window: **{o['miles_driven_in_window']} mi**",
        "",
        "## Charging",
        f"- Sessions detected: {c['session_count']}",
        f"- kWh added: **{c['kwh_added_total']} kWh** (home {c['kwh_added_home']} / Supercharger {c['kwh_added_supercharger']})",
        f"- Estimated cost at logged rates: **${c['estimated_cost_usd']:.2f}**",
        f"- Same energy all at home (${HOME_RATE:.2f}/kWh): ${c['cost_if_all_home_usd']:.2f}",
        f"- Same energy all at Supercharger (${SUPERCHARGER_RATE:.2f}/kWh): ${c['cost_if_all_supercharger_usd']:.2f}",
    ]
    for i, sess in enumerate(c["sessions"], 1):
        flag = " (in progress)" if sess.get("in_progress") else ""
        lines.append(
            f"  - Session {i}: {sess['charger_type']}, {sess['kwh_added']} kWh, "
            f"+{sess['rated_miles_added']} rated mi, ${sess['cost_usd']:.2f}, {sess['start']}{flag}"
        )
    lines += [
        "",
        "## Efficiency",
        f"- {ef['kwh_per_mile']} kWh/mi ({ef['miles_per_kwh']} mi/kWh), source: {ef['source']}",
        "",
        "## Projected Monthly Driving Cost",
    ]
    if p.get("basis") == "insufficient_history":
        lines.append(f"- {p['note']}")
        lines.append(
            f"- Logged energy would cost ${p['logged_kwh_cost_if_all_home_usd']:.2f} at home "
            f"or ${p['logged_kwh_cost_if_all_supercharger_usd']:.2f} at a Supercharger."
        )
    else:
        lines += [
            f"- Basis: {p['basis']} ({p['miles_per_day']} mi/day)",
            f"- Projected: {p['projected_monthly_miles']:.0f} mi, {p['projected_monthly_kwh']} kWh",
            f"- **Projected monthly cost: ${p['projected_monthly_cost_usd']:.2f}** (blended ${p['blended_rate_usd']}/kWh)",
            f"- If all home: ${p['if_all_home_usd']:.2f} | If all Supercharger: ${p['if_all_supercharger_usd']:.2f}",
        ]
    lines += ["", "## Tire Pressure (TPMS)"]
    if t.get("available"):
        psi = t["psi"]
        lines.append(
            f"- Latest ({t['measured_at']}): FL {psi['fl']} | FR {psi['fr']} | RL {psi['rl']} | RR {psi['rr']} psi"
        )
        lines.append(f"- Status: **{t['status']}**")
        for a in t["alerts"]:
            lines.append(f"- ALERT: {a}")
    else:
        lines.append("- No TPMS data in log.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Analyze Milo's charging & mileage log.")
    ap.add_argument("--log", default=str(DEFAULT_LOG), help="Path to milo_log.json")
    ap.add_argument("--days", type=int, default=None, help="Only analyze the last N days")
    ap.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    ap.add_argument("--out", default=None, help="Also write the report to this file")
    a = ap.parse_args(argv)
    try:
        summary = analyze(load_entries(a.log), days=a.days)
    except (FileNotFoundError, ValueError) as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 1
    text = json.dumps(summary, indent=2) if a.json else to_markdown(summary)
    print(text, end="" if text.endswith("\n") else "\n")
    if a.out:
        Path(a.out).write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
