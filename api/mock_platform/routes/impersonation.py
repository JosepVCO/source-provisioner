"""A simplified, fictional stand-in for "act as the customer".

The step it imitates exists in the original tool; this mock only checks that the parent
account is known and returns the id of an authorization. It does not change who the token
belongs to. Later calls carry the parent in the ``X-Acting-As`` header instead.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import require_token
from ..discovery import impersonation_authorization
from ..models import ImpersonationIn, ImpersonationOut
from ..ratelimit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/impersonation",
    tags=["impersonation"],
    dependencies=[Depends(require_token), Depends(enforce_rate_limit)],
)


@router.post("", response_model=ImpersonationOut)
def impersonate(payload: ImpersonationIn, request: Request) -> ImpersonationOut:
    settings = request.app.state.settings
    if payload.parent_account not in settings.discovery_parents:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Parent account '{payload.parent_account}' not found"
        )
    return ImpersonationOut(
        parent_account=payload.parent_account,
        authorization_id=impersonation_authorization(
            payload.parent_account, settings.discovery_seed
        ),
    )
