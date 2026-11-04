"""CRUD endpoints for /v1/sources."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..auth import require_token
from ..db import get_session
from ..models import Source, SourceIn, SourceList, SourceOut, _now
from ..ratelimit import enforce_rate_limit

SessionDep = Annotated[Session, Depends(get_session)]

# Order matters: authenticate first, so rejected callers do not spend rate-limit budget.
router = APIRouter(
    prefix="/v1/sources",
    tags=["sources"],
    dependencies=[Depends(require_token), Depends(enforce_rate_limit)],
)


def _get_or_404(session: Session, source_id: int) -> Source:
    source = session.get(Source, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Source {source_id} not found")
    return source


def _conflict(name: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, f"A source named '{name}' already exists")


@router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceIn, session: SessionDep) -> Source:
    source = Source(**payload.model_dump())
    session.add(source)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise _conflict(payload.name) from None
    session.refresh(source)
    return source


@router.get("", response_model=SourceList)
def list_sources(
    session: SessionDep,
    name: Annotated[str | None, Query(description="Exact-match filter on name")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SourceList:
    query = select(Source)
    count = select(func.count()).select_from(Source)
    if name is not None:
        query = query.where(Source.name == name)
        count = count.where(Source.name == name)
    items = session.exec(query.order_by(Source.id).offset(offset).limit(limit)).all()
    return SourceList(items=items, total=session.exec(count).one(), limit=limit, offset=offset)


@router.get("/{source_id}", response_model=SourceOut)
def read_source(source_id: int, session: SessionDep) -> Source:
    return _get_or_404(session, source_id)


@router.put("/{source_id}", response_model=SourceOut)
def replace_source(source_id: int, payload: SourceIn, session: SessionDep) -> Source:
    source = _get_or_404(session, source_id)
    for field, value in payload.model_dump().items():
        setattr(source, field, value)
    source.version += 1
    source.updated_at = _now()
    session.add(source)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise _conflict(payload.name) from None
    session.refresh(source)
    return source


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, session: SessionDep) -> Response:
    session.delete(_get_or_404(session, source_id))
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
