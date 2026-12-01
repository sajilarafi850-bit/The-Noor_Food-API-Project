from typing import Annotated, Any

from fastapi import APIRouter, Query

from .. import crud
from ..dependencies import SessionDep
from ..models import CustomerRead

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("", response_model=list[CustomerRead])
def list_customers(
    session: SessionDep,
    is_active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    return crud.list_customers(
        session, is_active=is_active, limit=limit, offset=offset
    )
