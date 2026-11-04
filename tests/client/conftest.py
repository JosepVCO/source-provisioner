import pytest
from fastapi.testclient import TestClient

from api.mock_platform.config import Settings
from api.mock_platform.main import create_app
from provisioner import PlatformClient, RetryPolicy, parse_sources

TOKEN = "test-token"

YAML = """
version: 1
sources:
  - {name: orders-db, type: postgres, config: {host: a.test}, labels: {team: sales}}
  - {name: customers-csv, type: csv, config: {path: /x.csv}}
  - {name: weather-feed, type: http_api, enabled: false}
"""


@pytest.fixture
def desired():
    return parse_sources(YAML)


@pytest.fixture
def api():
    """The real mock API, in-process, with an isolated in-memory database."""
    app = create_app(Settings(api_token=TOKEN, database_url="sqlite://"))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def platform(api):
    sleeps: list[float] = []
    client = PlatformClient(
        "http://testserver",
        TOKEN,
        http=api,
        retry=RetryPolicy(max_attempts=3),
        sleep=sleeps.append,
    )
    client.sleeps = sleeps
    return client


@pytest.fixture
def make_platform():
    """Factory: (client, http) against a fresh in-memory API with the given settings."""
    from contextlib import ExitStack

    stack = ExitStack()

    def factory(*, max_attempts=3, fake_clock=False, **settings):
        """`fake_clock` makes the client's sleeping advance the rate limiter's clock."""
        settings.setdefault("chaos_timeout_s", 0.001)
        now = [0.0]
        clock = {"clock": lambda: now[0]} if fake_clock else {}
        app = create_app(Settings(api_token=TOKEN, database_url="sqlite://", **settings), **clock)
        http = stack.enter_context(TestClient(app))
        sleeps: list[float] = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        client = PlatformClient(
            "http://testserver",
            TOKEN,
            http=http,
            retry=RetryPolicy(max_attempts=max_attempts),
            sleep=sleep,
        )
        client.sleeps = sleeps
        return client, http

    yield factory
    stack.close()
