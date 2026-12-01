from typing import Annotated, Any

from fastapi import APIRouter, Query

from .. import crud
from ..dependencies import SessionDep
from ..models import SupplierRead

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


@router.get("", response_model=list[SupplierRead])
def list_suppliers(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    return crud.list_suppliers(session, limit=limit, offset=offset)
