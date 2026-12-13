"""Temporal metadata extraction (write-time) and time-aware query reranking (read-time)."""

from __future__ import annotations

import calendar
import json
import logging
import math
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from server_state import get_memory_instance

from mem0.memory.utils import extract_json, remove_code_blocks

TEMPORAL_ENABLED = os.environ.get("MEM0_TEMPORAL_ENABLED", "true").lower() in ("1", "true", "yes", "on")
TEMPORAL_BOOST_WEIGHT = float(os.environ.get("MEM0_TEMPORAL_BOOST_WEIGHT", "0.25"))
TEMPORAL_BATCH_SIZE = 5

_VALID_TYPES = {"state", "event", "plan", "preference", "relationship", "absence"}
_VALID_STATUSES = {"ongoing", "completed", "upcoming"}
_VALID_PRECISIONS = {"day", "month", "year", "approximate", "none"}

_RU_MONTHS = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}

_EN_MONTHS = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

_UPCOMING_RE = re.compile(
    r"\b(?:план\w*|планиру\w*|предзаказ\w*|будущ\w*|собира\w*|предстоит|скоро|в\s+следующем|через\s+\d+|"
    r"plan\w*|upcoming|future|preorder\w*|pre-order\w*|next\s+(?:week|month|year))\b",
    re.IGNORECASE,
)
_CURRENT_RE = re.compile(
    r"\b(?:сейчас|текущ\w*|актуальн\w*|на\s+данный\s+момент|последн(?:ее|ий|яя)\s+(?:состояние|статус|версия)|"
    r"теперь|на\s+сегодня|currently|current|latest|right\s+now|as\s+of\s+now|now)\b",
    re.IGNORECASE,
)
_PAST_RE = re.compile(
    r"\b(?:раньше|ранее|предыдущ\w*|до\s+этого|в\s+прошлом|когда\s+впервые|было\s+раньше|изначально|"
    r"previously|earlier|used\s+to|former\w*|when\s+did|past|last\s+time)\b",
    re.IGNORECASE,
)


def _parse_iso_date(value: Any) -> Optional[date]:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        pass
    if re.fullmatch(r"\d{4}-\d{2}", raw):
        try:
            return date.fromisoformat(f"{raw}-01")
        except ValueError:
            return None
    if re.fullmatch(r"\d{4}", raw):
        return date(int(raw), 1, 1)
    return None


def _month_bounds(year: int, month: int) -> Tuple[date, date]:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _normalize_temporal_record(raw: Any, anchor_date: Optional[date] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None

    mtype = str(raw.get("type") or "state").strip().lower()
    if mtype not in _VALID_TYPES:
        mtype = "state"

    status = str(raw.get("status") or "ongoing").strip().lower()
    if status not in _VALID_STATUSES:
        status = "ongoing"

    precision = str(raw.get("precision") or "none").strip().lower()
    if precision not in _VALID_PRECISIONS:
        precision = "none"

    start_raw = raw.get("event_start")
    end_raw = raw.get("event_end")
    start_dt = _parse_iso_date(start_raw)
    end_dt = _parse_iso_date(end_raw)

    if isinstance(start_raw, str) and re.fullmatch(r"\d{4}-\d{2}", start_raw.strip()) and end_dt is None and start_dt:
        start_dt, end_dt = _month_bounds(start_dt.year, start_dt.month)
        if precision == "none":
            precision = "month"
    elif isinstance(start_raw, str) and re.fullmatch(r"\d{4}", start_raw.strip()) and end_dt is None and start_dt:
        start_dt, end_dt = date(start_dt.year, 1, 1), date(start_dt.year, 12, 31)
        if precision == "none":
            precision = "year"

    if start_dt and not end_dt:
        end_dt = start_dt
    elif end_dt and not start_dt:
        start_dt = end_dt
    elif start_dt and end_dt and end_dt < start_dt:
        start_dt, end_dt = end_dt, start_dt

    if start_dt and precision == "none":
        precision = "day"

    today = anchor_date or datetime.now(timezone.utc).date()
    if status == "ongoing" and start_dt and start_dt > today and mtype == "plan":
        status = "upcoming"

    return {
        "type": mtype,
        "status": status,
        "event_start": start_dt.isoformat() if start_dt else None,
        "event_end": end_dt.isoformat() if end_dt else None,
        "precision": precision,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }


def extract_temporal_batch(items: List[Tuple[str, str, Optional[str]]]) -> Dict[str, Dict[str, Any]]:
    """Extract temporal metadata for `(memory_id, text, reference_date)` tuples via LLM."""
    if not TEMPORAL_ENABLED or not items:
        return {}

    default_ref = datetime.now(timezone.utc).date().isoformat()
    prompt_items = [
        {
            "index": idx,
            "reference_date": (ref_date[:10] if isinstance(ref_date, str) and len(ref_date) >= 10 else default_ref),
            "text": text,
        }
        for idx, (_, text, ref_date) in enumerate(items)
    ]

    system_prompt = (
        "Extract structured temporal metadata for each memory using its `reference_date` (YYYY-MM-DD) "
        "to resolve relative time expressions (e.g. 'yesterday', 'вчера', 'в прошлом месяце', '15 января 2027').\n"
        "For each item return:\n"
        '- "type": one of "state" (current config/status/setup), "event" (dated occurrence/action/release), '
        '"plan" (future plan, intention, preorder), "preference" (stable taste/habit/rule), '
        '"relationship" (people/org ties), "absence" (explicit rejection/non-usage).\n'
        '- "status": "ongoing" (currently true or stable), "completed" (past event or superseded snapshot), '
        '"upcoming" (scheduled in the future relative to reference_date or explicitly future-dated).\n'
        '- "event_start": YYYY-MM-DD (or null if timeless/no date mentioned or implied).\n'
        '- "event_end": YYYY-MM-DD (same as event_start for single day; end of month/year for wider periods; null if timeless).\n'
        '- "precision": "day" | "month" | "year" | "approximate" | "none".\n'
        'Return ONLY valid JSON mapping each item index string ("0", "1", ...) to its object, e.g. '
        '{"0": {"type": "plan", "status": "upcoming", "event_start": "2027-01-15", "event_end": "2027-01-15", "precision": "day"}}.'
    )

    llm = get_memory_instance().llm
    raw = llm.generate_response(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(prompt_items, ensure_ascii=False)},
        ],
        response_format={"type": "json_object"},
    )
    cleaned = remove_code_blocks(raw or "").strip()
    if not cleaned:
        return {}
    try:
        try:
            parsed = json.loads(cleaned, strict=False)
        except json.JSONDecodeError:
            parsed = json.loads(extract_json(cleaned), strict=False)
    except Exception:
        if len(items) > 1:
            mid = len(items) // 2
            return {
                **extract_temporal_batch(items[:mid]),
                **extract_temporal_batch(items[mid:]),
            }
        logging.warning("Failed to parse temporal JSON for memory %s", items[0][0], exc_info=True)
        return {}

    if not isinstance(parsed, dict):
        return {}

    output: Dict[str, Dict[str, Any]] = {}
    missing_items: List[Tuple[str, str, Optional[str]]] = []
    for idx, item in enumerate(items):
        mem_id, _, ref_date = item
        raw_entry = parsed.get(str(idx))
        if raw_entry is None:
            raw_entry = parsed.get(mem_id)
        if raw_entry is None and len(items) == 1 and ("type" in parsed or "status" in parsed):
            raw_entry = parsed
        normalized = _normalize_temporal_record(raw_entry, anchor_date=_parse_iso_date(ref_date))
        if normalized is not None:
            output[mem_id] = normalized
        else:
            missing_items.append(item)

    if len(items) > 1 and missing_items:
        for single in missing_items:
            output.update(extract_temporal_batch([single]))

    return output


def assign_temporal_to_memory(memory_id: str, temporal_data: Dict[str, Any]) -> bool:
    """Persist `metadata.temporal` on an existing vector row without re-embedding text."""
    store = get_memory_instance().vector_store
    existing = store.get(vector_id=memory_id)
    if existing is None:
        return False
    payload = dict(getattr(existing, "payload", None) or {})
    payload["temporal"] = temporal_data
    store.update(vector_id=memory_id, payload=payload)
    return True


def _get_memory_anchor_date(memory_id: str) -> Optional[str]:
    try:
        existing = get_memory_instance().vector_store.get(vector_id=memory_id)
    except Exception:
        return None
    if existing is None:
        return None
    payload = getattr(existing, "payload", None) or {}
    val = payload.get("updated_at") or payload.get("created_at")
    return str(val) if val else None


def auto_extract_temporal_results(results: List[Dict[str, Any]]) -> None:
    """Background task: extract and store temporal metadata for added/updated results."""
    if not TEMPORAL_ENABLED:
        return

    targets: List[Tuple[str, str, Optional[str]]] = []
    for item in results:
        if item.get("event") in ("ADD", "UPDATE") and item.get("id") and item.get("memory"):
            mem_id = str(item["id"])
            ref = item.get("updated_at") or item.get("created_at") or _get_memory_anchor_date(mem_id)
            targets.append((mem_id, str(item["memory"]), str(ref) if ref else None))

    if not targets:
        return

    try:
        for idx in range(0, len(targets), TEMPORAL_BATCH_SIZE):
            chunk = targets[idx : idx + TEMPORAL_BATCH_SIZE]
            extracted = extract_temporal_batch(chunk)
            for mem_id, _, _ in chunk:
                tdata = extracted.get(mem_id)
                if tdata:
                    assign_temporal_to_memory(mem_id, tdata)
    except Exception:
        logging.exception("Background temporal extraction failed")


def auto_extract_temporal_single(memory_id: str, text: str) -> None:
    """Background task: recompute temporal metadata when a memory's text is manually updated."""
    if not TEMPORAL_ENABLED or not memory_id or not text.strip():
        return
    try:
        ref = _get_memory_anchor_date(memory_id)
        extracted = extract_temporal_batch([(memory_id, text, ref)])
        tdata = extracted.get(memory_id)
        if tdata:
            assign_temporal_to_memory(memory_id, tdata)
    except Exception:
        logging.exception("Background single temporal extraction failed for %s", memory_id)


def _match_ru_month(word: str) -> Optional[int]:
    low = word.lower()
    if low in {"май", "мая", "мае"}:
        return 5
    for prefix, mnum in _RU_MONTHS.items():
        if low.startswith(prefix):
            return mnum
    return None


def _extract_query_date_range(query: str, ref_date: date) -> Tuple[Optional[date], Optional[date]]:
    """Extract an explicit or relative date range from `query` without calling any LLM."""
    q = query.strip()
    low = q.lower()

    # 1. Exact YYYY-MM-DD
    m_iso = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", q)
    if m_iso:
        try:
            d = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            return d, d
        except ValueError:
            pass

    # 2. Exact DD.MM.YYYY or DD.MM
    m_dot = re.search(r"\b(\d{1,2})\.(\d{1,2})(?:\.(20\d{2}))?\b", q)
    if m_dot:
        day_i, mon_i = int(m_dot.group(1)), int(m_dot.group(2))
        year_i = int(m_dot.group(3)) if m_dot.group(3) else ref_date.year
        try:
            d = date(year_i, mon_i, day_i)
            return d, d
        except ValueError:
            pass

    # 3. Relative single days / spans
    if re.search(r"\b(?:сегодня|today)\b", low):
        return ref_date, ref_date
    if re.search(r"\b(?:вчера|yesterday)\b", low):
        d = ref_date - timedelta(days=1)
        return d, d
    if re.search(r"\b(?:на\s+этой\s+неделе|this\s+week)\b", low):
        start = ref_date - timedelta(days=ref_date.weekday())
        return start, start + timedelta(days=6)
    if re.search(r"\b(?:на\s+прошлой\s+неделе|last\s+week)\b", low):
        this_mon = ref_date - timedelta(days=ref_date.weekday())
        return this_mon - timedelta(days=7), this_mon - timedelta(days=1)
    if re.search(r"\b(?:в\s+этом\s+месяце|this\s+month)\b", low):
        return _month_bounds(ref_date.year, ref_date.month)
    if re.search(r"\b(?:в\s+прошлом\s+месяце|last\s+month)\b", low):
        prev_last = date(ref_date.year, ref_date.month, 1) - timedelta(days=1)
        return _month_bounds(prev_last.year, prev_last.month)

    m_last_n = re.search(
        r"\b(?:последн\w*|за|last|past)\s+(\d+)\s+(дн\w*|день|недел\w*|месяц\w*|days?|weeks?|months?)\b",
        low,
    )
    if m_last_n:
        count = max(1, min(int(m_last_n.group(1)), 365))
        unit = m_last_n.group(2)
        if unit.startswith(("дн", "ден", "day")):
            return ref_date - timedelta(days=count), ref_date
        if unit.startswith(("недел", "week")):
            return ref_date - timedelta(days=count * 7), ref_date
        return ref_date - timedelta(days=count * 30), ref_date

    # 4. Month name (+ optional year) in Russian or English
    ru_month_pat = (
        r"\b(январ[ьяею]|феврал[ьяею]|март[ае]?|апрел[ьяею]|ма[йяе]|июн[ьяею]|июл[ьяею]|"
        r"август[ае]?|сентябр[ьяею]|октябр[ьяею]|ноябр[ьяею]|декабр[ьяею])"
        r"(?:\s+(20\d{2})(?:\s+год[ау]?)?)?\b"
    )
    m_ru_mon = re.search(ru_month_pat, low)
    if m_ru_mon:
        mnum = _match_ru_month(m_ru_mon.group(1))
        if mnum:
            year_i = int(m_ru_mon.group(2)) if m_ru_mon.group(2) else ref_date.year
            if not m_ru_mon.group(2) and mnum > ref_date.month and not _UPCOMING_RE.search(low):
                year_i -= 1
            return _month_bounds(year_i, mnum)

    en_month_pat = (
        r"\b(january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|"
        r"august|aug|september|sept|sep|october|oct|november|nov|december|dec)(?:\s+(20\d{2}))?\b"
    )
    m_en_mon = re.search(en_month_pat, low)
    if m_en_mon:
        mnum = _EN_MONTHS.get(m_en_mon.group(1))
        if mnum:
            year_i = int(m_en_mon.group(2)) if m_en_mon.group(2) else ref_date.year
            if not m_en_mon.group(2) and mnum > ref_date.month and not _UPCOMING_RE.search(low):
                year_i -= 1
            return _month_bounds(year_i, mnum)

    # 5. Standalone year (2015..2035)
    m_year = re.search(r"\b(20[1-3]\d)\b", q)
    if m_year:
        year_i = int(m_year.group(1))
        return date(year_i, 1, 1), date(year_i, 12, 31)

    return None, None


def classify_query_temporal_intent(query: str, reference_date: Optional[date] = None) -> Dict[str, Any]:
    """Classify a search query's temporal intent without any LLM call."""
    ref_date = reference_date or datetime.now(timezone.utc).date()
    target_start, target_end = _extract_query_date_range(query, ref_date)

    intent = "none"
    if _UPCOMING_RE.search(query) or (target_start is not None and target_start > ref_date):
        intent = "upcoming_plan"
    elif target_start is not None and target_end is not None:
        intent = "date_range"
    elif _CURRENT_RE.search(query):
        intent = "current_state"
    elif _PAST_RE.search(query):
        intent = "past_event"

    return {
        "intent": intent,
        "target_start": target_start.isoformat() if target_start else None,
        "target_end": target_end.isoformat() if target_end else None,
        "reference_date": ref_date.isoformat(),
    }


def is_temporal_rerank_needed(query: str, reference_date: Optional[date] = None) -> bool:
    if not TEMPORAL_ENABLED or TEMPORAL_BOOST_WEIGHT <= 0:
        return False
    return classify_query_temporal_intent(query, reference_date=reference_date)["intent"] != "none"


def _candidate_dates(item: Dict[str, Any]) -> Tuple[Optional[date], Optional[date], Optional[date]]:
    temporal = (item.get("metadata") or {}).get("temporal")
    event_start = _parse_iso_date(temporal.get("event_start")) if isinstance(temporal, dict) else None
    event_end = _parse_iso_date(temporal.get("event_end")) if isinstance(temporal, dict) else None
    ts_date = _parse_iso_date(item.get("updated_at")) or _parse_iso_date(item.get("created_at"))
    return event_start, event_end, ts_date


def _score_date_range_match(
    event_start: Optional[date],
    event_end: Optional[date],
    ts_date: Optional[date],
    target_start: date,
    target_end: date,
) -> float:
    w = TEMPORAL_BOOST_WEIGHT
    has_explicit_event = event_start is not None
    c_start = event_start or ts_date
    c_end = event_end or c_start
    if c_start is None or c_end is None:
        return 0.0

    if c_start <= target_end and c_end >= target_start:
        return w if has_explicit_event else (0.65 * w)

    gap_days = (target_start - c_end).days if c_end < target_start else (c_start - target_end).days
    if gap_days <= 45:
        decay = math.exp(-gap_days / 15.0)
        return (0.55 if has_explicit_event else 0.35) * w * decay
    if has_explicit_event and gap_days > 90:
        return -0.2 * w
    return 0.0


def score_candidate_temporal(item: Dict[str, Any], query_info: Dict[str, Any]) -> float:
    """Compute an additive temporal score adjustment in `[-0.25*w, +1.0*w]`."""
    intent = query_info.get("intent", "none")
    if intent == "none" or TEMPORAL_BOOST_WEIGHT <= 0:
        return 0.0

    w = TEMPORAL_BOOST_WEIGHT
    ref_date = _parse_iso_date(query_info.get("reference_date")) or datetime.now(timezone.utc).date()
    target_start = _parse_iso_date(query_info.get("target_start"))
    target_end = _parse_iso_date(query_info.get("target_end"))

    meta = item.get("metadata") or {}
    temporal = meta.get("temporal") if isinstance(meta.get("temporal"), dict) else {}
    mtype = str(temporal.get("type") or "")
    status = str(temporal.get("status") or "")
    event_start, event_end, ts_date = _candidate_dates(item)

    if intent == "date_range" and target_start and target_end:
        return _score_date_range_match(event_start, event_end, ts_date, target_start, target_end)

    if intent == "upcoming_plan":
        boost = 0.0
        if target_start and target_end:
            boost += 0.65 * _score_date_range_match(event_start, event_end, ts_date, target_start, target_end)
        if status == "upcoming" or mtype == "plan" or (event_start and event_start > ref_date):
            boost += 0.75 * w
        elif status == "completed":
            boost -= 0.25 * w
        return max(-0.25 * w, min(w, boost))

    if intent == "current_state":
        if status == "completed":
            return -0.2 * w
        if status == "upcoming":
            return -0.05 * w
        anchor = event_end or event_start or ts_date
        recency = 0.0
        if anchor is not None:
            age_days = max(0, (ref_date - anchor).days)
            recency = 0.55 * w * math.exp(-age_days / 60.0)
        ongoing_bonus = (
            0.45 * w if (status == "ongoing" or mtype == "state") else (0.25 * w if mtype == "preference" else 0.0)
        )
        return min(w, ongoing_bonus + recency)

    if intent == "past_event":
        boost = 0.0
        if target_start and target_end:
            boost += _score_date_range_match(event_start, event_end, ts_date, target_start, target_end)
        if status == "completed" or mtype == "event" or (event_end and event_end < ref_date):
            boost += 0.55 * w
        return max(-0.2 * w, min(w, boost))

    return 0.0


def rerank_search_results(
    query: str,
    data: Any,
    top_k: Optional[int] = None,
    explain: bool = False,
    reference_date: Optional[date] = None,
) -> Any:
    """Apply time-aware additive boost and re-sort search results when query has temporal intent."""
    if not TEMPORAL_ENABLED or TEMPORAL_BOOST_WEIGHT <= 0:
        return data

    items = data.get("results", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    if not items:
        return data

    query_info = classify_query_temporal_intent(query, reference_date=reference_date)
    if query_info["intent"] == "none":
        return (
            data[:top_k]
            if (top_k is not None and isinstance(data, list))
            else ({**data, "results": items[:top_k]} if top_k is not None else data)
        )

    reranked: List[Dict[str, Any]] = []
    for item in items:
        copy_item = dict(item)
        base_score = float(copy_item.get("score") or 0.0)
        t_boost = score_candidate_temporal(copy_item, query_info)
        new_score = max(0.0, min(1.0, base_score + t_boost))
        copy_item["score"] = new_score
        if explain or "score_details" in copy_item:
            details = dict(copy_item.get("score_details") or {})
            details["base_hybrid_score"] = base_score
            details["temporal_boost"] = round(t_boost, 6)
            details["temporal_intent"] = query_info["intent"]
            if query_info.get("target_start"):
                details["temporal_target_range"] = [query_info["target_start"], query_info["target_end"]]
            details["final_score"] = new_score
            copy_item["score_details"] = details
        reranked.append(copy_item)

    reranked.sort(key=lambda x: float(x.get("score") or 0.0), reverse=True)
    if top_k is not None:
        reranked = reranked[:top_k]

    if isinstance(data, dict):
        return {**data, "results": reranked}
    return reranked
