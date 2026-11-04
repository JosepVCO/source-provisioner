"""Extension points that run *before* the diff.

The sync pipeline is::

    YAML -> resolve(discoverers, transforms) -> plan() -> apply()

Everything that changes *what we want* belongs in ``resolve``; ``plan`` and
``apply`` never need to know about it. Planned uses:

* account discovery  -> a ``Discoverer`` that lists accounts on a remote system
  and returns one ``DesiredSource`` per account.
* payload templates  -> a ``Transform`` that renders a template (e.g. a shared
  ``config`` skeleton plus per-source variables) into each source's ``config``.
* schedule staggering -> a ``Transform`` that spreads start offsets over a
  window and writes them into ``config`` (e.g. ``config["schedule"]``).

Rule for implementers: discoverers and transforms must be **deterministic**
(derive offsets from a stable hash of the name, never from random numbers or
the clock). Otherwise every run looks like a change and idempotency is lost.
"""

from collections.abc import Callable, Sequence

from .schema import KEY_LABEL, DesiredSource

Discoverer = Callable[[], list[DesiredSource]]
Transform = Callable[[list[DesiredSource]], list[DesiredSource]]


def resolve(
    declared: Sequence[DesiredSource],
    *,
    discoverers: Sequence[Discoverer] = (),
    transforms: Sequence[Transform] = (),
) -> list[DesiredSource]:
    """Return the final desired state: declared + discovered, then transformed in order."""
    sources = list(declared)
    for discover in discoverers:
        sources.extend(discover())
    for transform in transforms:
        sources = transform(sources)
    names: set[str] = set()
    keys: set[str] = set()
    for source in sources:
        if source.name in names:
            raise ValueError(f"duplicate source name after resolve: '{source.name}'")
        names.add(source.name)
        key = source.labels.get(KEY_LABEL)
        if key is not None:
            if key in keys:
                raise ValueError(f"duplicate source key after resolve: '{key}'")
            keys.add(key)
    return sources
