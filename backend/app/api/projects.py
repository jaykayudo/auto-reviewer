from fastapi import APIRouter, Depends

from app.api.deps import get_workspace
from app.core.models import Project
from app.core.workspace import Workspace

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("")
def list_projects(ws: Workspace = Depends(get_workspace)) -> dict[str, Project]:
    return ws.store.read().projects
