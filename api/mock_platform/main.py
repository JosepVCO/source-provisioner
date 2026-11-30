"""Application factory for the mock data-integration platform."""

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .chaos import ChaosMonkey, install_chaos
from .config import Settings
from .db import init_db, make_engine
from .ratelimit import TokenBucket
from .routes import accounts, impersonation, sources


def create_app(
    settings: Settings | None = None, *, clock: Callable[[], float] = time.monotonic
) -> FastAPI:
    """Build the app. `clock` feeds the rate limiter and can be faked in tests."""
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.engine.dispose()  # close SQLite connections on shutdown

    app = FastAPI(
        title="Mock Integration Platform",
        version="0.1.0",
        description="A fictional platform API used to demo declarative source provisioning.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)
    app.state.limiter = (
        TokenBucket(settings.rate_limit_per_minute, settings.rate_limit_burst, clock)
        if settings.rate_limit_per_minute > 0
        else None
    )
    init_db(app.state.engine)

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(sources.router)
    app.include_router(accounts.router)
    app.include_router(impersonation.router)
    if settings.chaos_rate > 0:
        install_chaos(
            app, ChaosMonkey(settings.chaos_rate, settings.chaos_seed, settings.chaos_timeout_s)
        )
    return app


def app_factory() -> FastAPI:
    """Entry point for uvicorn: `uvicorn api.mock_platform.main:app_factory --factory`."""
    return create_app()
