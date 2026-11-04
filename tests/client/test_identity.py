"""A generated source is recognised by its key, so renaming it by hand is safe."""

import pytest

from provisioner import build_pipeline, parse_sources, plan, resolve, sync
from provisioner.schema import KEY_LABEL, DesiredSource, RemoteSource

TEXT = """
version: 1
discovery: {parent_account: parent-demo}
generate:
  - connector: http_api
    dataset: orders
    template:
      config: {url: "https://x.test/{account_id}"}
    schedule: {start: "02:00"}
"""


@pytest.fixture
def world(make_platform):
    client, http = make_platform(discovery_accounts=3)
    file = parse_sources(TEXT)

    def run(text=None, **kw):
        f = parse_sources(text) if text else file
        d, t = build_pipeline(client, f)
        return sync(client, f, discoverers=d, transforms=t, **kw)

    run()
    return client, run


def counts(report):
    return {k: v for k, v in report.counts().items() if v}


def remote_by_account(client, account):
    return next(s for s in client.list_sources() if s.labels[KEY_LABEL].endswith(account))


def rename(client, account, new_name):
    r = remote_by_account(client, account)
    desired = DesiredSource(
        name=r.name, type=r.type, enabled=r.enabled, config=r.config, labels=r.labels
    )
    client.update_source(r.id, desired, keep_name=new_name)


def test_a_manual_rename_is_not_reverted_and_nothing_is_recreated(world):
    client, run = world
    rename(client, "acct1002", "customer-chosen-name")
    report = run()
    assert counts(report) == {"unchanged": 3}
    assert len(client.list_sources()) == 3
    assert remote_by_account(client, "acct1002").name == "customer-chosen-name"
    renamed = next(r for r in report.results if r.name == "customer-chosen-name")
    assert "name kept as renamed" in renamed.detail


def test_a_renamed_source_still_receives_real_updates_under_its_new_name(world):
    client, run = world
    rename(client, "acct1002", "customer-chosen-name")
    report = run(TEXT.replace('start: "02:00"', 'start: "03:00"'))
    assert counts(report) == {"updated": 3}
    renamed = remote_by_account(client, "acct1002")
    assert renamed.name == "customer-chosen-name"
    assert renamed.config["schedule"]["start_time"] == "03:01"


def test_changing_the_name_pattern_later_does_not_rename_or_duplicate(world):
    client, run = world
    names = sorted(s.name for s in client.list_sources())
    report = run(
        TEXT.replace("dataset: orders", "dataset: orders\n    name_pattern: 'src-{account_id}'")
    )
    assert counts(report) == {"unchanged": 3}
    assert sorted(s.name for s in client.list_sources()) == names


def test_prune_keeps_a_renamed_source_and_removes_an_account_that_disappeared(make_platform):
    client, _ = make_platform(discovery_accounts=3)
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file)
    sync(client, file, discoverers=d, transforms=t)
    rename(client, "acct1001", "mine")
    # "acct1003 vanished upstream": discovery now returns only two of the three accounts
    two = lambda: [s for s in d[0]() if not s.labels[KEY_LABEL].endswith("acct1003")]  # noqa: E731
    report = sync(client, file, discoverers=[two], transforms=t, prune=True)
    assert counts(report) == {"unchanged": 2, "deleted": 1}
    assert sorted(s.labels[KEY_LABEL][-8:] for s in client.list_sources()) == [
        "acct1001",
        "acct1002",
    ]
    assert any(s.name == "mine" for s in client.list_sources())


def test_hand_made_source_with_the_expected_name_is_adopted_and_tagged(make_platform):
    client, _ = make_platform(discovery_accounts=1)
    client.create_source(DesiredSource(name="http_api-orders-acct1001", type="csv"))
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file)
    assert counts(sync(client, file, discoverers=d, transforms=t)) == {"updated": 1}
    [only] = client.list_sources()
    assert only.type == "http_api" and KEY_LABEL in only.labels


def test_a_name_used_by_another_accounts_source_is_never_taken_over(make_platform):
    client, _ = make_platform(discovery_accounts=2)
    other = DesiredSource(
        name="http_api-orders-acct1001", type="csv", labels={KEY_LABEL: "csv/other/acct9"}
    )
    client.create_source(other)
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file)
    report = sync(client, file, discoverers=d, transforms=t)
    assert counts(report) == {"created": 1, "failed": 1}
    failed = next(r for r in report.results if r.outcome == "failed")
    assert "is taken by a source that is not the one for key" in failed.detail
    untouched = next(s for s in client.list_sources() if s.name == other.name)
    assert untouched.type == "csv" and untouched.labels[KEY_LABEL] == "csv/other/acct9"


def test_removing_only_the_tag_is_repaired_by_name(world):
    client, run = world
    r = remote_by_account(client, "acct1003")
    client.update_source(
        r.id,
        DesiredSource(name=r.name, type=r.type, config=r.config, labels={}),
        keep_name=r.name,
    )
    assert counts(run()) == {"updated": 1, "unchanged": 2}
    assert KEY_LABEL in remote_by_account(client, "acct1003").labels


def test_known_limit_removing_the_tag_and_renaming_leaves_a_duplicate(world):
    """Documented limitation: with neither key nor name, the source cannot be recognised."""
    client, run = world
    r = remote_by_account(client, "acct1003")
    client.update_source(
        r.id,
        DesiredSource(name=r.name, type=r.type, config=r.config, labels={}),
        keep_name="orphan",
    )
    assert counts(run()) == {"created": 1, "unchanged": 2}
    assert len(client.list_sources()) == 4


def test_a_lost_create_response_converges_by_key(make_platform):
    client, _ = make_platform(discovery_accounts=2)
    file = parse_sources(TEXT)
    d, t = build_pipeline(client, file)
    wanted = resolve(file.sources, discoverers=d, transforms=t)
    client.create_source(wanted[0])  # the POST landed, its response was lost
    real, calls = client.list_sources, []

    def stale_once():
        calls.append(1)
        return [] if len(calls) == 1 else real()

    client.list_sources = stale_once  # the first listing does not show it yet
    report = sync(client, file, discoverers=d, transforms=t)
    assert report.ok and len(real()) == 2


# --- plan() on its own ---------------------------------------------------------


def remote(id, name, key=None, **kw):
    labels = {KEY_LABEL: key} if key else {}
    base = dict(id=id, name=name, type="csv", enabled=True, config={}, labels=labels, version=1)
    return RemoteSource(**{**base, **kw})


def desired(name, key=None):
    return DesiredSource(name=name, type="csv", labels={KEY_LABEL: key} if key else {})


def test_plan_matches_by_key_before_name():
    [a] = plan([desired("pattern-name", "k/1")], [remote(5, "renamed", "k/1")])
    assert a.kind == "unchanged" and a.name == "renamed" and a.remote.id == 5


def test_plan_without_a_key_still_matches_by_name():
    assert [a.kind for a in plan([desired("same")], [remote(1, "same")])] == ["unchanged"]


def test_plan_picks_the_oldest_when_a_key_is_duplicated_on_the_server():
    [a] = plan(
        [desired("pattern-name", "k/1")], [remote(9, "newer", "k/1"), remote(2, "older", "k/1")]
    )
    assert a.remote.id == 2


def test_resolve_rejects_two_sources_with_the_same_key():
    clash = lambda: [desired("one", "k/1"), desired("two", "k/1")]  # noqa: E731
    with pytest.raises(ValueError, match="duplicate source key"):
        resolve([], discoverers=[clash])
