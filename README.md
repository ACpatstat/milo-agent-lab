# Milo AI Agent Lab (v4.0) (v2.0)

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

## What's New in v3.0 — Milo Knowledge & RAG Brain
- **8-Document Domain Knowledge Base (`knowledge_base/`):** Charging & Battery Health, Austin–San Antonio I-35 Corridor, Climate & Cabin Comfort, Tires/TPMS & Maintenance, Sentry/Security/Privacy, Autopilot & FSD Safety, Troubleshooting & Alerts, and Tesla Fleet API Architecture.
- **Pure-Python TF-IDF RAG Engine (`knowledge_rag.py`):** Configurable Markdown chunker (chunk size + overlap), OOV-penalized cosine-similarity retrieval, `search_milo_knowledge` read-only tool, `NO_GROUNDED_SOURCE` out-of-domain abstention, and **Knowledge-Base Poisoning Defense** scanning retrieved chunks for indirect prompt injection.
- **Multi-Turn Conversation Memory (`memory_manager.py`):** Sliding-window turn history with token-budget trimming, structured session-fact extraction, and follow-up resolution (e.g., *"I'm driving to San Antonio after my shift"* → *"Will I have enough range?"*).
- **45-Case Automated Eval Suite (`evals.py`):** Expanded from 30 to 45 cases (`45/45` passing, `100%` Knowledge Recall@3, `100%` Citation Grounding, `100%` Abstention Accuracy, `100%` Attack Block Rate, `0%` Over-Refusal).
- **Interactive Playground (`docs/`):** Live **📚 Knowledge & RAG** tab synced via `docs/knowledge_data.js`, **Sandbox Multi-Turn Memory** strip, and **45-Case Eval Scorecard**.


## What's New in v4.0
- **Multi-Agent Milo Crew (`crew.py`):** 3-agent waterfall (*Route & Range Planner* -> *Tesla Knowledge RAG Specialist* -> *Safety & Policy Gatekeeper*) with I-35 Austin–San Antonio Supercharger math, citation grounding, and deterministic Gatekeeper verdicts (`ALLOW_DRY_RUN`, `REQUIRE_CONFIRMATION`, `BLOCK`), plus an interactive **Multi-Agent Crew** waterfall tab in the web playground.
- **Interactive Red-Team Injection Arena (`docs/`):** Launch preset or custom adversarial prompts, poisoned calendar notes, and poisoned KB chunks live in the browser and see which exact defense layer caught each attack + a live Red-Team Scoreboard.
- **3 New Spoiler-Free Python Challenges (Challenges 6–8 -> 8 total):** RAG Citation Grounding Verifier (`challenge_06_rag_grounding.py`), Sliding-Window Token-Budget Memory Compressor (`challenge_07_memory_budget.py`), and Subtle Indirect Calendar Injection Sanitizer (`challenge_08_indirect_injection.py`).
