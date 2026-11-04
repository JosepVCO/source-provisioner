"""The client against an API that rate-limits and fails on purpose."""

import httpx
import pytest
from fastapi.testclient import TestClient

from api.mock_platform.config import Settings
from api.mock_platform.main import create_app
from provisioner import ApiError, PlatformClient, RetryPolicy, parse_sources, sync

TOKEN = "test-token"

YAML = """
version: 1
sources:
  - {name: orders-db, type: postgres, config: {host: a.test}}
  - {name: customers-csv, type: csv}
  - {name: weather-feed, type: http_api}
  - {name: archive-bucket, type: s3_like, enabled: false}
  - {name: crm-export, type: csv, labels: {team: sales}}
"""


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def counts(report):
    return {k: v for k, v in report.counts().items() if v}


def test_sync_survives_rate_limiting_by_honouring_retry_after():
    clock = FakeClock()

    def wait(seconds):  # "sleeping" advances the fake clock the limiter reads
        clock.now += seconds

    app = create_app(
        Settings(
            api_token=TOKEN,
            database_url="sqlite://",
            rate_limit_per_minute=60,
            rate_limit_burst=2,
        ),
        clock=clock,
    )
    slept: list[float] = []
    with TestClient(app) as http:
        client = PlatformClient(
            "http://testserver",
            TOKEN,
            http=http,
            retry=RetryPolicy(max_attempts=4),
            sleep=lambda s: (slept.append(s), wait(s)),
        )
        desired = parse_sources(YAML)
        assert counts(sync(client, desired)) == {"created": 5}
        assert slept and set(slept) == {1.0}  # waited exactly what Retry-After said
        assert counts(sync(client, desired)) == {"unchanged": 5}


def make_chaotic(seed, rate=0.5):
    app = create_app(
        Settings(
            api_token=TOKEN,
            database_url="sqlite://",
            chaos_rate=rate,
            chaos_seed=seed,
            chaos_timeout_s=0.001,
        )
    )
    slept: list[float] = []
    http = TestClient(app)
    client = PlatformClient(
        "http://testserver",
        TOKEN,
        http=http,
        retry=RetryPolicy(max_attempts=15),
        sleep=slept.append,
    )
    return client, slept, http


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_sync_converges_under_chaos_and_stays_idempotent(seed):
    client, slept, http = make_chaotic(seed)
    desired = parse_sources(YAML)
    with http:
        first = sync(client, desired)
        assert first.ok, first.to_dataframe()
        assert len(client.list_sources()) == 5  # no duplicates despite retried POSTs
        second = sync(client, desired)
        assert second.ok and counts(second) == {"unchanged": 5}


def test_chaos_really_forces_retries():
    client, slept, http = make_chaotic(seed=1)
    with http:
        assert sync(client, parse_sources(YAML)).ok
    assert len(slept) >= 3


def test_lost_create_responses_are_resolved_not_duplicated():
    """Every POST succeeds server-side but its response is lost the first time."""
    client, _, http = make_chaotic(seed=1, rate=1.0)
    with http:
        outcomes = iter(["lost_response", None] * 20)
        http.app.state.chaos.draw = lambda: next(outcomes)
        report = sync(client, parse_sources(YAML))
        assert report.ok
        assert len(client.list_sources()) == 5


def test_prune_under_chaos_tolerates_lost_delete_responses():
    client, _, http = make_chaotic(seed=1, rate=1.0)  # rate > 0 so the middleware is installed
    with http:
        http.app.state.chaos.draw = lambda: None  # populate without faults first
        sync(client, parse_sources(YAML))
        outcomes = iter(["lost_response", None] * 20)
        http.app.state.chaos.draw = lambda: next(outcomes)
        keep = parse_sources("version: 1\nsources:\n  - {name: orders-db, type: postgres}")
        report = sync(client, keep, prune=True)
        assert report.ok and counts(report)["deleted"] == 4
        http.app.state.chaos.draw = lambda: None
        assert [s.name for s in client.list_sources()] == ["orders-db"]


def test_delete_treats_404_as_already_gone():
    def handler(request):
        return httpx.Response(404, json={"detail": "gone"})

    client = PlatformClient(
        "http://x.test", "t", http=httpx.Client(transport=httpx.MockTransport(handler))
    )
    client.delete_source(1)  # must not raise


def test_delete_still_raises_other_errors():
    def handler(request):
        return httpx.Response(403, json={"detail": "no"})

    client = PlatformClient(
        "http://x.test", "t", http=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ApiError):
        client.delete_source(1)
