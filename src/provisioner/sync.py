"""Idempotent synchronisation: make the platform match the desired state."""

from collections.abc import Sequence

import httpx

from .client import ApiError, PlatformClient
from .diff import Action, diff_source, plan
from .extend import Discoverer, Transform, resolve
from .logs import get_logger
from .preflight import PreflightError, check_bodies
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


class CanaryFailed(Exception):
    """The first source failed, so the rest was not sent. Fix the YAML and run again."""

    def __init__(self, result: Result, report: Report):
        self.result = result
        self.report = report
        self.status_code = result.status
        self.detail = result.detail
        super().__init__(
            f"Canary failed for '{result.name}' (HTTP {result.status or 'none'}): {result.detail}"
        )


def _account_of(action: Action) -> str:
    source = action.desired or action.remote
    key = source.labels.get(KEY_LABEL, "") if source else ""
    return key.rsplit("/", 1)[-1] if key else ""


def sync(
    client: PlatformClient,
    desired: SourcesFile,
    *,
    dry_run: bool = False,
    prune: bool = False,
    discoverers: Sequence[Discoverer] = (),
    transforms: Sequence[Transform] = (),
    preflight: bool = False,
    canary: bool = False,
) -> Report:
    """Create, update or leave alone each declared source.

    Sources absent from the file are only deleted when ``prune`` is set.
    A failure on one source is recorded and does not stop the others.
    ``discoverers`` and ``transforms`` are optional extension points, see ``extend``.

    ``preflight`` validates every body against the API's OpenAPI spec first. In a dry run a
    source with problems shows as ``failed``; in a real run ``PreflightError`` is raised
    before anything is sent. ``canary`` sends the first source that needs a change on its
    own; if it fails, ``CanaryFailed`` is raised and the rest is not sent.
    """
    wanted = resolve(desired.sources, discoverers=discoverers, transforms=transforms)
    problems = check_bodies(client.get_openapi(), wanted) if preflight else []
    if problems and not dry_run:
        raise PreflightError(problems)
    problem_text: dict[str, list[str]] = {}
    for problem in problems:
        problem_text.setdefault(problem.name, []).append(
            f"{problem.path or '<body>'}: {problem.message}"
        )
    actions = plan(wanted, client.list_sources(), prune=prune)
    report = Report(dry_run=dry_run)
    canary_pending = canary and not dry_run
    for action in actions:
        account_id = _account_of(action)
        if action.desired is not None and action.desired.name in problem_text:
            detail = "pre-flight: " + "; ".join(problem_text[action.desired.name])
            report.results.append(Result(action.name, "failed", detail, None, account_id))
            continue
        if dry_run or action.kind == "unchanged":
            report.results.append(_planned_result(action, account_id))
            continue
        try:
            report.results.append(_apply(client, action, account_id))
        except (ApiError, httpx.TransportError) as exc:
            log.error("action_failed", name=action.name, kind=action.kind, error=str(exc))
            status = exc.status_code if isinstance(exc, ApiError) else None
            detail = exc.detail if isinstance(exc, ApiError) else str(exc)
            failure = Result(action.name, "failed", detail, status, account_id)
            report.results.append(failure)
            if canary_pending:
                log.error("canary_failed", name=action.name, status=status)
                raise CanaryFailed(failure, report) from exc
        if canary_pending:  # a failed canary raised above, so this one went through
            canary_pending = False
            log.info("canary_ok", name=action.name)
    log.info("sync_finished", dry_run=dry_run, **report.counts())
    return report


def _planned_result(action: Action, account_id: str = "") -> Result:
    outcome = {
        "create": "created",
        "update": "updated",
        "unchanged": "unchanged",
        "delete": "deleted",
    }[action.kind]
    return Result(action.name, outcome, _describe(action), None, account_id)


def _apply(client: PlatformClient, action: Action, account_id: str = "") -> Result:
    if action.kind == "create":
        assert action.desired is not None
        try:
            client.create_source(action.desired)
        except ApiError as exc:
            if exc.status_code != 409:
                raise
            # Someone created it after we listed (or a retried POST landed
            # but its response was lost). Converge instead of failing.
            return _converge(client, action, account_id)
        return Result(action.name, "created", _describe(action), client.last_status, account_id)
    if action.kind == "update":
        assert action.desired is not None and action.remote is not None
        client.update_source(action.remote.id, action.desired, keep_name=action.remote.name)
        return Result(action.name, "updated", _describe(action), client.last_status, account_id)
    assert action.remote is not None  # delete
    client.delete_source(action.remote.id)
    return Result(action.name, "deleted", "", client.last_status, account_id)


def _converge(client: PlatformClient, action: Action, account_id: str = "") -> Result:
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
        return Result(action.name, "unchanged", "already existed", None, account_id)
    client.update_source(existing.id, action.desired, keep_name=existing.name)
    return Result(
        action.name, "updated", "changed: " + ", ".join(changes), client.last_status, account_id
    )
