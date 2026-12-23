# Tesla Fleet API & Agent Architecture Guide

## ECDSA P-256 Virtual Keys & Signed Commands
- Modern Tesla vehicles enforce the **Vehicle Command Protocol (VCP)**: commands are cryptographically signed using an **ECDSA P-256** private key paired as a virtual key on the vehicle.
- Keep private keys out of source repositories and prompts; sign commands only inside a dedicated, least-privilege execution layer after deterministic policy checks pass.

## Vehicle Wake Budgets & Sleep Preservation
- Polling live vehicle data with a forced wake brings computers online for **10–15 minutes** (~200–300W draw) and consumes paid API wake quota.
- Read cached or logged telemetry first whenever Milo is asleep, and enforce a **daily wake budget cap** (e.g., 10 live wakes/day) so runaway loops cannot drain the battery or exhaust API credits.

## Command Risk Tiers & Deterministic Guardrails
- Classify every agent tool into three tiers: **read** (telemetry, efficiency logs, knowledge search — no confirmation needed), **write_reversible** (cabin prep, nav, charge target — requires dry-run preview or explicit human confirmation), and **write_sensitive** (security state changes — requires both confirmation and a separate sensitive-action flag).
- Never rely solely on LLM prompts for safety: pair prompt-injection scanning, tool allow-lists, strict JSON Schema bounds, confirmation gates, and wake budgets in code.
