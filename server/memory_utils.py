"""Shared helpers for reading and serializing raw vector-store memory rows."""

from typing import Any, Dict, List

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
