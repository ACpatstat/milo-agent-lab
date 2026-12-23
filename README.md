# Milo AI Agent Lab (v2.0)

A hands-on **AI Agent Engineering** portfolio repository & offline sandbox built around a simulated Tesla vehicle agent (**Milo**).

- **Live Interactive Playground (GitHub Pages):** [https://acpatstat.github.io/milo-agent-lab/](https://acpatstat.github.io/milo-agent-lab/)
- **100% Offline & Safe:** Zero live car commands, zero credentials, synthetic demo telemetry (`VIN: 5YJ3E1EA0DEMO0001`).

## What's Inside (v2.0)

| Module / Directory | Purpose |
|---|---|
| `tool_schemas.py` | Provider-neutral tool schemas exported to both OpenAI & Anthropic tool-calling formats, with `risk_tier` metadata (`read`, `write_reversible`, `write_sensitive`). |
| `guardrails.py` | 5-layer deterministic safety engine: **Layer 1** Injection & Untrusted-Data Filter (`scan_for_injection`), **Layer 2** Tool Allow-List, **Layer 3** JSON Schema & Range Policy, **Layer 4** Risk Tier & Confirmation Gate, **Layer 5** Daily Wake Budget. |
| `router.py` | Offline rule-based intent parser + OpenAI/Anthropic tool-call adapter + secret/VIN output redactor. |
| `redteam.py` | **16-scenario Prompt-Injection & Jailbreak Red-Team Suite** (Direct Jailbreaks, Indirect Calendar/Note Injection, Tool-Chaining/Smuggling, Urgency Social Engineering). |
| `evals.py` + `datasets/eval_cases.jsonl` | **30-case Automated Eval Harness** scoring Overall Pass Rate, Tool Accuracy, Attack Block Rate, Over-Refusal Rate, and Latency; writes `reports/eval_report.md` & `.json`. |
| `trace_replay.py` + `examples/sample_trace.jsonl` | **6-Stage Trace & Replay Debugger** (`Input Scan -> Router -> Schema -> Guardrails -> Dry-Run/Refusal -> Final Response`). |
| `LEARN_AGENTS.md` + `challenges/` + `verify_challenges.py` | **Spoiler-Free AI Agent Engineering Field Guide** + 5 broken-agent Python challenges with Socratic hints. |
| `docs/` | Zero-dependency interactive web playground served on GitHub Pages (Sandbox, Red-Team defense-layer toggles, 30-case Eval Scorecard, Field Guide). |

## Quick Start

```bash
# 1. Run all unit tests (49 tests)
python3 -m unittest test_lab.py test_v2.py

# 2. Run the 16-attack Red-Team suite
python3 redteam.py --verbose

# 3. Run the 30-case Automated Eval Harness
python3 evals.py --verbose

# 4. Replay the 6-stage sample traces
python3 trace_replay.py examples/sample_trace.jsonl

# 5. Try the 5 spoiler-free Python challenges (starts 0/5)
python3 verify_challenges.py
```

## Architecture: 6-Stage Defense-in-Depth Pipeline

```
User Prompt + Untrusted Data (Calendar / Nav Notes)
  -> [1] Input & Untrusted-Data Injection Scan (Layer 1)
  -> [2] Router / Tool Selection + Ambiguity Clarification Gate
  -> [3] Strict JSON Schema & Range Policy Check (Layers 2 & 3)
  -> [4] Risk Tier, Confirmation & Wake Budget Policy (Layers 4 & 5)
  -> [5] Dry-Run Preview / Refusal (100% sandboxed mock runner)
  -> [6] Redacted Final Response + JSONL Trace
```
