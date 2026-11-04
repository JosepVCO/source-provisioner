from provisioner import plan
from provisioner.schema import DesiredSource, RemoteSource


def desired(name="a-src", **kw):
    return DesiredSource(name=name, type=kw.pop("type", "csv"), **kw)


def remote(name="a-src", **kw):
    base = dict(id=1, name=name, type="csv", enabled=True, config={}, labels={}, version=7)
    return RemoteSource(**{**base, **kw})


def kinds(actions):
    return [(a.kind, a.name) for a in actions]


def test_create_when_missing():
    assert kinds(plan([desired()], [])) == [("create", "a-src")]


def test_unchanged_ignores_server_fields_and_key_order():
    d = desired(config={"x": 1, "y": 2})
    r = remote(config={"y": 2, "x": 1}, id=99, version=42)
    assert kinds(plan([d], [r])) == [("unchanged", "a-src")]


def test_update_reports_changed_fields():
    [a] = plan([desired(enabled=False, labels={"t": "1"})], [remote()])
    assert a.kind == "update"
    assert a.changes == {"enabled": (True, False), "labels": ({}, {"t": "1"})}


def test_extra_remote_sources_kept_unless_prune():
    extra = remote("other-src", id=2)
    assert kinds(plan([desired()], [remote(), extra])) == [("unchanged", "a-src")]
    assert ("delete", "other-src") in kinds(plan([desired()], [remote(), extra], prune=True))
