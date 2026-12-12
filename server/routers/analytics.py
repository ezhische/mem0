"""Self-hosted analytics aggregated from request logs and stored memories."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal

from auth import require_admin
from db import get_db
from fastapi import APIRouter, Depends, Query
from memory_utils import SCAN_LIMIT, iter_payloads
from models import RequestLog
from pydantic import BaseModel
from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.orm import Session

router = APIRouter(prefix="/analytics", tags=["analytics"])

API_KEY_AUTH_TYPES = ("api_key", "admin_api_key")


class AnalyticsSummary(BaseModel):
    total_requests: int
    error_requests: int
    success_rate: float
    avg_latency_ms: float
    p95_latency_ms: float
    total_memories: int
    unique_users: int
    unique_agents: int
    unique_runs: int


class DailyOperationPoint(BaseModel):
    date: str
    total: int
    errors: int
    avg_latency_ms: float


class DailyMemoryPoint(BaseModel):
    date: str
    count: int


class EndpointMetric(BaseModel):
    method: str
    path: str
    count: int
    errors: int
    avg_latency_ms: float


class BreakdownItem(BaseModel):
    label: str
    count: int


class TopEntityMetric(BaseModel):
    type: Literal["user", "agent", "run"]
    id: str
    total_memories: int


class AnalyticsResponse(BaseModel):
    days: int
    scope: Literal["all", "api_keys"]
    summary: AnalyticsSummary
    operations_by_day: List[DailyOperationPoint]
    memories_by_day: List[DailyMemoryPoint]
    top_endpoints: List[EndpointMetric]
    status_breakdown: List[BreakdownItem]
    auth_breakdown: List[BreakdownItem]
    top_entities: List[TopEntityMetric]


def _build_date_axis(start_date, end_date) -> List[str]:
    dates: List[str] = []
    cur = start_date
    while cur <= end_date:
        dates.append(cur.isoformat())
        cur += timedelta(days=1)
    return dates


@router.get("", response_model=AnalyticsResponse, summary="Get usage and memory analytics")
def get_analytics(
    _auth=Depends(require_admin),
    db: Session = Depends(get_db),
    days: int = Query(default=30, ge=1, le=365),
    scope: Literal["all", "api_keys"] = Query(default="all"),
):
    """Return request metrics from PostgreSQL and memory inventory stats."""
    now = datetime.now(timezone.utc)
    start_dt = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    filters = [RequestLog.created_at >= start_dt]
    if scope == "api_keys":
        filters.append(RequestLog.auth_type.in_(API_KEY_AUTH_TYPES))

    summary_row = db.execute(
        select(
            func.count(RequestLog.id),
            func.coalesce(func.sum(case((RequestLog.status_code >= 400, 1), else_=0)), 0),
            func.coalesce(func.avg(RequestLog.latency_ms), 0.0),
            func.coalesce(func.percentile_cont(0.95).within_group(RequestLog.latency_ms), 0.0),
        ).where(*filters)
    ).one()

    total_requests = int(summary_row[0] or 0)
    error_requests = int(summary_row[1] or 0)
    avg_latency_ms = round(float(summary_row[2] or 0.0), 1)
    p95_latency_ms = round(float(summary_row[3] or 0.0), 1)
    success_rate = round(((total_requests - error_requests) / total_requests) * 100.0, 1) if total_requests else 100.0

    day_col = cast(func.date_trunc("day", RequestLog.created_at), Date)
    daily_rows = db.execute(
        select(
            day_col.label("day"),
            func.count(RequestLog.id),
            func.coalesce(func.sum(case((RequestLog.status_code >= 400, 1), else_=0)), 0),
            func.coalesce(func.avg(RequestLog.latency_ms), 0.0),
        )
        .where(*filters)
        .group_by(day_col)
        .order_by(day_col)
    ).all()
    daily_map = {
        row[0].isoformat(): DailyOperationPoint(
            date=row[0].isoformat(),
            total=int(row[1]),
            errors=int(row[2]),
            avg_latency_ms=round(float(row[3] or 0.0), 1),
        )
        for row in daily_rows
        if row[0] is not None
    }

    date_axis = _build_date_axis(start_dt.date(), now.date())
    operations_by_day = [
        daily_map.get(d, DailyOperationPoint(date=d, total=0, errors=0, avg_latency_ms=0.0)) for d in date_axis
    ]

    endpoint_rows = db.execute(
        select(
            RequestLog.method,
            RequestLog.path,
            func.count(RequestLog.id).label("cnt"),
            func.coalesce(func.sum(case((RequestLog.status_code >= 400, 1), else_=0)), 0),
            func.coalesce(func.avg(RequestLog.latency_ms), 0.0),
        )
        .where(*filters)
        .group_by(RequestLog.method, RequestLog.path)
        .order_by(func.count(RequestLog.id).desc())
        .limit(10)
    ).all()
    top_endpoints = [
        EndpointMetric(
            method=row[0],
            path=row[1],
            count=int(row[2]),
            errors=int(row[3]),
            avg_latency_ms=round(float(row[4] or 0.0), 1),
        )
        for row in endpoint_rows
    ]

    status_group_expr = case(
        (RequestLog.status_code < 300, "2xx"),
        (RequestLog.status_code < 400, "3xx"),
        (RequestLog.status_code < 500, "4xx"),
        else_="5xx",
    )
    status_rows = db.execute(
        select(status_group_expr.label("grp"), func.count(RequestLog.id))
        .where(*filters)
        .group_by("grp")
        .order_by("grp")
    ).all()
    status_breakdown = [BreakdownItem(label=str(row[0]), count=int(row[1])) for row in status_rows]

    auth_rows = db.execute(
        select(RequestLog.auth_type, func.count(RequestLog.id))
        .where(*filters)
        .group_by(RequestLog.auth_type)
        .order_by(func.count(RequestLog.id).desc())
    ).all()
    auth_breakdown = [BreakdownItem(label=str(row[0]), count=int(row[1])) for row in auth_rows]

    payloads: List[Dict[str, Any]] = iter_payloads(limit=SCAN_LIMIT)
    users = set()
    agents = set()
    runs = set()
    entity_counts: Dict[tuple[Literal["user", "agent", "run"], str], int] = defaultdict(int)
    memories_day_counts: Dict[str, int] = defaultdict(int)
    min_date_str = date_axis[0]

    for payload in payloads:
        for entity_type, field, bucket in (
            ("user", "user_id", users),
            ("agent", "agent_id", agents),
            ("run", "run_id", runs),
        ):
            val = payload.get(field)
            if val:
                s_val = str(val)
                bucket.add(s_val)
                entity_counts[(entity_type, s_val)] += 1

        created_raw = payload.get("created_at")
        if created_raw:
            day_key = str(created_raw)[:10]
            if day_key >= min_date_str:
                memories_day_counts[day_key] += 1

    memories_by_day = [DailyMemoryPoint(date=d, count=memories_day_counts.get(d, 0)) for d in date_axis]
    top_entities = [
        TopEntityMetric(type=etype, id=eid, total_memories=cnt)
        for (etype, eid), cnt in sorted(entity_counts.items(), key=lambda x: x[1], reverse=True)[:10]
    ]

    return AnalyticsResponse(
        days=days,
        scope=scope,
        summary=AnalyticsSummary(
            total_requests=total_requests,
            error_requests=error_requests,
            success_rate=success_rate,
            avg_latency_ms=avg_latency_ms,
            p95_latency_ms=p95_latency_ms,
            total_memories=len(payloads),
            unique_users=len(users),
            unique_agents=len(agents),
            unique_runs=len(runs),
        ),
        operations_by_day=operations_by_day,
        memories_by_day=memories_by_day,
        top_endpoints=top_endpoints,
        status_breakdown=status_breakdown,
        auth_breakdown=auth_breakdown,
        top_entities=top_entities,
    )
