import pytest

PAYLOAD = {
    "name": "orders-db",
    "type": "postgres",
    "config": {"host": "db.example.test", "port": 5432},
    "labels": {"team": "demo"},
}


def create(client, **overrides):
    return client.post("/v1/sources", json={**PAYLOAD, **overrides})


def test_health_is_public(anon_client):
    assert anon_client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic test-token"}],
)
def test_auth_rejected(anon_client, headers):
    r = anon_client.get("/v1/sources", headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_create_and_read(client):
    r = create(client)
    assert r.status_code == 201
    body = r.json()
    assert body["version"] == 1
    assert body["enabled"] is True
    assert body["config"] == PAYLOAD["config"]
    assert client.get(f"/v1/sources/{body['id']}").json() == body


def test_duplicate_name_conflicts(client):
    assert create(client).status_code == 201
    assert create(client).status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [{"name": "Bad Name"}, {"name": "x"}, {"type": "mongodb"}, {"unknown": 1}],
)
def test_validation_errors(client, overrides):
    assert create(client, **overrides).status_code == 422


def test_read_missing_is_404(client):
    assert client.get("/v1/sources/999").status_code == 404


def test_list_pagination_and_name_filter(client):
    for i in range(3):
        create(client, name=f"source-{i}")
    page = client.get("/v1/sources", params={"limit": 2, "offset": 1}).json()
    assert page["total"] == 3
    assert [s["name"] for s in page["items"]] == ["source-1", "source-2"]
    hit = client.get("/v1/sources", params={"name": "source-0"}).json()
    assert hit["total"] == 1 and hit["items"][0]["name"] == "source-0"
    assert client.get("/v1/sources", params={"name": "nope"}).json()["items"] == []


def test_put_replaces_and_bumps_version(client):
    created = create(client).json()
    r = client.put(
        f"/v1/sources/{created['id']}",
        json={**PAYLOAD, "enabled": False, "config": {"host": "other"}},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == 2
    assert body["enabled"] is False
    assert body["config"] == {"host": "other"}
    assert body["created_at"] == created["created_at"]
    assert body["updated_at"] >= created["updated_at"]


def test_put_to_existing_name_conflicts(client):
    create(client, name="first")
    second = create(client, name="second").json()
    r = client.put(f"/v1/sources/{second['id']}", json={**PAYLOAD, "name": "first"})
    assert r.status_code == 409
    assert client.get(f"/v1/sources/{second['id']}").json()["name"] == "second"


def test_put_missing_is_404(client):
    assert client.put("/v1/sources/999", json=PAYLOAD).status_code == 404


def test_delete(client):
    sid = create(client).json()["id"]
    assert client.delete(f"/v1/sources/{sid}").status_code == 204
    assert client.get(f"/v1/sources/{sid}").status_code == 404
    assert client.delete(f"/v1/sources/{sid}").status_code == 404
