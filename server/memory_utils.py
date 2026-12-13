"""Shared helpers for reading, serializing, and filtering vector-store memory rows."""

from typing import Any, Dict, List, Optional

from server_state import get_memory_instance

ALL_MEMORIES_LIMIT = 1000
SCAN_LIMIT = 10_000
RESERVED_PAYLOAD_KEYS = {
    "data",
    "user_id",
    "agent_id",
    "run_id",
    "hash",
    "created_at",
    "updated_at",
    "expiration_date",
}


def list_vector_rows(limit: int = ALL_MEMORIES_LIMIT) -> List[Any]:
    """Return raw vector store rows up to `limit`."""
    results = get_memory_instance().vector_store.list(top_k=limit)
    if results and isinstance(results, list) and isinstance(results[0], list):
        return results[0]
    return results or []


def serialize_memory(row: Any) -> Dict[str, Any]:
    """Serialize a vector store row into the REST API memory shape."""
    payload = getattr(row, "payload", None) or {}
    return {
        "id": getattr(row, "id", None),
        "memory": payload.get("data"),
        "user_id": payload.get("user_id"),
        "agent_id": payload.get("agent_id"),
        "run_id": payload.get("run_id"),
        "hash": payload.get("hash"),
        "expiration_date": payload.get("expiration_date"),
        "metadata": {k: v for k, v in payload.items() if k not in RESERVED_PAYLOAD_KEYS},
        "created_at": payload.get("created_at"),
        "updated_at": payload.get("updated_at"),
    }


def list_all_memories(limit: int = ALL_MEMORIES_LIMIT) -> Dict[str, Any]:
    """Return serialized memories matching the `/memories` list envelope."""
    return {"results": [serialize_memory(row) for row in list_vector_rows(limit=limit)]}


def iter_payloads(limit: int = SCAN_LIMIT) -> List[Dict[str, Any]]:
    """Return raw payload dicts for vector store rows up to `limit`."""
    return [getattr(row, "payload", None) or {} for row in list_vector_rows(limit=limit)]


def normalize_category_list(raw: Any) -> List[str]:
    """Extract a deduplicated list of non-empty category strings."""
    if not raw:
        return []
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = [str(item) for item in raw if item is not None]
    else:
        return []
    seen = set()
    cleaned: List[str] = []
    for item in items:
        val = item.strip()
        if val and val.lower() not in seen:
            seen.add(val.lower())
            cleaned.append(val)
    return cleaned


def normalize_project_name(raw: Any) -> str:
    """Normalize an optional metadata.project string."""
    if raw is None:
        return ""
    return str(raw).strip()


def filter_memories(
    items: List[Dict[str, Any]],
    *,
    categories: Optional[List[str]] = None,
    project: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Filter serialized memory dicts by category names and/or `metadata.project`."""
    cat_targets = {c.strip().lower() for c in (categories or []) if c and c.strip()}
    include_uncategorized = "__uncategorized__" in cat_targets
    target_cat_names = cat_targets - {"__uncategorized__"}

    proj_target = normalize_project_name(project).lower()
    filter_unassigned_project = proj_target == "__none__"

    if not cat_targets and not proj_target:
        return items[:limit] if limit is not None else items

    filtered: List[Dict[str, Any]] = []
    for item in items:
        meta = item.get("metadata") or {}

        if cat_targets:
            item_cats = {c.lower() for c in normalize_category_list(meta.get("categories"))}
            cat_match = (include_uncategorized and not item_cats) or (
                target_cat_names and bool(item_cats & target_cat_names)
            )
            if not cat_match:
                continue

        if proj_target:
            item_proj = normalize_project_name(meta.get("project")).lower()
            if filter_unassigned_project:
                if item_proj:
                    continue
            elif item_proj != proj_target:
                continue

        filtered.append(item)
        if limit is not None and len(filtered) >= limit:
            break
    return filtered


def filter_memories_by_categories(
    items: List[Dict[str, Any]],
    categories: List[str],
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Filter memory dicts by category names or `__uncategorized__`."""
    return filter_memories(items, categories=categories, limit=limit)
