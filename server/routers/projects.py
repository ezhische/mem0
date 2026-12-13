"""Project metadata listing endpoint."""

from collections import Counter
from typing import Dict, List

from auth import verify_auth
from fastapi import APIRouter, Depends
from memory_utils import SCAN_LIMIT, iter_payloads, normalize_project_name
from pydantic import BaseModel

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectSummary(BaseModel):
    name: str
    count: int


class ProjectsResponse(BaseModel):
    total_memories: int
    without_project_count: int
    projects: List[ProjectSummary]


@router.get("", response_model=ProjectsResponse, summary="List projects with memory counts")
def list_projects(_auth=Depends(verify_auth)):
    """Return distinct `metadata.project` values and memory counts."""
    counts_lower: Counter[str] = Counter()
    display_names: Dict[str, str] = {}
    without_project = 0

    payloads = iter_payloads(limit=SCAN_LIMIT)
    for payload in payloads:
        proj = normalize_project_name(payload.get("project"))
        if not proj:
            without_project += 1
            continue
        key = proj.lower()
        counts_lower[key] += 1
        if key not in display_names:
            display_names[key] = proj

    items = [
        ProjectSummary(name=display_names[k], count=cnt)
        for k, cnt in sorted(counts_lower.items(), key=lambda x: (-x[1], display_names[x[0]].lower()))
    ]
    return ProjectsResponse(
        total_memories=len(payloads),
        without_project_count=without_project,
        projects=items,
    )
