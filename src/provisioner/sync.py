"""Idempotent synchronisation: make the platform match the desired state."""

from collections.abc import Sequence

import httpx

from .client import ApiError, PlatformClient
from .diff import Action, diff_source, plan
from .extend import Discoverer, Transform, resolve
from .logs import get_logger
from .report import Report, Result
from .schema import KEY_LABEL, SourcesFile

log = get_logger()


def _describe(action: Action) -> str:
    parts = []
    if action.kind == "update":
        parts.append("changed: " + ", ".join(action.changes))
    if action.desired is not None:
        schedule = action.desired.config.get("schedule")
        if action.kind == "create" and isinstance(schedule, dict):
            parts.append(f"starts {schedule.get('start_time')} {schedule.get('timezone')}")
        if action.remote is not None and action.remote.name != action.desired.name:
            parts.append(f"name kept as renamed (pattern: {action.desired.name})")
    return "; ".join(parts)


def sync(
    client: PlatformClient,
    desired: SourcesFile,
    *,
    dry_run: bool = False,
    prune: bool = False,
    discoverers: Sequence[Discoverer] = (),
    transforms: Sequence[Transform] = (),
) -> Report:
    """Create, update or leave alone each declared source.

    Sources absent from the file are only deleted when ``prune`` is set.
    A failure on one source is recorded and does not stop the others.
    ``discoverers`` and ``transforms`` are optional extension points, see ``extend``.
    """
    wanted = resolve(desired.sources, discoverers=discoverers, transforms=transforms)
    actions = plan(wanted, client.list_sources(), prune=prune)
    report = Report(dry_run=dry_run)
    for action in actions:
        if dry_run or action.kind == "unchanged":
            report.results.append(_planned_result(action))
            continue
        try:
            report.results.append(_apply(client, action))
        except (ApiError, httpx.TransportError) as exc:
            log.error("action_failed", name=action.name, kind=action.kind, error=str(exc))
            report.results.append(Result(action.name, "failed", str(exc)))
    log.info("sync_finished", dry_run=dry_run, **report.counts())
    return report


def _planned_result(action: Action) -> Result:
    outcome = {
        "create": "created",
        "update": "updated",
        "unchanged": "unchanged",
        "delete": "deleted",
    }[action.kind]
    return Result(action.name, outcome, _describe(action))


def _apply(client: PlatformClient, action: Action) -> Result:
    if action.kind == "create":
        assert action.desired is not None
        try:
            client.create_source(action.desired)
        except ApiError as exc:
            if exc.status_code != 409:
                raise
            # Someone created it after we listed (or a retried POST landed
            # but its response was lost). Converge instead of failing.
            return _converge(client, action)
        return Result(action.name, "created", _describe(action))
    if action.kind == "update":
        assert action.desired is not None and action.remote is not None
        client.update_source(action.remote.id, action.desired, keep_name=action.remote.name)
        return Result(action.name, "updated", _describe(action))
    assert action.remote is not None  # delete
    client.delete_source(action.remote.id)
    return Result(action.name, "deleted")


def _converge(client: PlatformClient, action: Action) -> Result:
    assert action.desired is not None
    key = action.desired.labels.get(KEY_LABEL)
    # A generated source is looked up by its key, not its name: the name that conflicted may
    # belong to another account's source, which must never be overwritten.
    existing = client.find_by_key(key) if key else client.find_by_name(action.name)
    if existing is None:
        raise ApiError(
            409,
            f"name '{action.name}' is taken by a source that is not "
            + (f"the one for key '{key}'" if key else "visible"),
        )
    changes = diff_source(action.desired, existing)
    if not changes:
        return Result(action.name, "unchanged", "already existed")
    client.update_source(existing.id, action.desired, keep_name=existing.name)
    return Result(action.name, "updated", "changed: " + ", ".join(changes))
