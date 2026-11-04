"""Discovery: which source accounts can be reached under a parent account."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status

from ..auth import require_token
from ..discovery import accounts_for
from ..models import SourceAccountList
from ..ratelimit import enforce_rate_limit

# Same guards, same order, as /v1/sources.
router = APIRouter(
    prefix="/v1/source-accounts",
    tags=["discovery"],
    dependencies=[Depends(require_token), Depends(enforce_rate_limit)],
)


@router.get("", response_model=SourceAccountList)
def list_source_accounts(
    request: Request,
    x_parent_account: Annotated[
        str, Header(description="Parent account to list. Plain data, not an identity switch.")
    ],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SourceAccountList:
    settings = request.app.state.settings
    if x_parent_account not in settings.discovery_parents:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Parent account '{x_parent_account}' not found"
        )
    everything = accounts_for(
        x_parent_account, settings.discovery_seed, settings.discovery_accounts
    )
    return SourceAccountList(
        items=list(everything[offset : offset + limit]),
        total=len(everything),
        limit=limit,
        offset=offset,
    )
