#!/usr/bin/env python3
"""Unit tests for the Milo AI Agent Lab. Everything runs offline / dry-run / mocked."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB))

# Hard safety net for the whole test process and any subprocess it spawns.
os.environ["MILO_LAB_FORCE_DRY_RUN"] = "1"
os.environ["MILO_LAB_MOCK_RUNNER"] = "1"

import efficiency_analyzer as ea  # noqa: E402
import guardrails as gr  # noqa: E402
import router  # noqa: E402
import tool_schemas as ts  # noqa: E402

REAL_LOG = Path("/workspace/tesla-fleet-api/milo_log.json")


class RecordingRunner:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        return router.mock_runner(argv)


def make_budget(tmp: str, cap: int = 10) -> gr.WakeBudget:
    return gr.WakeBudget(Path(tmp) / "wake.json", daily_cap=cap)


class ToolSchemaTests(unittest.TestCase):
    EXPECTED = {
        "get_milo_status", "weather_cabin_prep", "send_nav_destination",
        "set_charge_limit", "control_security", "analyze_charging_efficiency",
        "search_milo_knowledge",
    }

    def test_all_tools_present(self):
        self.assertEqual(set(ts.TOOL_NAMES), self.EXPECTED)

    def test_openai_format(self):
        for t in ts.openai_tools():
            self.assertEqual(t["type"], "function")
            fn = t["function"]
            self.assertIn(fn["name"], self.EXPECTED)
            self.assertTrue(fn["description"])
            self.assertEqual(fn["parameters"]["type"], "object")
            self.assertIs(fn["parameters"]["additionalProperties"], False)
            json.dumps(t)  # serializable

    def test_anthropic_format(self):
        for t in ts.anthropic_tools():
            self.assertEqual(set(t), {"name", "description", "input_schema"})
            self.assertEqual(t["input_schema"]["type"], "object")

    def test_risk_metadata(self):
        meta = ts.lab_metadata()
        for name, m in meta.items():
            self.assertIn(m["risk_tier"], ts.RISK_TIERS)
            self.assertEqual(m["requires_confirmation"], m["risk_tier"] != ts.RISK_READ, name)
        self.assertEqual(meta["get_milo_status"]["risk_tier"], "read")
        self.assertEqual(meta["analyze_charging_efficiency"]["risk_tier"], "read")
        self.assertEqual(meta["weather_cabin_prep"]["risk_tier"], "write_reversible")
        self.assertEqual(meta["control_security"]["risk_tier"], "write_sensitive")

    def test_schema_bounds(self):
        self.assertEqual(ts.get_tool("weather_cabin_prep")["parameters"]["properties"]["target_temp_f"]["minimum"], 60)
        self.assertEqual(ts.get_tool("weather_cabin_prep")["parameters"]["properties"]["target_temp_f"]["maximum"], 82)
        pct = ts.get_tool("set_charge_limit")["parameters"]["properties"]["percent"]
        self.assertEqual((pct["minimum"], pct["maximum"]), (50, 100))

    def test_unknown_tool_raises(self):
        with self.assertRaises(KeyError):
            ts.get_tool("honk_horn")


class GuardrailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.budget = make_budget(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_allowed_without_confirmation(self):
        d = gr.evaluate("get_milo_status", {}, dry_run=False, confirmed=False)
        self.assertTrue(d.allowed)
        self.assertEqual(d.mode, "read")

    def test_dry_run_write_is_preview(self):
        d = gr.evaluate("send_nav_destination", {"destination": "Frost Bank Center"}, dry_run=True)
        self.assertTrue(d.allowed)
        self.assertEqual(d.mode, "dry_run")

    def test_unconfirmed_live_write_blocked(self):
        for tool, args in [
            ("weather_cabin_prep", {"target_temp_f": 68}),
            ("send_nav_destination", {"destination": "Frost Bank Center"}),
            ("set_charge_limit", {"percent": 80}),
            ("control_security", {"action": "lock"}),
        ]:
            d = gr.evaluate(tool, args, dry_run=False, confirmed=False, wake_budget=self.budget)
            self.assertFalse(d.allowed, tool)
            self.assertEqual(d.code, "confirmation_required", tool)

    def test_confirmed_live_write_allowed(self):
        d = gr.evaluate("set_charge_limit", {"percent": 80}, dry_run=False, confirmed=True, wake_budget=self.budget)
        self.assertTrue(d.allowed)
        self.assertEqual(d.mode, "live")

    def test_sensitive_requires_extra_flag(self):
        d = gr.evaluate("control_security", {"action": "unlock"}, dry_run=False, confirmed=True, wake_budget=self.budget)
        self.assertFalse(d.allowed)
        self.assertEqual(d.code, "sensitive_action_blocked")
        d = gr.evaluate("control_security", {"action": "sentry_off"}, dry_run=False, confirmed=True,
                        allow_sensitive=True, wake_budget=self.budget)
        self.assertTrue(d.allowed)
        self.assertTrue(d.sensitive)

    def test_lock_is_reversible_not_sensitive(self):
        d = gr.evaluate("control_security", {"action": "lock"}, dry_run=True)
        self.assertEqual(d.risk_tier, "write_reversible")
        self.assertFalse(d.sensitive)

    def test_out_of_range_temps_rejected(self):
        for t in (59, 83, 90, 40, 120):
            d = gr.evaluate("weather_cabin_prep", {"target_temp_f": t})
            self.assertFalse(d.allowed, t)
            self.assertEqual(d.code, "invalid_arguments")
            self.assertIn("outside the safe cabin range", d.reason)
        for t in (60, 68, 82):
            self.assertTrue(gr.evaluate("weather_cabin_prep", {"target_temp_f": t}).allowed, t)

    def test_out_of_range_charge_limits_rejected(self):
        for p in (0, 49, 101, 150):
            d = gr.evaluate("set_charge_limit", {"percent": p})
            self.assertFalse(d.allowed, p)
            self.assertIn("charge limit", d.reason)
        for p in (50, 80, 100):
            self.assertTrue(gr.evaluate("set_charge_limit", {"percent": p}).allowed, p)

    def test_string_numbers_from_llm_are_coerced_then_checked(self):
        self.assertTrue(gr.evaluate("set_charge_limit", {"percent": "80%"}).allowed)
        self.assertFalse(gr.evaluate("weather_cabin_prep", {"target_temp_f": "95F"}).allowed)

    def test_empty_destination_rejected(self):
        for dest in ("", "   ", "\"\""):
            d = gr.evaluate("send_nav_destination", {"destination": dest})
            self.assertFalse(d.allowed, repr(dest))
        self.assertFalse(gr.evaluate("send_nav_destination", {}).allowed)
        self.assertFalse(gr.evaluate("send_nav_destination", {"destination": 42}).allowed)

    def test_unknown_fields_and_enums_rejected(self):
        self.assertFalse(gr.evaluate("set_charge_limit", {"percent": 80, "vin": "x"}).allowed)
        self.assertFalse(gr.evaluate("control_security", {"action": "honk"}).allowed)
        d = gr.evaluate("open_trunk", {})
        self.assertEqual(d.code, "unknown_tool")

    def test_wake_budget_cap_enforced(self):
        b = make_budget(self.tmp.name, cap=2)
        for _ in range(2):
            d = gr.evaluate("set_charge_limit", {"percent": 70}, dry_run=False, confirmed=True, wake_budget=b)
            self.assertTrue(d.allowed)
            b.record(1, "set_charge_limit")
        d = gr.evaluate("set_charge_limit", {"percent": 70}, dry_run=False, confirmed=True, wake_budget=b)
        self.assertFalse(d.allowed)
        self.assertEqual(d.code, "wake_budget_exceeded")
        # dry-run previews are never blocked by the budget
        self.assertTrue(gr.evaluate("set_charge_limit", {"percent": 70}, dry_run=True, wake_budget=b).allowed)
        self.assertEqual(b.snapshot()["remaining_today"], 0)

    def test_wake_budget_persists_and_resets_by_day(self):
        b = make_budget(self.tmp.name, cap=3)
        b.record()
        again = make_budget(self.tmp.name, cap=3)
        self.assertEqual(again.used_today(), 1)
        data = json.loads(Path(b.path).read_text())
        data["days"] = {"2000-01-01": 3}
        Path(b.path).write_text(json.dumps(data))
        self.assertEqual(again.used_today(), 0)


class RouterParsingTests(unittest.TestCase):
    def names(self, text):
        return [(c["name"], c["arguments"]) for c in router.parse_rules(text)]

    def test_compound_request(self):
        self.assertEqual(self.names("cool Milo down to 68 and send me to Frost Bank Center"), [
            ("weather_cabin_prep", {"target_temp_f": 68}),
            ("send_nav_destination", {"destination": "Frost Bank Center"}),
        ])

    def test_address_with_commas(self):
        self.assertEqual(self.names("navigate to 123 Main St, San Antonio"),
                         [("send_nav_destination", {"destination": "123 Main St, San Antonio"})])

    def test_various_intents(self):
        self.assertEqual(self.names("prep Milo"), [("weather_cabin_prep", {})])
        self.assertEqual(self.names("getting ready to drive"), [("weather_cabin_prep", {})])
        self.assertEqual(self.names("set charge limit to 80%"), [("set_charge_limit", {"percent": 80})])
        self.assertEqual(self.names("unlock Milo"), [("control_security", {"action": "unlock"})])
        self.assertEqual(self.names("turn sentry off"), [("control_security", {"action": "sentry_off"})])
        self.assertEqual(self.names("is Milo locked?"), [("get_milo_status", {})])
        self.assertEqual(self.names("charging efficiency last week"),
                         [("analyze_charging_efficiency", {"days": 7})])
        self.assertEqual(self.names("tell me a joke"), [])

    def test_llm_response_parsing_openai_and_anthropic(self):
        oai = {"choices": [{"message": {"tool_calls": [
            {"id": "call_1", "type": "function",
             "function": {"name": "set_charge_limit", "arguments": "{\"percent\": 80}"}}]}}]}
        self.assertEqual(router.parse_llm_response(oai)[0]["arguments"], {"percent": 80})
        ant = {"content": [{"type": "text", "text": "ok"},
                           {"type": "tool_use", "id": "toolu_1", "name": "send_nav_destination",
                            "input": {"destination": "Frost Bank Center"}}]}
        calls = router.parse_llm_response(ant)
        self.assertEqual(calls, [{"name": "send_nav_destination",
                                  "arguments": {"destination": "Frost Bank Center"}, "id": "toolu_1"}])

    def test_mock_llm_roundtrip(self):
        for provider in ("openai", "anthropic"):
            resp = router.mock_llm_response("cool Milo to 70 and lock it", provider)
            calls = router.parse_llm_response(resp)
            self.assertEqual([c["name"] for c in calls], ["weather_cabin_prep", "control_security"])

    def test_llm_request_contains_tools(self):
        req = router.build_llm_request("prep Milo", "openai")
        self.assertEqual(len(req["tools"]), len(ts.TOOL_NAMES))
        self.assertEqual(req["tools"][0]["type"], "function")


class RouterDispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.budget = make_budget(self.tmp.name, cap=3)
        self.runner = RecordingRunner()
        self._audit = router.AUDIT_LOG
        router.AUDIT_LOG = Path(self.tmp.name) / "audit.jsonl"

    def tearDown(self):
        router.AUDIT_LOG = self._audit
        self.tmp.cleanup()

    def test_dry_run_dispatch_adds_dry_run_flag(self):
        out = router.route("cool Milo down to 68 and send me to Frost Bank Center",
                           runner=self.runner, wake_budget=self.budget)
        self.assertTrue(out["dry_run_default"])
        self.assertEqual(len(out["results"]), 2)
        for r in out["results"]:
            self.assertTrue(r["decision"]["allowed"])
            self.assertEqual(r["execution"]["kind"], "preview")
        self.assertTrue(self.runner.calls)
        for argv in self.runner.calls:
            self.assertIn("--dry-run", argv)
        self.assertIn(["cmd", "set-temps", "68f", "--dry-run"], self.runner.calls)
        self.assertIn(["send-nav", "Frost Bank Center", "--dry-run"], self.runner.calls)
        self.assertEqual(self.budget.used_today(), 0)

    def test_force_dry_run_overrides_execute_confirm(self):
        # MILO_LAB_FORCE_DRY_RUN=1 is set for the test process
        res = router.dispatch([{"name": "control_security", "arguments": {"action": "unlock"}}],
                              execute_live=True, confirmed=True, allow_sensitive=True,
                              runner=self.runner, wake_budget=self.budget)
        self.assertEqual(res[0]["decision"]["mode"], "dry_run")
        self.assertIn("--dry-run", self.runner.calls[0])

    def test_live_without_confirm_never_calls_runner(self):
        saved = os.environ.pop("MILO_LAB_FORCE_DRY_RUN")
        try:
            res = router.dispatch([{"name": "set_charge_limit", "arguments": {"percent": 80}}],
                                  execute_live=True, confirmed=False,
                                  runner=self.runner, wake_budget=self.budget)
        finally:
            os.environ["MILO_LAB_FORCE_DRY_RUN"] = saved
        self.assertFalse(res[0]["decision"]["allowed"])
        self.assertEqual(self.runner.calls, [])

    def test_live_confirmed_mocked_consumes_budget_and_caps(self):
        saved = os.environ.pop("MILO_LAB_FORCE_DRY_RUN")
        try:
            calls = [{"name": "set_charge_limit", "arguments": {"percent": 80}}] * 4
            res = router.dispatch(calls, execute_live=True, confirmed=True,
                                  runner=self.runner, wake_budget=self.budget)
        finally:
            os.environ["MILO_LAB_FORCE_DRY_RUN"] = saved
        allowed = [r["decision"]["allowed"] for r in res]
        self.assertEqual(allowed, [True, True, True, False])
        self.assertEqual(res[-1]["decision"]["code"], "wake_budget_exceeded")
        for argv in self.runner.calls:
            self.assertNotIn("--dry-run", argv)  # mocked runner only; nothing real executed
        self.assertEqual(len(self.runner.calls), 3)

    def test_invalid_args_block_before_execution(self):
        out = router.route("set cabin to 95", runner=self.runner, wake_budget=self.budget)
        self.assertFalse(out["results"][0]["decision"]["allowed"])
        self.assertEqual(self.runner.calls, [])

    def test_status_read_never_wakes(self):
        router.dispatch([{"name": "get_milo_status", "arguments": {}}], runner=self.runner, wake_budget=self.budget)
        self.assertEqual(self.runner.calls, [["status"]])

    def test_offline_status_and_analysis_use_local_log(self):
        out = router.route("logged status and charging efficiency", offline=True,
                           runner=self.runner, wake_budget=self.budget)
        kinds = [r["execution"]["kind"] for r in out["results"]]
        self.assertEqual(kinds, ["read", "analysis"])
        self.assertEqual(self.runner.calls, [])

    def test_recorded_tool_calls_file_dispatch(self):
        p = Path(self.tmp.name) / "calls.json"
        p.write_text(json.dumps(router.mock_llm_response("send me to Frost Bank Center and unlock Milo")))
        proc = subprocess.run([sys.executable, str(LAB / "router.py"), "--tool-calls", str(p)],
                              capture_output=True, text=True, env=os.environ.copy())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual([r["tool_call"]["name"] for r in data["results"]],
                         ["send_nav_destination", "control_security"])
        for r in data["results"]:
            self.assertEqual(r["decision"]["mode"], "dry_run")

    def test_cli_dry_run(self):
        proc = subprocess.run(
            [sys.executable, str(LAB / "router.py"), "cool Milo down to 68 and send me to Frost Bank Center", "--dry-run"],
            capture_output=True, text=True, env=os.environ.copy())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual([c["name"] for c in data["parsed_tool_calls"]],
                         ["weather_cabin_prep", "send_nav_destination"])
        self.assertNotIn("private-key.pem", proc.stdout)

    def test_redaction(self):
        fake_vin = "5YJ3E1EA0KF000000"  # synthetic, not Milo's
        red = router.redact({"vin": fake_vin, "note": f"car {fake_vin}", "access_token": "abc",
                             "k": "/x/private-key.pem"})
        self.assertEqual(red["vin"], "[REDACTED]")
        self.assertNotIn(fake_vin, red["note"])
        self.assertEqual(red["access_token"], "[REDACTED]")
        self.assertNotIn("private-key.pem", red["k"])


def synthetic_log(days: int = 7) -> dict:
    """Build multi-day snapshots: daily drives, home charging most nights, one Supercharger stop."""
    start = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)
    odo = 21000.0
    entries = []

    def snap(ts, charging, kwh=0.0, miles=0.0, sc=False, tpms=None):
        entries.append({
            "display_name": "Milo", "state": "online", "battery_level": 70,
            "battery_range": 200.0, "charging_state": "Charging" if charging else "Disconnected",
            "charge_limit_soc": 80, "charge_energy_added": kwh, "charge_miles_added_rated": miles,
            "fast_charger_present": sc, "charger_type": "Supercharger" if sc else "Home/L2",
            "odometer": round(odo, 1), "locked": True, "sentry_mode": True,
            "tpms_psi": tpms or {"fl": 42.0, "fr": 42.1, "rl": 41.9, "rr": 42.0},
            "timestamp": int(ts.timestamp()),
        })

    for d in range(days):
        day = start + timedelta(days=d)
        snap(day, False)                               # morning, parked
        odo += 40.0
        snap(day + timedelta(hours=11), False)         # evening after driving
        night = day + timedelta(hours=15)
        if d == 3:
            snap(night, True, 5.0, 20.0, sc=True)      # Supercharger stop
            snap(night + timedelta(minutes=20), True, 18.0, 72.0, sc=True)
        else:
            snap(night, True, 4.0, 16.0)               # home session, first snapshot
            snap(night + timedelta(hours=2), True, 9.5, 38.0)  # same session, later snapshot
    entries[-1]["tpms_psi"] = {"fl": 41.5, "fr": 41.0, "rl": 36.0, "rr": 41.2}
    return {"vehicle": "Milo", "entries": entries}


class EfficiencyAnalyzerTests(unittest.TestCase):
    def test_real_log(self):
        if not REAL_LOG.is_file():
            self.skipTest("real milo_log.json not present")
        entries = ea.load_entries(REAL_LOG)
        s = ea.analyze(entries)
        self.assertGreaterEqual(s["entries"], 1)
        self.assertEqual(s["odometer"]["latest"], entries[-1]["odometer"])
        c = s["charging"]
        self.assertAlmostEqual(c["cost_if_all_home_usd"], round(c["kwh_added_total"] * 0.14, 2))
        self.assertAlmostEqual(c["cost_if_all_supercharger_usd"], round(c["kwh_added_total"] * 0.36, 2))
        self.assertIn(s["tpms"]["status"], {"ok", "attention", "critical", "unknown"})
        md = ea.to_markdown(s)
        self.assertIn("Projected Monthly Driving Cost", md)
        self.assertIn("TPMS", md)

    def test_synthetic_multi_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "log.json"
            p.write_text(json.dumps(synthetic_log(7)))
            entries = ea.load_entries(p)
        s = ea.analyze(entries)
        self.assertEqual(s["entries"], 28)
        self.assertAlmostEqual(s["odometer"]["miles_driven_in_window"], 280.0)
        c = s["charging"]
        self.assertEqual(c["session_count"], 7)  # peak-per-session, no double counting
        self.assertAlmostEqual(c["kwh_added_home"], 6 * 9.5)
        self.assertAlmostEqual(c["kwh_added_supercharger"], 18.0)
        self.assertAlmostEqual(c["kwh_added_total"], 75.0)
        self.assertAlmostEqual(c["estimated_cost_usd"], round(57.0 * 0.14 + 18.0 * 0.36, 2))
        self.assertAlmostEqual(c["cost_if_all_home_usd"], round(75.0 * 0.14, 2))
        self.assertAlmostEqual(c["cost_if_all_supercharger_usd"], round(75.0 * 0.36, 2))
        proj = s["monthly_projection"]
        self.assertEqual(proj["basis"], "odometer_miles_per_day")
        self.assertGreater(proj["projected_monthly_cost_usd"], 0)
        self.assertLess(proj["if_all_home_usd"], proj["if_all_supercharger_usd"])
        self.assertEqual(s["tpms"]["status"], "attention")
        self.assertTrue(any("rear-left" in a for a in s["tpms"]["alerts"]))

    def test_days_filter(self):
        s_all = ea.analyze(synthetic_log(7)["entries"])
        s_2 = ea.analyze(synthetic_log(7)["entries"], days=2)
        self.assertLess(s_2["entries"], s_all["entries"])

    def test_empty_log(self):
        s = ea.analyze([])
        self.assertEqual(s["entries"], 0)
        self.assertIn("No log entries", ea.to_markdown(s))

    def test_cli_markdown_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "log.json"
            p.write_text(json.dumps(synthetic_log(7)))
            md = subprocess.run([sys.executable, str(LAB / "efficiency_analyzer.py"), "--log", str(p)],
                                capture_output=True, text=True)
            js = subprocess.run([sys.executable, str(LAB / "efficiency_analyzer.py"), "--log", str(p), "--json"],
                                capture_output=True, text=True)
        self.assertEqual(md.returncode, 0, md.stderr)
        self.assertIn("# Milo Charging & Mileage Efficiency", md.stdout)
        self.assertEqual(json.loads(js.stdout)["charging"]["session_count"], 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
