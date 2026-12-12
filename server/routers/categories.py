"""Custom memory categories management and LLM auto-categorization."""

import json
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from auth import require_admin, verify_auth
from db import SessionLocal, get_db
from errors import upstream_error
from fastapi import APIRouter, Depends, HTTPException
from memory_utils import SCAN_LIMIT, iter_payloads, list_vector_rows
from models import Settings
from pydantic import BaseModel, Field
from server_state import get_memory_instance
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from mem0.memory.utils import extract_json, remove_code_blocks

router = APIRouter(prefix="/categories", tags=["categories"])

SETTINGS_KEY = "custom_categories"
MAX_CATEGORIES = 50
CLASSIFY_BATCH_SIZE = 10

DEFAULT_CATEGORIES: List[Dict[str, str]] = [
    {
        "name": "Preferences",
        "description": "Likes, dislikes, habits, communication style, personal choices",
    },
    {
        "name": "Work & Projects",
        "description": "Jobs, repositories, codebases, tools, workflows, architecture",
    },
    {
        "name": "Infrastructure & Ops",
        "description": "Servers, VPS, SSH, Docker, nginx, databases, domains, deployments",
    },
    {
        "name": "Personal & Life",
        "description": "Bio, family, health, location, schedule, hobbies",
    },
    {
        "name": "Decisions & Plans",
        "description": "Agreed plans, milestones, architectural and product decisions",
    },
]


class CategoryInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    description: str = Field(default="", max_length=256)


class CategorySummary(BaseModel):
    name: str
    description: str
    count: int


class DiscoveredCategory(BaseModel):
    name: str
    count: int


class CategoriesResponse(BaseModel):
    auto_categorize: bool
    categories: List[CategorySummary]
    discovered_categories: List[DiscoveredCategory]
    uncategorized_count: int
    total_memories: int


class UpdateCategoriesRequest(BaseModel):
    auto_categorize: bool = True
    categories: List[CategoryInput] = Field(..., max_length=MAX_CATEGORIES)


class ClassifyRequest(BaseModel):
    only_uncategorized: bool = True
    limit: int = Field(default=200, ge=1, le=2000)
    memory_ids: Optional[List[str]] = None


class ClassifyResponse(BaseModel):
    processed: int
    updated: int
    skipped: int


class AssignCategoriesRequest(BaseModel):
    memory_id: str
    categories: List[str] = Field(default_factory=list, max_length=20)


class AssignCategoriesResponse(BaseModel):
    memory_id: str
    categories: List[str]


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


def load_categories_config(db: Session) -> Tuple[bool, List[Dict[str, str]]]:
    """Load custom categories configuration from PostgreSQL, falling back to defaults."""
    row = db.get(Settings, SETTINGS_KEY)
    if row is None:
        return True, [dict(c) for c in DEFAULT_CATEGORIES]
    try:
        parsed = json.loads(row.value)
        auto = bool(parsed.get("auto_categorize", True))
        cats = [
            {
                "name": str(c.get("name", "")).strip(),
                "description": str(c.get("description", "")).strip(),
            }
            for c in parsed.get("categories", [])
            if str(c.get("name", "")).strip()
        ]
        return auto, cats
    except Exception:
        logging.warning("Invalid custom_categories setting in DB; using defaults", exc_info=True)
        return True, [dict(c) for c in DEFAULT_CATEGORIES]


def _save_categories_config(db: Session, auto_categorize: bool, categories: List[Dict[str, str]]) -> None:
    serialized = json.dumps({"auto_categorize": auto_categorize, "categories": categories}, ensure_ascii=False)
    stmt = (
        insert(Settings)
        .values(key=SETTINGS_KEY, value=serialized)
        .on_conflict_do_update(
            index_elements=[Settings.key],
            set_={"value": serialized},
        )
    )
    db.execute(stmt)
    db.commit()


def _parse_llm_classification(raw_response: str, allowed_map: Dict[str, str]) -> Dict[str, List[str]]:
    cleaned = remove_code_blocks(raw_response or "").strip()
    if not cleaned:
        return {}
    try:
        parsed = json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        parsed = json.loads(extract_json(cleaned), strict=False)
    if not isinstance(parsed, dict):
        return {}
    output: Dict[str, List[str]] = {}
    for mem_id, raw_cats in parsed.items():
        matched: List[str] = []
        for candidate in normalize_category_list(raw_cats):
            canonical = allowed_map.get(candidate.lower())
            if canonical and canonical not in matched:
                matched.append(canonical)
        output[str(mem_id)] = matched[:3]
    return output


def classify_memories_batch(
    items: List[Tuple[str, str]],
    categories: List[Dict[str, str]],
) -> Dict[str, List[str]]:
    """Classify a batch of (memory_id, text) tuples using the configured LLM."""
    if not items or not categories:
        return {}

    allowed_map = {c["name"].lower(): c["name"] for c in categories}
    cat_lines = "\n".join(
        f"- {c['name']}: {c['description']}" if c.get("description") else f"- {c['name']}"
        for c in categories
    )
    idx_to_id = {str(idx): mem_id for idx, (mem_id, _) in enumerate(items)}
    mem_payload = [{"id": str(idx), "text": text[:500]} for idx, (_, text) in enumerate(items)]

    system_prompt = (
        "You categorize stored long-term memories into predefined user categories. "
        "For each memory, pick 0 to 3 matching categories strictly from the allowed list. "
        "Return ONLY valid compact JSON mapping each numeric id to an array of category names."
    )
    user_prompt = (
        f"Allowed categories:\n{cat_lines}\n\n"
        f"Memories (JSON):\n{json.dumps(mem_payload, ensure_ascii=False)}\n\n"
        'Respond strictly as JSON: {"0": ["Category A"], ...}'
    )

    llm = get_memory_instance().llm
    response = llm.generate_response(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
    )
    try:
        parsed_by_idx = _parse_llm_classification(response, allowed_map)
        return {
            idx_to_id[idx_key]: cats
            for idx_key, cats in parsed_by_idx.items()
            if idx_key in idx_to_id
        }
    except Exception:
        if len(items) > 1:
            mid = len(items) // 2
            merged = classify_memories_batch(items[:mid], categories)
            merged.update(classify_memories_batch(items[mid:], categories))
            return merged
        logging.warning("Skipping single memory classification after JSON parse failure for %s", items[0][0])
        return {}


def assign_categories_to_memory(memory_id: str, categories: List[str]) -> bool:
    """Update payload.categories in the vector store without re-embedding unchanged text."""
    store = get_memory_instance().vector_store
    existing = store.get(vector_id=memory_id)
    if existing is None:
        return False

    payload = dict(getattr(existing, "payload", None) or {})
    cleaned = normalize_category_list(categories)
    if cleaned:
        payload["categories"] = cleaned
    else:
        payload.pop("categories", None)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    updated = store.update(vector_id=memory_id, payload=payload)
    return updated is not False


def auto_categorize_added_results(results: List[Dict[str, Any]]) -> None:
    """Background task: auto-tag newly added/updated memories using saved categories."""
    targets = [
        (str(item["id"]), str(item["memory"]))
        for item in results
        if item.get("event") in ("ADD", "UPDATE") and item.get("id") and item.get("memory")
    ]
    if not targets:
        return

    try:
        with SessionLocal() as db:
            auto_categorize, categories = load_categories_config(db)
        if not auto_categorize or not categories:
            return

        for idx in range(0, len(targets), CLASSIFY_BATCH_SIZE):
            chunk = targets[idx : idx + CLASSIFY_BATCH_SIZE]
            classified = classify_memories_batch(chunk, categories)
            for mem_id, _ in chunk:
                tags = classified.get(mem_id, [])
                if tags:
                    assign_categories_to_memory(mem_id, tags)
    except Exception:
        logging.exception("Background auto-categorization failed")


@router.get("", response_model=CategoriesResponse, summary="List custom categories and memory counts")
def list_categories(_auth=Depends(verify_auth), db: Session = Depends(get_db)):
    """Return configured categories with counts plus any additional category tags present in memories."""
    auto_categorize, configured = load_categories_config(db)
    configured_names_lower = {c["name"].lower() for c in configured}

    counts_lower: Counter[str] = Counter()
    extra_names: Dict[str, str] = {}
    uncategorized = 0
    payloads = iter_payloads(limit=SCAN_LIMIT)

    for payload in payloads:
        cats = normalize_category_list(payload.get("categories"))
        if not cats:
            uncategorized += 1
            continue
        for cat in cats:
            key = cat.lower()
            counts_lower[key] += 1
            if key not in configured_names_lower and key not in extra_names:
                extra_names[key] = cat

    category_items = [
        CategorySummary(
            name=c["name"],
            description=c["description"],
            count=counts_lower.get(c["name"].lower(), 0),
        )
        for c in configured
    ]
    discovered = [
        DiscoveredCategory(name=display_name, count=counts_lower.get(lower_key, 0))
        for lower_key, display_name in sorted(extra_names.items(), key=lambda x: x[1].lower())
    ]

    return CategoriesResponse(
        auto_categorize=auto_categorize,
        categories=category_items,
        discovered_categories=discovered,
        uncategorized_count=uncategorized,
        total_memories=len(payloads),
    )


@router.put("", summary="Save custom categories configuration")
def update_categories(
    body: UpdateCategoriesRequest,
    _auth=Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Replace the custom categories list and auto-categorize toggle. Requires admin role."""
    seen = set()
    cleaned: List[Dict[str, str]] = []
    for item in body.categories:
        name = item.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Category name cannot be empty.")
        key = name.lower()
        if key in seen:
            raise HTTPException(status_code=400, detail=f"Duplicate category name: '{name}'.")
        seen.add(key)
        cleaned.append({"name": name, "description": item.description.strip()})

    _save_categories_config(db, body.auto_categorize, cleaned)
    return {"auto_categorize": body.auto_categorize, "categories": cleaned}


@router.post("/classify", response_model=ClassifyResponse, summary="Auto-categorize stored memories")
def classify_existing_memories(
    body: ClassifyRequest,
    _auth=Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Run LLM classification over stored memories in batches and persist `metadata.categories`."""
    _, categories = load_categories_config(db)
    if not categories:
        raise HTTPException(status_code=400, detail="Define at least one category before classifying.")

    rows = list_vector_rows(limit=SCAN_LIMIT)
    target_ids = set(body.memory_ids) if body.memory_ids else None

    targets: List[Tuple[str, str]] = []
    for row in rows:
        mem_id = str(getattr(row, "id", "") or "")
        payload = getattr(row, "payload", None) or {}
        text = str(payload.get("data") or "").strip()
        if not mem_id or not text:
            continue
        if target_ids is not None and mem_id not in target_ids:
            continue
        if body.only_uncategorized and target_ids is None and normalize_category_list(payload.get("categories")):
            continue
        targets.append((mem_id, text))
        if len(targets) >= body.limit:
            break

    updated = 0
    skipped = 0
    try:
        for idx in range(0, len(targets), CLASSIFY_BATCH_SIZE):
            chunk = targets[idx : idx + CLASSIFY_BATCH_SIZE]
            classified = classify_memories_batch(chunk, categories)
            for mem_id, _ in chunk:
                tags = classified.get(mem_id, [])
                if tags and assign_categories_to_memory(mem_id, tags):
                    updated += 1
                else:
                    skipped += 1
    except Exception:
        raise upstream_error()

    return ClassifyResponse(processed=len(targets), updated=updated, skipped=skipped)


@router.put("/assign", response_model=AssignCategoriesResponse, summary="Assign categories to a memory")
def assign_memory_categories(body: AssignCategoriesRequest, _auth=Depends(verify_auth)):
    """Manually set `metadata.categories` on a single memory."""
    cleaned = normalize_category_list(body.categories)
    try:
        ok = assign_categories_to_memory(body.memory_id, cleaned)
    except Exception:
        raise upstream_error()
    if not ok:
        raise HTTPException(status_code=404, detail=f"Memory '{body.memory_id}' not found.")
    return AssignCategoriesResponse(memory_id=body.memory_id, categories=cleaned)
