"""Static bearer-token authentication."""

import secrets

from fastapi import HTTPException, Request, status


def require_token(request: Request) -> None:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    expected: str = request.app.state.settings.api_token
    valid = (
        scheme.lower() == "bearer"
        and bool(token.strip())
        and secrets.compare_digest(token.strip().encode(), expected.encode())
    )
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
