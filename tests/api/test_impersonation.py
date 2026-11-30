BODY = {"parent_account": "parent-demo"}


def source(auth):
    return {"name": "ads-one", "type": "http_api", "config": {"authorization_id": auth}}


def test_impersonation_returns_an_authorization_id_and_never_a_secret(client):
    response = client.post("/v1/impersonation", json=BODY)
    assert response.status_code == 200
    body = response.json()
    assert body["parent_account"] == "parent-demo" and body["authorization_id"].startswith("auth-")
    assert set(body) == {"parent_account", "authorization_id"}
    assert client.post("/v1/impersonation", json=BODY).json() == body  # deterministic


def test_unknown_parent_is_404_and_a_token_is_required(client):
    assert client.post("/v1/impersonation", json={"parent_account": "nope"}).status_code == 404
    client.headers.pop("Authorization")
    assert client.post("/v1/impersonation", json=BODY).status_code == 401


def test_acting_as_limits_which_authorization_a_source_may_use(client):
    own = client.post("/v1/impersonation", json=BODY).json()["authorization_id"]
    headers = {"X-Acting-As": "parent-demo"}
    refused = client.post("/v1/sources", json=source("auth-other"), headers=headers)
    assert refused.status_code == 403 and "not in scope" in refused.json()["detail"]
    assert client.post("/v1/sources", json=source(own), headers=headers).status_code == 201


def test_account_authorizations_are_in_scope_and_no_header_means_no_check(client):
    headers = {"X-Acting-As": "parent-demo"}
    account = client.get("/v1/source-accounts", headers={"X-Parent-Account": "parent-demo"}).json()[
        "items"
    ][0]
    assert (
        client.post("/v1/sources", json=source(account["authorization_id"]), headers=headers)
    ).status_code == 201
    other = {**source("anything"), "name": "ads-two"}
    assert client.post("/v1/sources", json=other).status_code == 201


def test_acting_as_an_unknown_parent_is_404(client):
    response = client.post("/v1/sources", json=source("x"), headers={"X-Acting-As": "nope"})
    assert response.status_code == 404


def test_openapi_spec_describes_the_create_request(client):
    spec = client.get("/openapi.json").json()
    ref = spec["paths"]["/v1/sources"]["post"]["requestBody"]["content"]["application/json"]
    assert ref["schema"]["$ref"].endswith("/SourceIn")
