"""Anti-Hallucination Citation Gate verifying tokens against SQLite Evidence Grid + Reference Catalogue."""
from __future__ import annotations

import re
from typing import Any

from app.services.evidence.store import find_evidence_by_identifier
from app.services.reference_catalogue import get_active_reference_catalogue, verify_citation

_SOURCE_ID_RE = re.compile(r"\[source_id:\s*([^\]]{2,100})\]", re.IGNORECASE)
_PEER_REF_RE = re.compile(
    r"^(?:R[1-4]:[A-Za-z0-9_-]+|(?:RO|MO|SO|SV|SG|PP|PC|MD|NP|PT|SW|PH)-\d{2}|\d+)$",
    re.IGNORECASE,
)


def normalize_source_id(raw: str) -> str:
    """Strip whitespace, surrounding brackets, and any leading source_id: prefix."""
    s = str(raw or "").strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1].strip()
    s = re.sub(r"^(?:source_id|source|ref|citation)\s*:\s*", "", s, flags=re.IGNORECASE).strip()
    return s
_PMID_RE = re.compile(r"\bPMID\s{0,2}[:#]?\s{0,2}(\d{6,9})\b", re.IGNORECASE)
_NCT_RE = re.compile(r"\b(NCT\d{8})\b", re.IGNORECASE)
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[A-Za-z0-9._;()/-]{2,100})\b")


def extract_citation_tokens(text: str) -> list[dict[str, str]]:
    """Extract [source_id: ...], PMID, NCT, and DOI tokens using linear-time regexes."""
    if not text:
        return []
    raw_pairs: list[tuple[str, str]] = []
    for m in _SOURCE_ID_RE.finditer(text):
        norm_sid = normalize_source_id(m.group(1))
        if norm_sid:
            raw_pairs.append(("source_id", norm_sid))
    for m in _PMID_RE.finditer(text):
        raw_pairs.append(("pmid", m.group(1).strip()))
    for m in _NCT_RE.finditer(text):
        raw_pairs.append(("nct_id", m.group(1).strip().upper()))
    for m in _DOI_RE.finditer(text):
        raw_pairs.append(("doi", m.group(1).strip().rstrip(".,;)")))

    tokens: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for ttype, val in raw_pairs:
        if (
            not val
            or val.strip(".").lower() in ("", "source_id", "placeholder", "none", "n/a")
            or (ttype == "source_id" and _PEER_REF_RE.match(val.strip()))
        ):
            continue
        key = (ttype, val.upper())
        if key not in seen:
            seen.add(key)
            tokens.append({"token_type": ttype, "value": val})
    return tokens


def verify_citations_against_grid(
    text: str,
    allowed_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Verify every extracted citation token against SQLite evidence_items and ReferenceCatalogue."""
    tokens = extract_citation_tokens(text)
    allowed_up = {a.strip().upper() for a in (allowed_ids or set()) if a and a.strip()}
    catalogue = get_active_reference_catalogue()

    verified: list[dict[str, str]] = []
    unverified: list[dict[str, str]] = []
    hallucination_flags: list[str] = []

    for tok in tokens:
        val = normalize_source_id(tok["value"]) if tok["token_type"] == "source_id" else tok["value"]
        val_up = val.upper()
        if val_up in allowed_up:
            verified.append({**tok, "resolved_via": "allowed_ids"})
        elif find_evidence_by_identifier(val) is not None:
            verified.append({**tok, "resolved_via": "evidence_grid"})
        elif verify_citation(val, catalogue=catalogue):
            verified.append({**tok, "resolved_via": "reference_catalogue"})
        elif val.endswith("…") or val.endswith("..."):
            prefix = val.rstrip("…. ").upper()
            matches = [
                e.source_id
                for e in catalogue
                if len(prefix) >= 6 and e.source_id.upper().startswith(prefix)
            ]
            if len(matches) == 1:
                verified.append({**tok, "value": matches[0], "resolved_via": "ellipsis_prefix_match"})
            else:
                unverified.append(tok)
                hallucination_flags.append(f"UNVERIFIED_{tok['token_type'].upper()}:{val}")
        else:
            unverified.append(tok)
            hallucination_flags.append(f"UNVERIFIED_{tok['token_type'].upper()}:{val}")

    total = len(tokens)
    rate = round(len(verified) / total, 4) if total > 0 else 1.0
    return {
        "verified_citations": verified,
        "unverified_citations": unverified,
        "hallucination_flags": hallucination_flags,
        "verification_rate": rate,
        "total_detected": total,
    }
