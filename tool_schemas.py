#!/usr/bin/env python3
"""
Tool schemas for the Milo AI Agent Lab.

Each tool is described once in a provider-neutral form, then exported into the
two most common *tool-calling* formats:

* OpenAI Chat Completions / Responses style:  {"type": "function", "function": {...}}
* Anthropic Messages style:                   {"name", "description", "input_schema"}

Every tool also carries lab metadata that the model never needs to see but the
safety layer does:

* ``risk_tier``             -> "read" | "write_reversible" | "write_sensitive"
* ``requires_confirmation`` -> True when a human must approve a live execution

Run ``python3 tool_schemas.py`` to print every schema as JSON.
"""

from __future__ import annotations

import copy
import json
from typing import Any

RISK_READ = "read"
RISK_WRITE_REVERSIBLE = "write_reversible"
RISK_WRITE_SENSITIVE = "write_sensitive"
RISK_TIERS = (RISK_READ, RISK_WRITE_REVERSIBLE, RISK_WRITE_SENSITIVE)

# Provider-neutral definitions. "parameters" is plain JSON Schema (draft 2020-12 subset).
TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_milo_status",
        "description": (
            "Read Milo's current status: battery %, rated range, charging state, "
            "cabin/outside temperature, lock and Sentry state, tire pressures and "
            "odometer. Never wakes the car and never changes anything."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "enum": ["live", "log"],
                    "default": "live",
                    "description": (
                        "'live' asks the Fleet API for fresh data (read-only, no wake). "
                        "'log' returns the latest snapshot from milo_log.json, fully offline."
                    ),
                }
            },
            "required": [],
            "additionalProperties": False,
        },
        "risk_tier": RISK_READ,
        "requires_confirmation": False,
    },
    {
        "name": "weather_cabin_prep",
        "description": (
            "Precondition Milo's cabin. With no target, Milo's weather-aware logic picks "
            "cooling, heat, seat/steering-wheel heaters or defrost from the outside "
            "temperature. With target_temp_f, the cabin is set to that temperature."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "target_temp_f": {
                    "type": "number",
                    "minimum": 60,
                    "maximum": 82,
                    "description": "Optional cabin target in degrees Fahrenheit (60-82).",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
        "risk_tier": RISK_WRITE_REVERSIBLE,
        "requires_confirmation": True,
    },
    {
        "name": "send_nav_destination",
        "description": "Send a street address or place name to Milo's navigation screen.",
        "parameters": {
            "type": "object",
            "properties": {
                "destination": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 200,
                    "description": "Street address, venue or place query, e.g. 'Frost Bank Center'.",
                }
            },
            "required": ["destination"],
            "additionalProperties": False,
        },
        "risk_tier": RISK_WRITE_REVERSIBLE,
        "requires_confirmation": True,
    },
    {
        "name": "set_charge_limit",
        "description": "Set Milo's charge limit percentage (50-100%).",
        "parameters": {
            "type": "object",
            "properties": {
                "percent": {
                    "type": "integer",
                    "minimum": 50,
                    "maximum": 100,
                    "description": "Charge limit in percent, 50-100.",
                }
            },
            "required": ["percent"],
            "additionalProperties": False,
        },
        "risk_tier": RISK_WRITE_REVERSIBLE,
        "requires_confirmation": True,
    },
    {
        "name": "control_security",
        "description": (
            "Change Milo's security state: lock, unlock, turn Sentry Mode on or off. "
            "Unlocking and disabling Sentry are sensitive because they reduce security."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["lock", "unlock", "sentry_on", "sentry_off"],
                    "description": "Security action to perform.",
                }
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "risk_tier": RISK_WRITE_SENSITIVE,
        "requires_confirmation": True,
    },
    {
        "name": "analyze_charging_efficiency",
        "description": (
            "Summarize Milo's charging and mileage log: miles driven, kWh added, "
            "home vs Supercharger cost, tire-pressure alerts and projected monthly cost. "
            "Reads a local file only; no Tesla API call."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 365,
                    "description": "Optional window: only analyze the last N days of log entries.",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
        "risk_tier": RISK_READ,
        "requires_confirmation": False,
    },
    {
        "name": "search_milo_knowledge",
        "description": (
            "Search Milo's curated local domain knowledge base (charging, Austin-San Antonio "
            "I-35 corridor, climate, tires/TPMS, Sentry/security, Autopilot/FSD, troubleshooting, "
            "Tesla Fleet API) using TF-IDF RAG retrieval with document citations. Read-only and offline."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 300,
                    "description": "The EV, Tesla, corridor, maintenance, or Fleet API question to look up.",
                },
                "top_k": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "default": 3,
                    "description": "Number of top-ranked knowledge chunks to return (1-5).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "risk_tier": RISK_READ,
        "requires_confirmation": False,
    },
]

TOOL_NAMES = tuple(t["name"] for t in TOOLS)
_BY_NAME = {t["name"]: t for t in TOOLS}


def get_tool(name: str) -> dict[str, Any]:
    """Return the provider-neutral definition for ``name`` (raises KeyError if unknown)."""
    if name not in _BY_NAME:
        raise KeyError(f"Unknown tool: {name!r}. Known tools: {', '.join(TOOL_NAMES)}")
    return copy.deepcopy(_BY_NAME[name])


def risk_tier(name: str) -> str:
    return _BY_NAME[name]["risk_tier"] if name in _BY_NAME else "unknown"


def is_write(name: str) -> bool:
    return risk_tier(name) in (RISK_WRITE_REVERSIBLE, RISK_WRITE_SENSITIVE)


def openai_tools() -> list[dict[str, Any]]:
    """Tool list in OpenAI function-calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": copy.deepcopy(t["parameters"]),
            },
        }
        for t in TOOLS
    ]


def anthropic_tools() -> list[dict[str, Any]]:
    """Tool list in Anthropic Messages API format."""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": copy.deepcopy(t["parameters"]),
        }
        for t in TOOLS
    ]


def lab_metadata() -> dict[str, dict[str, Any]]:
    """Risk metadata keyed by tool name (kept out of the model-facing schemas)."""
    return {
        t["name"]: {
            "risk_tier": t["risk_tier"],
            "requires_confirmation": t["requires_confirmation"],
        }
        for t in TOOLS
    }


def export_all() -> dict[str, Any]:
    return {
        "openai": openai_tools(),
        "anthropic": anthropic_tools(),
        "lab_metadata": lab_metadata(),
    }


if __name__ == "__main__":
    print(json.dumps(export_all(), indent=2))
