"""Idempotent backfill of BM25 `text_lemmatized` payloads and entity-store links."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any, Dict, List, Tuple

import sys
from pathlib import Path

_SERVER_DIR = str(Path(__file__).resolve().parents[1])
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

import main  # noqa: F401 - initializes runtime state from environment
import temporal
from mem0.memory.main import _vector_store_list_rows
from mem0.utils.entity_extraction import extract_entities_batch
from mem0.utils.lemmatization import lemmatize_for_bm25
from server_state import get_memory_instance

SEARCH_CHUNK_SIZE = 100
INSERT_CHUNK_SIZE = 200


def _scope_filters_from_payload(payload: Dict[str, Any]) -> Tuple[Tuple[str, str], ...]:
    return tuple((k, str(payload[k])) for k in ("user_id", "agent_id", "run_id") if payload.get(k))


def backfill_bm25_lemmas(m, rows: List[Any]) -> int:
    """Recompute `text_lemmatized` for all existing memories when stale or missing."""
    updated = 0
    for row in rows:
        payload = dict(getattr(row, "payload", None) or {})
        text = payload.get("data")
        if not isinstance(text, str) or not text.strip():
            continue
        new_lemma = lemmatize_for_bm25(text)
        if new_lemma != payload.get("text_lemmatized"):
            payload["text_lemmatized"] = new_lemma
            m.vector_store.update(vector_id=row.id, payload=payload)
            updated += 1
    return updated


def backfill_entities_for_scope(m, scope_filters: Dict[str, str], scope_rows: List[Any]) -> Dict[str, int]:
    """Extract, embed, and link entities for one `(user_id, agent_id, run_id)` scope."""
    texts = [str((r.payload or {}).get("data") or "") for r in scope_rows]
    all_entities = extract_entities_batch(texts)

    global_entities: Dict[str, List[Any]] = {}
    for idx, row in enumerate(scope_rows):
        entities = all_entities[idx] if idx < len(all_entities) else []
        for entity_type, entity_text in entities:
            key = m._normalize_entity_text(entity_text)
            if not key:
                continue
            if key in global_entities:
                global_entities[key][2].add(str(row.id))
            else:
                global_entities[key] = [entity_type, entity_text, {str(row.id)}]

    if not global_entities:
        return {"unique_entities": 0, "inserted": 0, "updated": 0}

    ordered_keys = list(global_entities.keys())
    entity_texts = [global_entities[k][1] for k in ordered_keys]
    embeddings = m.embedding_model.embed_batch(entity_texts, "add")

    exact_matches = m._existing_entities_by_text(scope_filters)
    to_insert_vectors: List[List[float]] = []
    to_insert_ids: List[str] = []
    to_insert_payloads: List[Dict[str, Any]] = []
    updated_count = 0

    for offset in range(0, len(ordered_keys), SEARCH_CHUNK_SIZE):
        chunk_keys = ordered_keys[offset : offset + SEARCH_CHUNK_SIZE]
        chunk_texts = entity_texts[offset : offset + SEARCH_CHUNK_SIZE]
        chunk_vecs = embeddings[offset : offset + SEARCH_CHUNK_SIZE]
        existing_matches = m.entity_store.search_batch(
            queries=chunk_texts,
            vectors_list=chunk_vecs,
            top_k=1,
            filters=scope_filters,
        )

        for j, key in enumerate(chunk_keys):
            entity_type, entity_text, memory_ids = global_entities[key]
            matches = existing_matches[j] if j < len(existing_matches) else []
            semantic_match = matches[0] if matches and matches[0].score >= 0.95 else None
            match = exact_matches.get(key) or semantic_match

            if match:
                payload = dict(match.payload or {})
                linked = set(payload.get("linked_memory_ids", []))
                if not memory_ids.issubset(linked):
                    payload["linked_memory_ids"] = sorted(linked | memory_ids)
                    m.entity_store.update(vector_id=match.id, vector=None, payload=payload)
                    updated_count += 1
            else:
                to_insert_vectors.append(chunk_vecs[j])
                to_insert_ids.append(str(uuid.uuid4()))
                to_insert_payloads.append({
                    "data": entity_text,
                    "entity_type": entity_type,
                    "linked_memory_ids": sorted(memory_ids),
                    **scope_filters,
                })

    for offset in range(0, len(to_insert_vectors), INSERT_CHUNK_SIZE):
        m.entity_store.insert(
            vectors=to_insert_vectors[offset : offset + INSERT_CHUNK_SIZE],
            ids=to_insert_ids[offset : offset + INSERT_CHUNK_SIZE],
            payloads=to_insert_payloads[offset : offset + INSERT_CHUNK_SIZE],
        )

    return {
        "unique_entities": len(ordered_keys),
        "inserted": len(to_insert_vectors),
        "updated": updated_count,
    }


def main_cli() -> None:
    m = get_memory_instance()
    rows = _vector_store_list_rows(m.vector_store.list(top_k=10000))
    lemmas_updated = backfill_bm25_lemmas(m, rows)

    by_scope: Dict[Tuple[Tuple[str, str], ...], List[Any]] = defaultdict(list)
    for row in rows:
        payload = getattr(row, "payload", None) or {}
        if not payload.get("data"):
            continue
        scope_key = _scope_filters_from_payload(payload)
        if scope_key:
            by_scope[scope_key].append(row)

    total_stats = {"unique_entities": 0, "inserted": 0, "updated": 0}
    for scope_key, scope_rows in by_scope.items():
        stats = backfill_entities_for_scope(m, dict(scope_key), scope_rows)
        for k in total_stats:
            total_stats[k] += stats[k]

    temporal_targets: List[Tuple[str, str, str | None]] = []
    for row in rows:
        payload = getattr(row, "payload", None) or {}
        text = str(payload.get("data") or "").strip()
        if not text:
            continue
        if isinstance(payload.get("temporal"), dict):
            continue
        ref = payload.get("updated_at") or payload.get("created_at")
        temporal_targets.append((str(row.id), text, str(ref) if ref else None))

    temporal_updated = 0
    if temporal.TEMPORAL_ENABLED and temporal_targets:
        for idx in range(0, len(temporal_targets), temporal.TEMPORAL_BATCH_SIZE):
            chunk = temporal_targets[idx : idx + temporal.TEMPORAL_BATCH_SIZE]
            extracted = temporal.extract_temporal_batch(chunk)
            for mem_id, _, _ in chunk:
                tdata = extracted.get(mem_id)
                if tdata and temporal.assign_temporal_to_memory(mem_id, tdata):
                    temporal_updated += 1

    erows = _vector_store_list_rows(m.entity_store.list(top_k=10000))
    print(
        "Backfill done: memories=%d, lemmas_updated=%d, unique_entities=%d, inserted=%d, updated=%d, entity_store_total=%d, temporal_updated=%d" % (
            len(rows),
            lemmas_updated,
            total_stats["unique_entities"],
            total_stats["inserted"],
            total_stats["updated"],
            len(erows),
            temporal_updated,
        )
    )


if __name__ == "__main__":
    main_cli()
