import pytest
from fastapi.testclient import TestClient

from api.mock_platform.config import Settings
from api.mock_platform.discovery import accounts_for
from api.mock_platform.main import create_app

TOKEN = "test-token"
PARENT = {"X-Parent-Account": "parent-demo"}


def make_client(**settings):
    settings.setdefault("chaos_timeout_s", 0.001)
    app = create_app(Settings(api_token=TOKEN, database_url="sqlite://", **settings))
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    return c


def fetch(client, **params):
    return client.get("/v1/source-accounts", headers=PARENT, params=params)


def test_lists_accounts_with_only_an_authorization_id(client):
    body = fetch(client).json()
    assert body["total"] == 8 and len(body["items"]) == 8
    first = body["items"][0]
    assert set(first) == {"account_id", "display_name", "authorization_id"}
    assert first["account_id"] == "acct1001" and first["authorization_id"].startswith("auth-")


def test_requires_token(anon_client):
    assert anon_client.get("/v1/source-accounts", headers=PARENT).status_code == 401


def test_parent_header_is_required_and_must_exist(client):
    assert client.get("/v1/source-accounts").status_code == 422
    r = client.get("/v1/source-accounts", headers={"X-Parent-Account": "nope"})
    assert r.status_code == 404


def test_same_settings_give_the_same_accounts():
    with make_client(discovery_seed=7) as a, make_client(discovery_seed=7) as b:
        assert fetch(a).json() == fetch(b).json()
    with make_client(discovery_seed=8) as c, make_client(discovery_seed=7) as d:
        assert fetch(c).json() != fetch(d).json()


def test_parents_have_different_accounts():
    assert accounts_for("parent-a", 1, 5) != accounts_for("parent-b", 1, 5)
    assert accounts_for("parent-a", 1, 5) == accounts_for("parent-a", 1, 5)


def test_pagination():
    with make_client(discovery_accounts=25) as c:
        page = fetch(c, limit=10, offset=20).json()
        assert page["total"] == 25 and [i["account_id"] for i in page["items"]][0] == "acct1021"
        assert len(page["items"]) == 5
        everything = [a for o in (0, 10, 20) for a in fetch(c, limit=10, offset=o).json()["items"]]
        assert len({a["account_id"] for a in everything}) == 25


def test_rate_limited_like_the_other_endpoints():
    with make_client(rate_limit_per_minute=60, rate_limit_burst=1) as c:
        assert fetch(c).status_code == 200
        limited = fetch(c)
        assert limited.status_code == 429 and limited.headers["retry-after"] == "1"


def test_chaos_applies_to_discovery_too():
    with make_client(chaos_rate=1.0) as c:
        c.app.state.chaos.draw = lambda: "error_500"
        r = fetch(c)
        assert r.status_code == 500 and r.headers["x-chaos"] == "error_500"


@pytest.mark.parametrize("count", [-1, 10_001])
def test_account_count_is_bounded(count):
    with pytest.raises(ValueError, match="discovery_accounts"):
        Settings(api_token="t", discovery_accounts=count)
