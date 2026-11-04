import pytest
from fastapi.testclient import TestClient

from api.mock_platform.chaos import KINDS, ChaosMonkey
from api.mock_platform.config import Settings
from api.mock_platform.main import create_app

TOKEN = "test-token"
PAYLOAD = {"name": "orders-db", "type": "postgres"}


def make_client(**settings):
    settings.setdefault("chaos_timeout_s", 0.01)
    app = create_app(Settings(api_token=TOKEN, database_url="sqlite://", **settings))
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    return c


def trace(client, n=40):
    """The X-Chaos header (or None) for n consecutive requests."""
    return [client.get("/v1/sources").headers.get("x-chaos") for _ in range(n)]


def test_monkey_is_reproducible_by_seed():
    def sequence(seed):
        monkey = ChaosMonkey(0.5, seed, 0)
        return [monkey.draw() for _ in range(100)]

    assert sequence(7) == sequence(7)
    assert sequence(7) != sequence(8)


def test_monkey_rate_is_respected():
    zero, one, some = ChaosMonkey(0.0, 1, 0), ChaosMonkey(1.0, 1, 0), ChaosMonkey(0.3, 1, 0)
    assert all(zero.draw() is None for _ in range(200))
    assert all(one.draw() in KINDS for _ in range(200))
    share = sum(some.draw() is not None for _ in range(2000)) / 2000
    assert 0.25 < share < 0.35


def test_same_seed_gives_same_failures_over_http():
    with (
        make_client(chaos_rate=0.5, chaos_seed=3) as a,
        make_client(chaos_rate=0.5, chaos_seed=3) as b,
    ):
        assert trace(a) == trace(b)
    with (
        make_client(chaos_rate=0.5, chaos_seed=4) as c,
        make_client(chaos_rate=0.5, chaos_seed=3) as reference,
    ):
        assert trace(c) != trace(reference)


def test_off_by_default_and_health_is_never_affected():
    with make_client() as c:
        assert trace(c) == [None] * 40
    with make_client(chaos_rate=1.0) as c:
        assert all(c.get("/health").status_code == 200 for _ in range(20))


def test_injected_failures_look_like_real_ones():
    with make_client(chaos_rate=1.0, chaos_seed=1) as c:
        seen = {}
        for _ in range(60):
            r = c.get("/v1/sources")
            seen[r.headers["x-chaos"]] = r.status_code
        assert seen == {
            "error_500": 500,
            "unavailable_503": 503,
            "timeout": 504,
            "lost_response": 500,
        }


def test_unavailable_503_hints_retry_after():
    with make_client(chaos_rate=1.0) as c:
        c.app.state.chaos.draw = lambda: "unavailable_503"
        assert c.get("/v1/sources").headers["retry-after"] == "1"


def test_lost_response_means_the_write_really_happened():
    with make_client(chaos_rate=1.0) as c:
        c.app.state.chaos.draw = lambda: "lost_response"
        r = c.post("/v1/sources", json=PAYLOAD)
        assert r.status_code == 500 and r.headers["x-chaos"] == "lost_response"
        c.app.state.chaos.draw = lambda: None
        assert c.get("/v1/sources").json()["total"] == 1
        assert c.post("/v1/sources", json=PAYLOAD).status_code == 409  # what a retry sees


def test_lost_response_does_not_hide_real_errors():
    with make_client(chaos_rate=1.0) as c:
        c.app.state.chaos.draw = lambda: "lost_response"
        r = c.get("/v1/sources/999")
        assert r.status_code == 404 and "x-chaos" not in r.headers


@pytest.mark.parametrize("rate", [-0.1, 1.5])
def test_invalid_rate_rejected(rate):
    with pytest.raises(ValueError, match="chaos_rate"):
        Settings(api_token="t", chaos_rate=rate)
