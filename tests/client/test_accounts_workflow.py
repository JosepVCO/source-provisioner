"""Accounts list, top-level fields, required fields, schema block, pre-flight, canary, report."""

import csv
import io

import httpx
import pytest
import yaml

from provisioner import (
    ApiError,
    CanaryFailed,
    ConfigError,
    PlatformClient,
    PreflightError,
    ProvisioningError,
    RetryPolicy,
    build_pipeline,
    check_bodies,
    load_sources,
    parse_sources,
    retry_document,
    sync,
    write_retry_file,
)
from provisioner.schema import KEY_LABEL

BLOCK = """
generate:
  - connector: http_api
    dataset: insights
    name_pattern: "ads-insights-{account_id}"
    template:
      config: {url: "https://x.test/{account_id}", authorization_id: "{authorization_id}"}
    schedule: {start: "03:00", interval_minutes: 5}
"""
TEXT = "version: 1\nparent_account: parent-demo\naccounts: [acct1001, acct1002, acct1003]\n" + BLOCK


def counts(report):
    return {k: v for k, v in report.counts().items() if v}


def run(client, text=TEXT, impersonated=True, **kw):
    file = parse_sources(text)
    auth = client.impersonate(file.acting_parent).authorization_id if impersonated else None
    d, t = build_pipeline(client, file, authorization_id=auth)
    return file, sync(client, file, discoverers=d, transforms=t, **kw)


# --- 1. accounts list ---------------------------------------------------------


def test_accounts_list_builds_sources_without_a_discovery_call(platform, api):
    seen = []
    api.event_hooks = {}
    original = platform._http.request

    def spy(method, url, **kw):
        seen.append(url)
        return original(method, url, **kw)

    platform._http.request = spy
    file, report = run(platform)
    assert counts(report) == {"created": 3}
    assert not any("source-accounts" in u for u in seen)
    names = sorted(s.name for s in platform.list_sources())
    assert names == ["ads-insights-acct1001", "ads-insights-acct1002", "ads-insights-acct1003"]


def test_accounts_and_discovery_together_are_rejected():
    text = TEXT + "discovery: {parent_account: parent-demo}\n"
    with pytest.raises(ConfigError, match="either 'accounts' or 'discovery', not both"):
        parse_sources(text)


def test_discovery_still_works():
    file = load_sources("sources/sources.generated.example.yaml")
    assert file.accounts is None and file.discovery is not None


@pytest.mark.parametrize(
    "text, expected",
    [
        (TEXT.replace("[acct1001, acct1002, acct1003]", "[a1, a1]"), "duplicate account id"),
        (TEXT.replace("[acct1001, acct1002, acct1003]", "[]"), "accounts"),
        (TEXT.replace("[acct1001, acct1002, acct1003]", "['bad id']"), "accounts.0"),
        (
            "version: 1\naccounts: [a1]\n",
            "'accounts' needs a 'generate' block",
        ),
    ],
)
def test_bad_accounts_are_rejected_before_any_call(text, expected):
    with pytest.raises(ConfigError, match=expected):
        parse_sources(text)


def test_example_file_loads():
    file = load_sources("sources/sources.accounts.example.yaml")
    assert file.accounts == ["acct1001", "acct1002", "acct1003"]
    assert file.generate[0].name_pattern == "ads-insights-{account_id}"


# --- 2. top-level fields, no secrets -----------------------------------------


def test_authorization_id_from_the_file_wins_over_impersonation(platform):
    own = platform.impersonate("parent-demo").authorization_id
    text = TEXT.replace("parent_account: parent-demo\n", f"authorization_id: {own}\n")
    file = parse_sources(text)
    d, t = build_pipeline(platform, file, authorization_id="auth-from-elsewhere")
    sources = sync(platform, file, dry_run=True, discoverers=d, transforms=t)
    assert counts(sources) == {"created": 3}
    [first] = [s for s in d[0]() if s.labels[KEY_LABEL].endswith("acct1001")]
    assert first.config["authorization_id"] == own


def test_template_using_authorization_without_a_value_fails_before_any_call(platform):
    file = parse_sources(TEXT)
    d, t = build_pipeline(platform, file)  # no impersonation, no top-level id
    with pytest.raises(ProvisioningError, match="no value for 'authorization_id'"):
        sync(platform, file, discoverers=d, transforms=t)
    assert platform.list_sources() == []


def test_a_token_key_is_not_accepted_anywhere_in_the_file():
    with pytest.raises(ConfigError, match="token"):
        parse_sources(TEXT + "token: s3cret\n")


def test_token_never_reaches_report_csv_or_logs(platform, tmp_path, capfd):
    file, report = run(platform)
    path = report.to_csv(tmp_path / "r.csv")
    out = capfd.readouterr()
    for text in (path.read_text(), out.out, out.err, str(report.results)):
        assert "test-token" not in text


# --- 4. required fields ------------------------------------------------------


@pytest.mark.parametrize(
    "drop, expected",
    [
        ('url: "https://x.test/{account_id}", ', "template.config.url: required for http_api"),
        (', authorization_id: "{authorization_id}"', "template.config.authorization_id: required"),
    ],
)
def test_required_config_is_reported_with_its_path(drop, expected):
    with pytest.raises(ConfigError, match=expected) as info:
        parse_sources(TEXT.replace(drop, ""))
    assert "generate.0" in str(info.value)


def test_other_config_stays_free_form():
    parse_sources(TEXT.replace("url:", "anything_else: 1, url:"))


# --- 5. schema block -----------------------------------------------------------


def test_schema_block_is_copied_as_is_into_config():
    text = TEXT.replace(
        "    schedule:",
        "      schema: [{name: day, type: date}, {name: spend, type: whatever}]\n    schedule:",
    )
    file = parse_sources(text)
    assert file.generate[0].template.table_schema[1].type == "whatever"  # not checked
    d, _ = build_pipeline(None, file, authorization_id="auth-x")
    [src, *_] = d[0]()
    assert src.config["schema"] == [
        {"name": "day", "type": "date"},
        {"name": "spend", "type": "whatever"},
    ]


def test_schema_is_optional_and_a_config_schema_key_is_reserved():
    assert parse_sources(TEXT).generate[0].template.table_schema is None
    with pytest.raises(ConfigError, match="'schema' is reserved"):
        parse_sources(TEXT.replace("authorization_id:", "schema: [], authorization_id:", 1))


# --- 6. pre-flight ---------------------------------------------------------------


def test_preflight_passes_for_good_bodies_and_dry_run_writes_nothing(platform):
    _, report = run(platform, dry_run=True, preflight=True)
    assert counts(report) == {"created": 3}
    assert platform.list_sources() == []


def stricter_spec(platform):
    """The real spec, made stricter for one account: acct1002 is no longer an accepted name."""
    spec = platform.get_openapi()
    spec["components"]["schemas"]["SourceIn"]["properties"]["name"]["pattern"] = "^(?!.*acct1002)"
    platform.get_openapi = lambda: spec


def test_preflight_reports_problems_per_account_in_a_dry_run(platform):
    stricter_spec(platform)
    _, report = run(platform, dry_run=True, preflight=True)
    failed = {r.account_id: r for r in report.failed()}
    assert counts(report) == {"created": 2, "failed": 1} and list(failed) == ["acct1002"]
    assert failed["acct1002"].detail.startswith("pre-flight: name")
    assert platform.list_sources() == []


def test_preflight_blocks_a_real_run_before_anything_is_sent(platform):
    stricter_spec(platform)
    with pytest.raises(PreflightError, match="acct1002: name"):
        run(platform, preflight=True)
    assert platform.list_sources() == []


def test_check_bodies_uses_the_apis_own_spec(platform):
    from provisioner.schema import DesiredSource

    spec = platform.get_openapi()
    assert "SourceIn" in spec["components"]["schemas"]
    good = DesiredSource(name="ok-name", type="postgres")
    assert check_bodies(spec, [good]) == []
    spec["components"]["schemas"]["SourceIn"]["properties"]["name"]["maxLength"] = 3
    [problem] = check_bodies(spec, [good])
    assert (problem.name, problem.path) == ("ok-name", "name")


# --- 7. canary -----------------------------------------------------------------


def stub_client(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return PlatformClient(
        "http://stub",
        "test-token",
        http=http,
        retry=RetryPolicy(max_attempts=3),
        sleep=lambda s: None,
    )


def make_stub(fail_for=None, status=403, message="authorization_id not in scope"):
    posts = []

    def handler(request):
        if request.url.path == "/openapi.json":
            return httpx.Response(200, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"items": [], "total": 0, "limit": 200, "offset": 0})
        body = __import__("json").loads(request.content)
        posts.append(body["name"])
        if fail_for is None or fail_for(body["name"]):
            return httpx.Response(status, json={"detail": message})
        return httpx.Response(201, json={**body, "id": len(posts), "version": 1})

    return stub_client(handler), posts


def test_canary_failure_stops_after_one_request_and_shows_the_exact_error():
    client, posts = make_stub()
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file, authorization_id="auth-x")
    with pytest.raises(CanaryFailed) as info:
        sync(client, file, discoverers=d, transforms=t, canary=True)
    assert posts == ["ads-insights-acct1001"]
    assert info.value.status_code == 403
    assert info.value.detail == "authorization_id not in scope"
    assert "HTTP 403" in str(info.value)
    assert info.value.report.failed()[0].account_id == "acct1001"


def test_canary_success_lets_the_rest_through_and_a_later_4xx_does_not_stop_others():
    client, posts = make_stub(fail_for=lambda n: n.endswith("acct1002"), status=404, message="gone")
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file, authorization_id="auth-x")
    report = sync(client, file, discoverers=d, transforms=t, canary=True)
    assert posts == [f"ads-insights-acct100{i}" for i in (1, 2, 3)]  # no retry of the 404
    assert counts(report) == {"created": 2, "failed": 1}


def test_canary_failure_on_the_real_api_is_a_scope_error_and_fixing_it_recovers(platform):
    wrong = TEXT.replace("parent_account: parent-demo\n", "authorization_id: auth-not-mine\n")
    file = parse_sources(wrong)
    platform.impersonate("parent-demo")
    d, t = build_pipeline(platform, file)
    with pytest.raises(CanaryFailed) as info:
        sync(platform, file, discoverers=d, transforms=t, canary=True)
    assert info.value.status_code == 403 and "not in scope" in info.value.detail
    assert platform.list_sources() == []
    _, report = run(platform, canary=True)  # YAML fixed: the impersonation id is used
    assert counts(report) == {"created": 3}


# --- 8. retry rules ---------------------------------------------------------------


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_these_statuses_are_never_retried(status):
    client, posts = make_stub(status=status, message="nope")
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file, authorization_id="auth-x")
    report = sync(client, file, discoverers=d, transforms=t)
    assert len(posts) == 3 and counts(report) == {"failed": 3}
    assert {r.detail for r in report.results} == {"nope"}
    assert {r.status for r in report.results} == {status}


@pytest.mark.parametrize("status", [429, 500, 503])
def test_these_statuses_are_retried(status):
    client, posts = make_stub(status=status)
    with pytest.raises(ApiError):
        client.create_source(
            parse_sources("version: 1\nsources: [{name: ab, type: csv}]").sources[0]
        )
    assert len(posts) == 3


# --- 9. report and retry file ---------------------------------------------------------


def fail_one_account_report():
    client, _ = make_stub(
        fail_for=lambda n: n.endswith("acct1002"), status=403, message="no access"
    )
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file, authorization_id="auth-x")
    return file, sync(client, file, discoverers=d, transforms=t)


def test_csv_has_one_row_per_account_with_status_and_message(tmp_path):
    _, report = fail_one_account_report()
    path = report.to_csv(tmp_path / "out" / "report.csv")
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    assert list(rows[0]) == ["source_name", "account_id", "outcome", "http_status", "message"]
    by_account = {r["account_id"]: r for r in rows}
    assert by_account["acct1001"]["outcome"] == "created"
    assert by_account["acct1001"]["http_status"] == "201"
    assert by_account["acct1002"]["outcome"] == "failed"
    assert (by_account["acct1002"]["http_status"], by_account["acct1002"]["message"]) == (
        "403",
        "no access",
    )


def test_retry_file_has_only_failed_accounts_and_keeps_their_start_times(tmp_path):
    file, report = fail_one_account_report()
    path = write_retry_file(file, report, tmp_path / "retry.yaml")
    retry = load_sources(path)
    assert retry.accounts == ["acct1002"]
    assert retry.schedule_accounts == ["acct1001", "acct1002", "acct1003"]
    d, t = build_pipeline(None, retry, authorization_id="auth-x")
    [src] = t[0](d[0]())
    assert src.config["schedule"]["start_time"] == "03:05"  # the slot it had in the full run
    assert "auth-x" not in path.read_text()


def test_retry_file_is_rerunnable_and_idempotent(platform, tmp_path):
    file, first = run(platform)
    assert write_retry_file(file, first, tmp_path / "x.yaml") is None  # nothing failed
    assert retry_document(file, first) is None


def test_retry_file_for_a_discovery_file_is_refused_with_a_reason():
    file = load_sources("sources/sources.generated.example.yaml")
    from provisioner.report import Report, Result

    report = Report(results=[Result("x", "failed", "boom", 403, "acct1001")])
    with pytest.raises(ProvisioningError, match="needs an 'accounts' list"):
        retry_document(file, report)


def test_retry_yaml_is_plain_yaml(tmp_path):
    file, report = fail_one_account_report()
    path = write_retry_file(file, report, tmp_path / "retry.yaml")
    assert yaml.safe_load(path.read_text())["version"] == 1


# --- 10. names ----------------------------------------------------------------


def test_name_pattern_example_gives_ads_style_names():
    d, _ = build_pipeline(None, parse_sources(TEXT), authorization_id="auth-x")
    assert [s.name for s in d[0]()][0] == "ads-insights-acct1001"
