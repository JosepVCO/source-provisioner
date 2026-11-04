"""Steps 1 to 4 of the approach, plugged into ``resolve()``.

1. discover   -> ``discover_accounts`` (calls the API; this is the discoverer)
2. template   -> ``generate_sources`` fills the payload template once per account
3. name       -> ``generate_sources`` builds the name from a pattern
4. stagger    -> ``stagger_sources`` (a transform) assigns start times per dataset window

``build_pipeline`` wires them for ``sync(..., discoverers=..., transforms=...)``.
Everything except step 1 is pure and deterministic.
"""

from collections.abc import Sequence

from .client import PlatformClient
from .errors import ProvisioningError
from .extend import Discoverer, Transform
from .naming import build_name
from .schema import KEY_LABEL, DesiredSource, GenerateBlock, SourceAccount, SourcesFile
from .stagger import compute_slots
from .template import render_all


def discover_accounts(client: PlatformClient, parent_account: str) -> list[SourceAccount]:
    return client.list_source_accounts(parent_account)


def source_key(block: GenerateBlock, account_id: str) -> str:
    return f"{block.key_prefix}/{account_id}"


def generate_sources(
    blocks: Sequence[GenerateBlock], accounts: Sequence[SourceAccount]
) -> list[DesiredSource]:
    """One source per (block, account): template filled in, named, tagged with its key."""
    sources: list[DesiredSource] = []
    for block in blocks:
        for account in accounts:
            values = {
                "account_id": account.account_id,
                "account_name": account.display_name,
                "authorization_id": account.authorization_id,
                "connector": block.connector.value,
                "dataset": block.dataset,
            }
            labels = render_all(block.template.labels, values)
            labels[KEY_LABEL] = source_key(block, account.account_id)
            sources.append(
                DesiredSource(
                    name=build_name(block.name_pattern, values),
                    type=block.connector,
                    enabled=block.template.enabled,
                    config=render_all(block.template.config, values),
                    labels=labels,
                )
            )
    return sources


def stagger_sources(blocks: Sequence[GenerateBlock]) -> Transform:
    """A transform that gives each dataset's sources start times in their own window.

    Only generated sources (those with a key under a block that has a schedule) are
    touched; hand-written ones pass through unchanged.
    """

    def transform(sources: list[DesiredSource]) -> list[DesiredSource]:
        times: dict[str, tuple[str, str]] = {}  # key -> (start_time, timezone)
        for block in blocks:
            if block.schedule is None:
                continue
            prefix = block.key_prefix + "/"
            keys = [
                s.labels[KEY_LABEL]
                for s in sources
                if s.labels.get(KEY_LABEL, "").startswith(prefix)
            ]
            slots = compute_slots(
                [k.removeprefix(prefix) for k in keys],
                block.schedule.start,
                block.schedule.interval_minutes,
                block.schedule.max_per_window,
                window=f"dataset '{block.dataset}' ({block.connector.value})",
            )
            for account_id, start_time in slots.items():
                times[prefix + account_id] = (start_time, block.schedule.timezone)
        out = []
        for source in sources:
            slot = times.get(source.labels.get(KEY_LABEL, ""))
            if slot is None:
                out.append(source)
                continue
            schedule = {"start_time": slot[0], "timezone": slot[1]}
            out.append(
                source.model_copy(update={"config": {**source.config, "schedule": schedule}})
            )
        return out

    return transform


def build_pipeline(
    client: PlatformClient, desired: SourcesFile
) -> tuple[list[Discoverer], list[Transform]]:
    """Discoverers and transforms for a file; both lists are empty if it has no `generate`."""
    if not desired.generate or desired.discovery is None:
        return [], []
    parent = desired.discovery.parent_account
    blocks = list(desired.generate)

    def discover() -> list[DesiredSource]:
        return generate_sources(blocks, discover_accounts(client, parent))

    return [discover], [stagger_sources(blocks)]


__all__ = [
    "ProvisioningError",
    "build_pipeline",
    "discover_accounts",
    "generate_sources",
    "source_key",
    "stagger_sources",
]
