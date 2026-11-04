"""Runtime settings, read from environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_token: str
    database_url: str = "sqlite:///./data/platform.db"
    # Token bucket per API token. 0 disables rate limiting.
    rate_limit_per_minute: int = 0
    rate_limit_burst: int = 0  # bucket size; 0 means "same as per-minute"
    # Chaos mode: probability (0-1) that a /v1 request gets an injected failure.
    chaos_rate: float = 0.0
    chaos_seed: int = 42
    chaos_timeout_s: float = 15.0  # how long an injected "timeout" hangs
    # Discovery: the fictional accounts are a pure function of (seed, parent account).
    discovery_seed: int = 1234
    discovery_parents: tuple[str, ...] = ("parent-demo",)
    discovery_accounts: int = 8  # source accounts under each parent account

    def __post_init__(self) -> None:
        if not 0.0 <= self.chaos_rate <= 1.0:
            raise ValueError(f"chaos_rate must be between 0 and 1, got {self.chaos_rate}")
        if self.rate_limit_per_minute < 0 or self.rate_limit_burst < 0:
            raise ValueError("rate limit values cannot be negative")
        if not 0 <= self.discovery_accounts <= 10_000:
            raise ValueError("discovery_accounts must be between 0 and 10000")

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("API_TOKEN", "")
        if not token:
            raise RuntimeError("API_TOKEN must be set (see .env.example)")
        parents = tuple(
            p.strip()
            for p in os.environ.get("DISCOVERY_PARENTS", ",".join(cls.discovery_parents)).split(",")
            if p.strip()
        )
        try:
            return cls(
                api_token=token,
                database_url=os.environ.get("DATABASE_URL", cls.database_url),
                rate_limit_per_minute=int(os.environ.get("RATE_LIMIT_PER_MINUTE", "120")),
                rate_limit_burst=int(os.environ.get("RATE_LIMIT_BURST", "0")),
                chaos_rate=float(os.environ.get("CHAOS_RATE", "0")),
                chaos_seed=int(os.environ.get("CHAOS_SEED", "42")),
                chaos_timeout_s=float(os.environ.get("CHAOS_TIMEOUT_S", "15")),
                discovery_seed=int(os.environ.get("DISCOVERY_SEED", "1234")),
                discovery_parents=parents,
                discovery_accounts=int(os.environ.get("DISCOVERY_ACCOUNTS", "8")),
            )
        except ValueError as exc:
            raise RuntimeError(f"Invalid setting in environment: {exc}") from exc
