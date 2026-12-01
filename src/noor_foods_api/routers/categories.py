from fastapi import APIRouter, HTTPException, status

from .. import crud
from ..dependencies import SessionDep
from ..models import Category, CategoryCreate

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("")
def list_categories(session: SessionDep) -> list[Category]:
    return crud.list_categories(session)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_category(payload: CategoryCreate, session: SessionDep) -> Category:
    if crud.get_category_by_name(session, payload.name) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This category already exists.",
        )
    return crud.create_category(session, payload)


@router.get("/{category_id}")
def get_category(
    category_id: int,
    session: SessionDep,
) -> Category:

    category = crud.get_category(session, category_id)

    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found",
        )

    return category
