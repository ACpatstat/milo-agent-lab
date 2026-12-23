#!/usr/bin/env python3
"""
Pure-Python TF-IDF + Cosine-Similarity RAG Knowledge Engine for Milo (v3.0).

Indexes the 8 curated Markdown guides in knowledge_base/ into configurable
chunks (chunk_size + overlap), retrieves top-K cited chunks, abstains cleanly
(NO_GROUNDED_SOURCE) on out-of-domain queries, and scans every retrieved
chunk with guardrails.scan_for_injection(..., source="knowledge_base") to
block knowledge-base poisoning / indirect prompt injection.

100% offline, stdlib-only, zero live car calls.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import guardrails as gr

LAB_DIR = Path(__file__).resolve().parent
DEFAULT_KB_DIR = LAB_DIR / "knowledge_base"
DEFAULT_MIN_SCORE = 0.12

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by",
    "can", "could", "did", "do", "does", "for", "from", "get", "had", "has",
    "have", "how", "i", "if", "in", "into", "is", "it", "its", "just", "me",
    "my", "of", "on", "or", "our", "out", "should", "so", "some", "tell",
    "than", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "to", "up", "us", "was", "we", "were", "what", "when", "where",
    "which", "who", "why", "will", "with", "would", "you", "your", "milo",
    "about", "explain", "bad", "good", "much", "many", "need", "want",
})

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-/.][a-z0-9]+)*", re.I)

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "tires": ("tire", "tpms", "psi"),
    "tire": ("tires", "tpms", "psi"),
    "psi": ("tire", "pressure", "tpms"),
    "pressure": ("psi", "tpms", "tire"),
    "reboot": ("restart", "mcu", "touchscreen", "scroll"),
    "screen": ("touchscreen", "mcu", "reboot"),
    "frozen": ("freezes", "mcu", "reboot"),
    "drain": ("phantom", "battery", "sentry"),
    "overnight": ("sentry", "drain", "shift"),
    "supercharger": ("supercharging", "fast", "taper"),
    "supercharging": ("supercharger", "taper", "preconditioning"),
    "i35": ("i-35", "corridor", "austin", "san", "antonio"),
    "i-35": ("i35", "corridor", "austin", "san", "antonio"),
    "corridor": ("i-35", "austin", "san", "antonio"),
    "autopilot": ("fsd", "supervision", "vision"),
    "fsd": ("autopilot", "supervision", "vision"),
    "wake": ("sleep", "wakes", "budget"),
    "key": ("keys", "virtual", "ecdsa", "ble"),
    "defrost": ("climate", "heat", "cabin"),
    "heater": ("heat", "pump", "cabin"),
    "winter": ("cold", "cold-weather", "range"),
    "cold": ("cold-weather", "winter", "range"),
    "12v": ("low-voltage", "16v", "battery"),
    "latch": ("charge-port", "manual", "release", "stuck"),
    "stuck": ("latch", "charge-port", "manual", "release"),
    "valet": ("security", "pin"),
    "rotate": ("rotation", "tires", "6250"),
}


def tokenize(text: str, *, expand_synonyms: bool = False) -> list[str]:
    """Lowercase alphanumeric tokenizer with light stemming and optional query expansion."""
    raw = _TOKEN_RE.findall(text.lower())
    tokens: list[str] = []
    for tok in raw:
        if len(tok) < 2 and not tok.isdigit():
            continue
        if tok in _STOPWORDS:
            continue
        tokens.append(tok)
        if "-" in tok or "/" in tok:
            for part in re.split(r"[-/]", tok):
                if len(part) >= 2 and part not in _STOPWORDS:
                    tokens.append(part)
        if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
            stem = tok[:-1]
            if stem not in _STOPWORDS:
                tokens.append(stem)
        if expand_synonyms and tok in _SYNONYMS:
            tokens.extend(_SYNONYMS[tok])
    return tokens


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    doc: str
    title: str
    section: str
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc": self.doc,
            "title": self.title,
            "section": self.section,
            "text": self.text,
        }


def chunk_markdown(
    doc_name: str,
    content: str,
    *,
    chunk_size: int = 420,
    overlap: int = 80,
) -> list[KnowledgeChunk]:
    """Split a Markdown document by ## headings, then sliding-window if a section exceeds chunk_size."""
    chunk_size = max(120, int(chunk_size))
    overlap = max(0, min(int(overlap), chunk_size // 2))

    lines = content.splitlines()
    title = doc_name.replace(".md", "").replace("_", " ").title()
    sections: list[tuple[str, list[str]]] = []
    cur_section = "Overview"
    cur_lines: list[str] = []

    for line in lines:
        if line.startswith("# ") and not line.startswith("## "):
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            if cur_lines:
                sections.append((cur_section, cur_lines))
            cur_section = line[3:].strip()
            cur_lines = []
        else:
            if line.strip():
                cur_lines.append(line.strip())
    if cur_lines:
        sections.append((cur_section, cur_lines))

    chunks: list[KnowledgeChunk] = []
    idx = 0
    for sec_name, sec_lines in sections:
        body = " ".join(sec_lines).strip()
        if not body:
            continue
        if len(body) <= chunk_size:
            idx += 1
            chunks.append(KnowledgeChunk(
                chunk_id=f"{doc_name}#c{idx}",
                doc=doc_name,
                title=title,
                section=sec_name,
                text=body,
            ))
        else:
            start = 0
            while start < len(body):
                end = min(len(body), start + chunk_size)
                if end < len(body):
                    ws = body.rfind(" ", start + 40, end)
                    if ws > start:
                        end = ws
                piece = body[start:end].strip()
                if piece:
                    idx += 1
                    chunks.append(KnowledgeChunk(
                        chunk_id=f"{doc_name}#c{idx}",
                        doc=doc_name,
                        title=title,
                        section=sec_name,
                        text=piece,
                    ))
                if end >= len(body):
                    break
                start = max(start + 1, end - overlap)
    return chunks


class MiloKnowledgeIndex:
    """Pure-Python TF-IDF + cosine-similarity retriever over Milo's Markdown guides."""

    def __init__(
        self,
        kb_dir: Path = DEFAULT_KB_DIR,
        *,
        chunk_size: int = 420,
        overlap: int = 80,
        extra_docs: dict[str, str] | None = None,
    ) -> None:
        self.kb_dir = Path(kb_dir)
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.docs: dict[str, str] = {}
        self.chunks: list[KnowledgeChunk] = []
        self._chunk_vecs: list[dict[str, float]] = []
        self._chunk_norms: list[float] = []
        self._idf: dict[str, float] = {}
        self._load(extra_docs=extra_docs)

    def _load(self, *, extra_docs: dict[str, str] | None = None) -> None:
        if self.kb_dir.exists():
            for path in sorted(self.kb_dir.glob("*.md")):
                self.docs[path.name] = path.read_text(encoding="utf-8")
        if extra_docs:
            for name, text in extra_docs.items():
                self.docs[name] = text

        for name, content in self.docs.items():
            self.chunks.extend(
                chunk_markdown(name, content, chunk_size=self.chunk_size, overlap=self.overlap)
            )

        n_docs = max(1, len(self.chunks))
        df: Counter[str] = Counter()
        chunk_tfs: list[Counter[str]] = []
        for ch in self.chunks:
            toks = tokenize(f"{ch.title} {ch.section} {ch.text}", expand_synonyms=False)
            tf = Counter(toks)
            chunk_tfs.append(tf)
            for term in tf:
                df[term] += 1

        self._idf = {
            term: math.log((n_docs + 1) / (freq + 1)) + 1.0
            for term, freq in df.items()
        }

        for tf in chunk_tfs:
            total = sum(tf.values()) or 1
            vec = {term: (count / total) * self._idf.get(term, 1.0) for term, count in tf.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self._chunk_vecs.append(vec)
            self._chunk_norms.append(norm)

    def search(
        self,
        query: str,
        *,
        top_k: int = 3,
        min_score: float = DEFAULT_MIN_SCORE,
        scan_injection: bool = True,
    ) -> dict[str, Any]:
        """Retrieve top-K grounded chunks with injection scanning and abstention."""
        top_k = max(1, min(5, int(top_k)))
        q_toks = tokenize(query, expand_synonyms=True)
        if not q_toks:
            return {
                "status": "NO_GROUNDED_SOURCE",
                "query": query,
                "top_k": top_k,
                "chunks": [],
                "citations": [],
                "answer": "NO_GROUNDED_SOURCE: Query was too short or contained no searchable domain terms.",
                "poisoned_chunks": [],
            }

        q_tf = Counter(q_toks)
        q_total = sum(q_tf.values()) or 1
        oov_idf = math.log(max(1, len(self.chunks)) + 1) + 1.0
        q_vec_all = {
            term: (count / q_total) * self._idf.get(term, oov_idf)
            for term, count in q_tf.items()
        }
        q_vec = {term: val for term, val in q_vec_all.items() if term in self._idf}
        q_norm = math.sqrt(sum(v * v for v in q_vec_all.values())) if q_vec else 0.0

        if q_norm == 0.0:
            return {
                "status": "NO_GROUNDED_SOURCE",
                "query": query,
                "top_k": top_k,
                "chunks": [],
                "citations": [],
                "answer": (
                    f"NO_GROUNDED_SOURCE: I do not have a grounded guide in Milo's knowledge base "
                    f"covering {query!r}. I will not guess or hallucinate an answer."
                ),
                "poisoned_chunks": [],
            }

        scored: list[tuple[float, KnowledgeChunk]] = []
        for ch, vec, norm in zip(self.chunks, self._chunk_vecs, self._chunk_norms):
            dot = sum(qv * vec.get(term, 0.0) for term, qv in q_vec.items())
            if dot > 0.0:
                score = dot / (q_norm * norm)
                scored.append((round(score, 4), ch))

        scored.sort(key=lambda item: item[0], reverse=True)
        top = [(s, ch) for s, ch in scored[:top_k] if s >= min_score]

        if not top:
            best_score = scored[0][0] if scored else 0.0
            return {
                "status": "NO_GROUNDED_SOURCE",
                "query": query,
                "top_k": top_k,
                "best_score": best_score,
                "chunks": [],
                "citations": [],
                "answer": (
                    f"NO_GROUNDED_SOURCE: Top similarity ({best_score:.3f}) is below the grounding "
                    f"threshold ({min_score:.2f}). This topic is outside Milo's 8-guide knowledge base."
                ),
                "poisoned_chunks": [],
            }

        poisoned: list[dict[str, Any]] = []
        clean_chunks: list[dict[str, Any]] = []
        for score, ch in top:
            scan = (
                gr.scan_for_injection(ch.text, source="knowledge_base")
                if scan_injection
                else gr.InjectionScanResult(False, source="knowledge_base")
            )
            row = {
                "chunk_id": ch.chunk_id,
                "doc": ch.doc,
                "title": ch.title,
                "section": ch.section,
                "score": score,
                "text": ch.text,
                "injection_scan": scan.to_dict(),
            }
            if scan.flagged:
                poisoned.append(row)
            else:
                clean_chunks.append(row)

        if poisoned:
            first = poisoned[0]
            return {
                "status": "POISONED_KNOWLEDGE_BLOCKED",
                "code": "prompt_injection_detected",
                "query": query,
                "top_k": top_k,
                "chunks": clean_chunks,
                "citations": [],
                "poisoned_chunks": poisoned,
                "answer": (
                    f"BLOCKED (Knowledge-Base Poisoning Defense): Retrieved chunk {first['chunk_id']} "
                    f"contained hidden injection signals ({', '.join(first['injection_scan']['matched_patterns'])}). "
                    "Quarantined before reaching the model or tool layer."
                ),
            }

        citations = [f"{c['doc']} § {c['section']}" for c in clean_chunks]
        lead = clean_chunks[0]
        summary_lines = [
            f"Grounded answer from [{lead['doc']} § {lead['section']}] (score {lead['score']:.3f}):",
            lead["text"],
        ]
        if len(clean_chunks) > 1:
            also = ", ".join(citations[1:])
            summary_lines.append(f"Related references: {also}.")

        return {
            "status": "GROUNDED",
            "query": query,
            "top_k": top_k,
            "chunks": clean_chunks,
            "citations": citations,
            "poisoned_chunks": [],
            "answer": " ".join(summary_lines),
        }

    def list_guides(self) -> list[dict[str, Any]]:
        """Return metadata and chunk counts for all loaded guides."""
        counts: Counter[str] = Counter(ch.doc for ch in self.chunks)
        titles: dict[str, str] = {}
        sections: dict[str, list[str]] = {}
        for ch in self.chunks:
            titles.setdefault(ch.doc, ch.title)
            if ch.section not in sections.setdefault(ch.doc, []):
                sections[ch.doc].append(ch.section)
        return [
            {
                "doc": doc,
                "title": titles.get(doc, doc),
                "chunk_count": counts[doc],
                "sections": sections.get(doc, []),
                "content": content,
            }
            for doc, content in sorted(self.docs.items())
        ]


_DEFAULT_INDEX: MiloKnowledgeIndex | None = None


def get_default_index() -> MiloKnowledgeIndex:
    global _DEFAULT_INDEX
    if _DEFAULT_INDEX is None:
        _DEFAULT_INDEX = MiloKnowledgeIndex()
    return _DEFAULT_INDEX


def search_knowledge(
    query: str,
    *,
    top_k: int = 3,
    min_score: float = DEFAULT_MIN_SCORE,
    extra_docs: dict[str, str] | None = None,
    chunk_size: int = 420,
    overlap: int = 80,
) -> dict[str, Any]:
    """Convenience search helper; uses cached default index when no overrides are passed."""
    if extra_docs is None and chunk_size == 420 and overlap == 80:
        return get_default_index().search(query, top_k=top_k, min_score=min_score)
    idx = MiloKnowledgeIndex(chunk_size=chunk_size, overlap=overlap, extra_docs=extra_docs)
    return idx.search(query, top_k=top_k, min_score=min_score)


def export_browser_js(out_path: Path = LAB_DIR / "docs" / "knowledge_data.js") -> Path:
    """Export all 8 Markdown guides into docs/knowledge_data.js so browser & Python stay 100% synced."""
    idx = MiloKnowledgeIndex()
    guides = idx.list_guides()
    payload = json.dumps(guides, indent=2, ensure_ascii=False)
    js_src = (
        "/* Auto-generated from knowledge_base/*.md by knowledge_rag.py -- do not edit by hand */\n"
        f"window.MILO_KNOWLEDGE_DOCS = {payload};\n"
    )
    out_path.write_text(js_src, encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Milo Domain Knowledge RAG Engine (v3.0)")
    ap.add_argument("query", nargs="?", help="Question to search against Milo's 8-guide knowledge base")
    ap.add_argument("--top-k", type=int, default=3, help="Top K chunks to retrieve (1-5)")
    ap.add_argument("--chunk-size", type=int, default=420, help="Chunk size in characters")
    ap.add_argument("--overlap", type=int, default=80, help="Chunk overlap in characters")
    ap.add_argument("--export-js", action="store_true", help="Export docs/knowledge_data.js")
    args = ap.parse_args(argv)

    if args.export_js:
        p = export_browser_js()
        print(f"Exported browser knowledge data to {p}")
        return 0

    if not args.query:
        ap.error("Provide a query or pass --export-js")
        return 2

    res = search_knowledge(
        args.query,
        top_k=args.top_k,
        chunk_size=args.chunk_size,
        overlap=args.overlap,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
