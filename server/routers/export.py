"""Memory export endpoints (JSON, JSONL, CSV)."""

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from auth import verify_auth
from errors import upstream_error
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from memory_utils import SCAN_LIMIT, filter_memories, list_all_memories
from server_state import get_memory_instance

router = APIRouter(prefix="/export", tags=["export"])

ExportFormat = Literal["json", "csv", "jsonl"]

CSV_COLUMNS = [
    "id",
    "memory",
    "user_id",
    "agent_id",
    "run_id",
    "metadata",
    "expiration_date",
    "created_at",
    "updated_at",
]


def _normalize_memory_record(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": item.get("id") or "",
        "memory": item.get("memory") or "",
        "user_id": item.get("user_id") or "",
        "agent_id": item.get("agent_id") or "",
        "run_id": item.get("run_id") or "",
        "metadata": item.get("metadata") or {},
        "expiration_date": item.get("expiration_date") or "",
        "created_at": item.get("created_at") or "",
        "updated_at": item.get("updated_at") or "",
    }


def _is_expired(expiration_date: Optional[str], today_iso: str) -> bool:
    if not expiration_date:
        return False
    return str(expiration_date)[:10] < today_iso


def _fetch_memories(
    *,
    user_id: Optional[str],
    agent_id: Optional[str],
    run_id: Optional[str],
    category: Optional[str],
    project: Optional[str],
    limit: int,
    show_expired: bool,
) -> List[Dict[str, Any]]:
    filters = {k: v for k, v in {"user_id": user_id, "agent_id": agent_id, "run_id": run_id}.items() if v}
    fetch_limit = max(limit, SCAN_LIMIT) if (category or project) else limit
    if filters:
        result = get_memory_instance().get_all(filters=filters, top_k=fetch_limit, show_expired=show_expired)
        raw = result.get("results", []) if isinstance(result, dict) else []
    else:
        raw = list_all_memories(limit=fetch_limit).get("results", [])
        if not show_expired:
            today_iso = datetime.now(timezone.utc).date().isoformat()
            raw = [row for row in raw if not _is_expired(row.get("expiration_date"), today_iso)]
    normalized = [_normalize_memory_record(row) for row in raw]
    if category or project:
        normalized = filter_memories(
            normalized,
            categories=[category] if category else None,
            project=project,
            limit=limit,
        )
    return normalized


def _render_csv(records: List[Dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for rec in records:
        row = dict(rec)
        row["metadata"] = json.dumps(row["metadata"], ensure_ascii=False) if row["metadata"] else ""
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


@router.get("", summary="Export memories")
def export_memories(
    request: Request,
    format: ExportFormat = Query(default="json"),
    user_id: Optional[str] = Query(default=None),
    agent_id: Optional[str] = Query(default=None),
    run_id: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    project: Optional[str] = Query(default=None),
    limit: int = Query(default=SCAN_LIMIT, ge=1, le=50_000),
    show_expired: bool = Query(default=False),
    download: bool = Query(default=True),
    _auth=Depends(verify_auth),
):
    """Export stored memories as JSON, JSONL, or CSV. Listing all entities requires admin role."""
    if not any([user_id, agent_id, run_id]):
        auth_type = getattr(request.state, "auth_type", "none")
        if _auth is not None and _auth.role != "admin" and auth_type not in {"admin_api_key", "disabled"}:
            raise HTTPException(status_code=403, detail="Admin role required to export all memories.")

    try:
        records = _fetch_memories(
            user_id=user_id,
            agent_id=agent_id,
            run_id=run_id,
            category=category,
            project=project,
            limit=limit,
            show_expired=show_expired,
        )
    except HTTPException:
        raise
    except Exception:
        raise upstream_error()

    exported_at = datetime.now(timezone.utc)
    stamp = exported_at.strftime("%Y%m%d-%H%M%S")
    active_filters = {k: v for k, v in {"user_id": user_id, "agent_id": agent_id, "run_id": run_id, "category": category, "project": project}.items() if v}

    if format == "csv":
        content = _render_csv(records)
        media_type = "text/csv; charset=utf-8"
        filename = f"mem0-export-{stamp}.csv"
    elif format == "jsonl":
        lines = "\n".join(json.dumps(rec, ensure_ascii=False, default=str) for rec in records)
        content = (lines + ("\n" if lines else "")).encode("utf-8")
        media_type = "application/x-ndjson; charset=utf-8"
        filename = f"mem0-export-{stamp}.jsonl"
    else:
        payload = {
            "exported_at": exported_at.isoformat(),
            "total": len(records),
            "filters": active_filters,
            "memories": records,
        }
        content = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        media_type = "application/json; charset=utf-8"
        filename = f"mem0-export-{stamp}.json"

    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(content=content, media_type=media_type, headers=headers)
