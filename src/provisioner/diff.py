"""Pure desired-vs-actual comparison. No I/O, so it is trivial to test."""

from dataclasses import dataclass, field
from typing import Any, Literal

from .schema import KEY_LABEL, DesiredSource, RemoteSource

ActionKind = Literal["create", "update", "unchanged", "delete"]

# Only fields the user declares are compared. Server-generated ones
# (id, version, timestamps) never take part in the diff.
COMPARED_FIELDS = ("type", "enabled", "config", "labels")


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    name: str
    desired: DesiredSource | None = None
    remote: RemoteSource | None = None
    changes: dict[str, tuple[Any, Any]] = field(default_factory=dict)  # field -> (old, new)


def diff_source(desired: DesiredSource, remote: RemoteSource) -> dict[str, tuple[Any, Any]]:
    return {
        f: (getattr(remote, f), getattr(desired, f))
        for f in COMPARED_FIELDS
        if getattr(remote, f) != getattr(desired, f)
    }


def plan(
    desired: list[DesiredSource], remote: list[RemoteSource], *, prune: bool = False
) -> list[Action]:
    """Compare declared sources with what exists.

    A generated source (it carries the ``managed-key`` label) is matched by that key,
    so it is still recognised after someone renames it; its current name is kept.
    Every other source is matched by name. Name is never part of the comparison.
    """
    by_name = {r.name: r for r in remote}
    by_key: dict[str, RemoteSource] = {}
    for r in sorted(remote, key=lambda r: r.id):
        if key := r.labels.get(KEY_LABEL):
            by_key.setdefault(key, r)  # if a key is duplicated on the server, the oldest wins
    actions: list[Action] = []
    matched: set[int] = set()
    for d in desired:
        key = d.labels.get(KEY_LABEL)
        r = by_key.get(key) if key else by_name.get(d.name)
        if r is None and key:
            # Fall back to the name only for a source nobody has tagged yet; one that carries
            # another key belongs to a different account and must not be taken over.
            candidate = by_name.get(d.name)
            r = candidate if candidate and KEY_LABEL not in candidate.labels else None
        if r is None:
            actions.append(Action("create", d.name, desired=d))
            continue
        matched.add(r.id)
        if changes := diff_source(d, r):
            actions.append(Action("update", r.name, desired=d, remote=r, changes=changes))
        else:
            actions.append(Action("unchanged", r.name, desired=d, remote=r))
    if prune:
        actions.extend(Action("delete", r.name, remote=r) for r in remote if r.id not in matched)
    return actions
