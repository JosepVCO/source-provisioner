import pytest
from fastapi.testclient import TestClient

from api.mock_platform.config import Settings
from api.mock_platform.main import create_app
from api.mock_platform.ratelimit import TokenBucket

TOKEN = "test-token"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make_client(clock, **settings):
    app = create_app(Settings(api_token=TOKEN, database_url="sqlite://", **settings), clock=clock)
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    return c


# --- the bucket itself ------------------------------------------------------


def test_bucket_allows_burst_then_reports_wait():
    clock = FakeClock()
    bucket = TokenBucket(per_minute=60, burst=2, clock=clock)  # 1 token per second
    assert bucket.acquire("k") == 0.0
    assert bucket.acquire("k") == 0.0
    assert bucket.acquire("k") == pytest.approx(1.0)
    clock.advance(0.5)
    assert bucket.acquire("k") == pytest.approx(0.5)


def test_bucket_refills_but_never_beyond_capacity():
    clock = FakeClock()
    bucket = TokenBucket(per_minute=60, burst=2, clock=clock)
    bucket.acquire("k")
    clock.advance(3600)  # an hour of idleness is still only `burst` tokens
    assert [bucket.acquire("k") for _ in range(3)] == [0.0, 0.0, pytest.approx(1.0)]


def test_buckets_are_independent_per_key():
    bucket = TokenBucket(per_minute=60, burst=1, clock=FakeClock())
    assert bucket.acquire("a") == 0.0
    assert bucket.acquire("b") == 0.0
    assert bucket.acquire("a") > 0


# --- over HTTP --------------------------------------------------------------


def test_429_with_retry_after_then_recovers():
    clock = FakeClock()
    with make_client(clock, rate_limit_per_minute=60, rate_limit_burst=3) as c:
        assert [c.get("/v1/sources").status_code for _ in range(3)] == [200, 200, 200]
        limited = c.get("/v1/sources")
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "1"
        assert limited.json()["detail"] == "Rate limit exceeded"
        clock.advance(1)
        assert c.get("/v1/sources").status_code == 200


def test_retry_after_reflects_slow_refill():
    clock = FakeClock()
    with make_client(clock, rate_limit_per_minute=6, rate_limit_burst=1) as c:  # 1 per 10s
        c.get("/v1/sources")
        assert c.get("/v1/sources").headers["retry-after"] == "10"


def test_health_and_rejected_auth_use_no_budget():
    clock = FakeClock()
    with make_client(clock, rate_limit_per_minute=60, rate_limit_burst=1) as c:
        for _ in range(5):
            assert c.get("/health").status_code == 200
            assert c.get("/v1/sources", headers={"Authorization": "Bearer nope"}).status_code == 401
        assert c.get("/v1/sources").status_code == 200  # budget untouched


def test_disabled_by_default():
    with make_client(FakeClock()) as c:
        assert all(c.get("/v1/sources").status_code == 200 for _ in range(50))
