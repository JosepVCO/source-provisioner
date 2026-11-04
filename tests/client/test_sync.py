"""End-to-end: the real client against the real mock API (in-process)."""

import hashlib

import httpx
import pytest

from provisioner import PlatformClient, RetryPolicy, parse_sources, resolve, sync
from provisioner.schema import DesiredSource


def counts(report):
    return {k: v for k, v in report.counts().items() if v}


def test_first_run_creates_second_run_changes_nothing(platform, desired, api):
    assert counts(sync(platform, desired)) == {"created": 3}
    assert counts(sync(platform, desired)) == {"unchanged": 3}
    assert api.get("/v1/sources", headers=platform._headers).json()["total"] == 3


def test_edit_in_yaml_updates_only_that_source(platform, desired):
    sync(platform, desired)
    desired.sources[0].labels["team"] = "finance"
    report = sync(platform, desired)
    assert counts(report) == {"updated": 1, "unchanged": 2}
    assert "labels" in report.results[0].detail


def test_drift_made_by_hand_is_corrected(platform, desired):
    sync(platform, desired)
    remote = platform.find_by_name("customers-csv")
    platform.update_source(
        remote.id, DesiredSource(name="customers-csv", type="csv", enabled=False)
    )
    assert counts(sync(platform, desired)) == {"updated": 1, "unchanged": 2}


def test_dry_run_changes_nothing(platform, desired):
    report = sync(platform, desired, dry_run=True)
    assert report.dry_run and counts(report) == {"created": 3}
    assert platform.list_sources() == []


def test_prune_is_opt_in(platform, desired):
    sync(platform, desired)
    smaller = parse_sources("version: 1\nsources:\n  - {name: orders-db, type: postgres}")
    sync(platform, smaller)
    assert len(platform.list_sources()) == 3
    report = sync(platform, smaller, prune=True)
    assert counts(report)["deleted"] == 2
    assert [s.name for s in platform.list_sources()] == ["orders-db"]


class RejectsCreateOf:
    """Delegates to the real API, but answers 422 to the POST that creates one named source."""

    def __init__(self, api, name):
        self._api, self._name = api, name

    def request(self, method, url, **kwargs):
        if method == "POST" and kwargs["json"]["name"] == self._name:
            return httpx.Response(422, json={"detail": "rejected"})
        return self._api.request(method, url, **kwargs)


def test_one_failure_does_not_stop_the_rest(desired, api):
    client = PlatformClient(
        "http://testserver",
        "test-token",
        http=RejectsCreateOf(api, "customers-csv"),
        retry=RetryPolicy(max_attempts=2),
        sleep=lambda s: None,
    )
    report = sync(client, desired)
    assert counts(report) == {"created": 2, "failed": 1}
    assert not report.ok
    assert "rejected" in next(r for r in report.results if r.outcome == "failed").detail


def test_conflict_on_create_converges(platform, desired, monkeypatch):
    """Simulates a POST whose response was lost: the source exists when we create it."""
    platform.create_source(desired.sources[0])
    monkeypatch.setattr(platform, "list_sources", lambda: [])  # stale listing
    report = sync(platform, desired)
    assert report.results[0].outcome == "unchanged" and counts(report)["created"] == 2


def test_report_dataframe_and_render(platform, desired, capsys):
    report = sync(platform, desired)
    assert list(report.to_dataframe().columns) == ["name", "outcome", "detail"]
    report.render()
    assert "created=3" in capsys.readouterr().out


# --- extension points -------------------------------------------------------


def discovered():
    return [DesiredSource(name="discovered-acct", type="http_api", config={"account": "A1"})]


def stagger(sources):
    """Deterministic offsets: derived from the name, never random."""
    out = []
    for s in sources:
        offset = int(hashlib.sha256(s.name.encode()).hexdigest(), 16) % 60
        out.append(s.model_copy(update={"config": {**s.config, "schedule_offset_min": offset}}))
    return out


def template(sources):
    return [s.model_copy(update={"config": {"timeout_s": 30, **s.config}}) for s in sources]


def test_discoverers_and_transforms_stay_idempotent(platform, desired):
    kw = dict(discoverers=[discovered], transforms=[template, stagger])
    assert counts(sync(platform, desired, **kw)) == {"created": 4}
    assert counts(sync(platform, desired, **kw)) == {"unchanged": 4}
    stored = platform.find_by_name("discovered-acct")
    assert stored.config["timeout_s"] == 30 and 0 <= stored.config["schedule_offset_min"] < 60


def test_resolve_rejects_duplicates_from_discovery(desired):
    clash = lambda: [DesiredSource(name="orders-db", type="csv")]  # noqa: E731
    with pytest.raises(ValueError, match="duplicate"):
        resolve(desired.sources, discoverers=[clash])
