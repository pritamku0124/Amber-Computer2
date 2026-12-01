"""Which data sources are configured and available."""
from fastapi import APIRouter, Depends

from .deps import Authenticated, get_registry

router = APIRouter(prefix="/api/v1/sources", tags=["data sources"], dependencies=[Authenticated])


@router.get("")
def list_sources(registry=Depends(get_registry)) -> list[dict]:
    return registry.status()
