"""Reproducible fault injection, to exercise client resilience.

Decisions come from a seeded ``random.Random``, so the same seed and the same
sequence of /v1 requests produce the same failures. (With concurrent clients
the order of requests, and so the outcome, can differ.) Injected responses
carry an ``X-Chaos`` header naming the fault.
"""

import asyncio
import random

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

KINDS = ("error_500", "unavailable_503", "timeout", "lost_response")
WEIGHTS = (4, 2, 2, 2)


class ChaosMonkey:
    def __init__(self, rate: float, seed: int, timeout_s: float):
        self.rate = rate
        self.timeout_s = timeout_s
        self._rng = random.Random(seed)

    def draw(self) -> str | None:
        """Return the fault to inject for the next request, or None."""
        if self._rng.random() >= self.rate:
            return None
        return self._rng.choices(KINDS, WEIGHTS)[0]


def _fail(status_code: int, kind: str, detail: str, **headers: str) -> JSONResponse:
    return JSONResponse(
        {"detail": f"chaos: {detail}"},
        status_code=status_code,
        headers={"X-Chaos": kind, **headers},
    )


def install_chaos(app: FastAPI, monkey: ChaosMonkey) -> None:
    app.state.chaos = monkey

    @app.middleware("http")
    async def chaos(request: Request, call_next):
        if not request.url.path.startswith("/v1/"):
            return await call_next(request)
        kind = request.app.state.chaos.draw()
        if kind is None:
            return await call_next(request)
        if kind == "error_500":
            return _fail(500, kind, "injected internal error")
        if kind == "unavailable_503":
            return _fail(503, kind, "injected unavailability", **{"Retry-After": "1"})
        if kind == "timeout":
            await asyncio.sleep(request.app.state.chaos.timeout_s)
            return _fail(504, kind, "injected gateway timeout")
        # lost_response: the work is done, but the caller never learns about it.
        response = await call_next(request)
        if response.status_code >= 400:
            return response  # a real error (401, 404, 409, 429...) is more informative
        return _fail(500, kind, "response lost after the request was processed")
