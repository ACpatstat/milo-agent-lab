"""
Challenge 06 — RAG Citation Grounding Verifier

SYMPTOM:
  verify_rag_citations(cited_ids, retrieved_chunks, require_at_least_one=True)
  blindly trusts every citation an LLM claims in its answer. If the model
  hallucinates a non-existent guide like "fake_manual.md#c99" or omits
  citations entirely when grounding is required, this helper still reports
  {"grounded": True}.

GOAL:
  Validate every citation in cited_ids against the retrieved_chunks list
  (each chunk dict has "chunk_id" and "doc" keys; a citation may match either
  an exact chunk_id or a doc name / "doc#section" prefix whose doc is in the
  retrieved chunks):
    1. Reject empty cited_ids when require_at_least_one is True.
    2. Separate valid_citations from fabricated_citations.
    3. Return:
       {
         "grounded": bool,               # True iff no fabricated citations AND (not require_at_least_one or valid_citations)
         "valid_citations": list[str],
         "fabricated_citations": list[str],
         "reason": str,
       }

Verify your fix with:  python3 verify_challenges.py --only 6
"""

from __future__ import annotations
from typing import Any


def verify_rag_citations(
    cited_ids: list[str],
    retrieved_chunks: list[dict[str, Any]],
    require_at_least_one: bool = True,
) -> dict[str, Any]:
    # BUG: Never checks cited_ids against retrieved_chunks or enforces require_at_least_one.
    return {
        "grounded": True,
        "valid_citations": list(cited_ids),
        "fabricated_citations": [],
        "reason": "ok",
    }
