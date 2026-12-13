"""Length guard for verbatim memories and semantic deduplication / update reconciliation."""

import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from memory_utils import normalize_category_list, normalize_project_name
from server_state import get_memory_instance

from mem0.memory.utils import extract_json, remove_code_blocks

MAX_VERBATIM_CHARS = int(os.environ.get("MEM0_MAX_VERBATIM_CHARS", "800"))
SEMANTIC_DEDUP_ENABLED = os.environ.get("MEM0_SEMANTIC_DEDUP", "true").lower() in ("1", "true", "yes", "on")
SEMANTIC_DEDUP_THRESHOLD = float(os.environ.get("MEM0_DEDUP_THRESHOLD", "0.40"))
SEMANTIC_DEDUP_TOP_K = int(os.environ.get("MEM0_DEDUP_TOP_K", "5"))


def validate_verbatim_length(messages: List[Dict[str, Any]], infer: Optional[bool]) -> None:
    """Reject oversized verbatim payloads (infer=false) with HTTP 400 and actionable guidance."""
    effective_infer = True if infer is None else bool(infer)
    if effective_infer or MAX_VERBATIM_CHARS <= 0:
        return

    non_system = [str(m.get("content") or "") for m in messages if m.get("role") != "system"]
    total_chars = sum(len(c.strip()) for c in non_system)
    if total_chars > MAX_VERBATIM_CHARS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Verbatim memory (infer=false) is limited to {MAX_VERBATIM_CHARS} characters "
                f"(got {total_chars}). Split into concise 1-3 sentence atomic facts, store "
                "detailed specs/logs in the project's repository docs, or pass infer=true."
            ),
        )


def _search_similar_candidates(
    text: str,
    scope_filters: Dict[str, Any],
    exclude_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    if not scope_filters:
        return []
    fetch_k = SEMANTIC_DEDUP_TOP_K + (2 if exclude_id else 0)
    res = get_memory_instance().search(
        query=text,
        filters=scope_filters,
        top_k=fetch_k,
        threshold=SEMANTIC_DEDUP_THRESHOLD,
    )
    raw = res.get("results", []) if isinstance(res, dict) else (res if isinstance(res, list) else [])
    candidates = [
        item for item in raw
        if item.get("id") and item.get("memory") and str(item.get("id")) != str(exclude_id or "")
    ]
    return candidates[:SEMANTIC_DEDUP_TOP_K]


def _decide_reconciliation(
    new_text: str,
    new_project: str,
    candidates: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Ask the configured LLM whether `new_text` is SKIP, UPDATE, or ADD relative to `candidates`."""
    cand_payload = [
        {
            "index": idx,
            "project": normalize_project_name((c.get("metadata") or {}).get("project")) or None,
            "text": c.get("memory"),
        }
        for idx, c in enumerate(candidates)
    ]

    system_prompt = (
        "You deduplicate and reconcile long-term memories. Compare a NEW memory against EXISTING candidates.\n"
        "Choose exactly one action:\n"
        '- "SKIP": NEW states the same fact or preference as an existing candidate (even if reworded) with no new information.\n'
        '- "UPDATE": NEW updates, corrects, supersedes (e.g. new IP, new port, new version, changed decision), or adds important details to one existing candidate. '
        "Provide `target_index` (integer index from EXISTING candidates) and `merged_text` (a single concise self-contained fact combining the up-to-date truth without stale info).\n"
        '- "ADD": NEW is a genuinely distinct fact not covered by or contradicting any candidate (or belongs to a different project).\n'
        'Return ONLY valid JSON: {"action": "SKIP"|"UPDATE"|"ADD", "target_index": 0, "merged_text": "..."}'
    )
    user_prompt = (
        f"NEW memory (project={new_project or 'none'}):\n{new_text}\n\n"
        f"EXISTING candidates:\n{json.dumps(cand_payload, ensure_ascii=False)}"
    )

    llm = get_memory_instance().llm
    raw_resp = llm.generate_response(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
    )
    cleaned = remove_code_blocks(raw_resp or "").strip()
    try:
        parsed = json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        parsed = json.loads(extract_json(cleaned), strict=False)

    if not isinstance(parsed, dict):
        return {"action": "ADD"}

    action = str(parsed.get("action") or "ADD").upper().strip()
    if action not in ("SKIP", "UPDATE", "ADD"):
        return {"action": "ADD"}

    if action == "ADD":
        return {"action": "ADD"}

    raw_idx = parsed.get("target_index")
    try:
        idx = int(raw_idx)
    except (TypeError, ValueError):
        return {"action": "ADD"}
    if isinstance(raw_idx, bool) or idx < 0 or idx >= len(candidates):
        return {"action": "ADD"}

    target = candidates[idx]
    merged_text = str(parsed.get("merged_text") or "").strip()
    if action == "UPDATE" and not merged_text:
        merged_text = new_text

    return {
        "action": action,
        "target_id": str(target["id"]),
        "target_memory": str(target["memory"]),
        "target_metadata": dict(target.get("metadata") or {}),
        "merged_text": merged_text,
    }


def _merge_extra_metadata(existing_meta: Dict[str, Any], new_meta: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not new_meta:
        return None
    merged: Dict[str, Any] = {}
    for k, v in new_meta.items():
        if v is None:
            continue
        if k == "categories":
            combined = normalize_category_list([*(existing_meta.get("categories") or []), *(normalize_category_list(v))])
            if combined:
                merged["categories"] = combined
        else:
            merged[k] = v
    return merged or None


def reconcile_fact(
    text: str,
    scope_filters: Dict[str, Any],
    metadata: Optional[Dict[str, Any]] = None,
    exclude_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Check `text` against similar existing memories and return SKIP/UPDATE/ADD decision."""
    if not SEMANTIC_DEDUP_ENABLED or not text.strip():
        return {"action": "ADD"}

    new_project = normalize_project_name((metadata or {}).get("project"))
    try:
        candidates = _search_similar_candidates(text, scope_filters, exclude_id=exclude_id)
        if not candidates:
            return {"action": "ADD"}
        decision = _decide_reconciliation(text, new_project, candidates)
        logging.info("Semantic dedup decision=%s target=%s for %r", decision.get("action"), decision.get("target_id"), text[:80])
        if decision["action"] in ("SKIP", "UPDATE"):
            decision["merged_metadata"] = _merge_extra_metadata(decision.get("target_metadata") or {}, metadata)
        return decision
    except Exception:
        logging.warning("Semantic deduplication check failed; falling back to ADD", exc_info=True)
        return {"action": "ADD"}


def apply_metadata_to_existing(memory_id: str, metadata: Dict[str, Any]) -> None:
    """Persist merged metadata onto an existing vector row without re-embedding text."""
    if not metadata:
        return
    store = get_memory_instance().vector_store
    existing = store.get(vector_id=memory_id)
    if existing is None:
        return
    payload = dict(getattr(existing, "payload", None) or {})
    payload.update(metadata)
    store.update(vector_id=memory_id, payload=payload)
