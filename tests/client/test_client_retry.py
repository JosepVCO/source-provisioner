import httpx
import pytest

from provisioner import ApiError, PlatformClient, RetryPolicy
from provisioner.schema import DesiredSource

OK_PAGE = {"items": [], "total": 0, "limit": 200, "offset": 0}


def make(responses, **kw):
    """Client whose transport replays `responses` (Response or Exception) in order."""
    calls = []
    queue = list(responses)

    def handler(request):
        calls.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    sleeps: list[float] = []
    client = PlatformClient(
        "http://x.test",
        "tok",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        retry=kw.pop("retry", RetryPolicy(max_attempts=4, base_delay=1, max_delay=10)),
        sleep=sleeps.append,
        rand=lambda: 0.0,
        **kw,
    )
    return client, calls, sleeps


def test_retries_5xx_with_exponential_backoff():
    client, calls, sleeps = make(
        [httpx.Response(500), httpx.Response(503), httpx.Response(200, json=OK_PAGE)]
    )
    assert client.list_sources() == []
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]  # equal jitter with rand=0: half of 1s, half of 2s


def test_honours_retry_after_on_429():
    client, _, sleeps = make(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json=OK_PAGE)]
    )
    client.list_sources()
    assert sleeps == [7.0]


def test_retry_after_is_capped():
    client, _, sleeps = make(
        [httpx.Response(429, headers={"Retry-After": "999"}), httpx.Response(200, json=OK_PAGE)]
    )
    client.list_sources()
    assert sleeps == [10.0]


def test_retries_network_errors():
    client, calls, _ = make([httpx.ConnectTimeout("slow"), httpx.Response(200, json=OK_PAGE)])
    client.list_sources()
    assert len(calls) == 2


def test_gives_up_after_max_attempts():
    client, calls, _ = make([httpx.Response(500, json={"detail": "boom"})] * 4)
    with pytest.raises(ApiError, match="boom") as exc:
        client.list_sources()
    assert exc.value.status_code == 500 and len(calls) == 4


def test_gives_up_on_persistent_network_error():
    client, calls, _ = make([httpx.ConnectError("down")] * 4)
    with pytest.raises(ApiError) as exc:
        client.list_sources()
    assert exc.value.status_code is None and len(calls) == 4


@pytest.mark.parametrize("status", [401, 404, 409, 422])
def test_client_errors_are_not_retried(status):
    client, calls, sleeps = make([httpx.Response(status, json={"detail": "nope"})])
    with pytest.raises(ApiError) as exc:
        client.create_source(DesiredSource(name="abc", type="csv"))
    assert exc.value.status_code == status and len(calls) == 1 and sleeps == []


def test_sends_bearer_token():
    client, calls, _ = make([httpx.Response(200, json=OK_PAGE)])
    client.list_sources()
    assert calls[0].headers["Authorization"] == "Bearer tok"
