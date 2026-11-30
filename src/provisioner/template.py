"""Variable substitution for payload templates.

Only ``{name}`` placeholders are understood, and ``name`` must be one of a fixed set
of variables. Attribute access (``{a.b}``), indexing (``{a[0]}``), conversions and
format specs are rejected, and nothing is evaluated: this is plain text replacement,
not a template language. Write ``{{`` and ``}}`` for literal braces.
"""

from collections.abc import Iterator
from string import Formatter
from typing import Any

from .errors import ProvisioningError

VARIABLES = frozenset({"account_id", "account_name", "authorization_id", "connector", "dataset"})


class TemplateError(ProvisioningError):
    pass


def _fields(text: str) -> Iterator[tuple[str, str | None]]:
    """Yield (literal_text, variable_name_or_None) pieces, validating every placeholder."""
    try:
        parsed = list(Formatter().parse(text))
    except ValueError as exc:
        raise TemplateError(f"malformed template {text!r}: {exc}") from exc
    for literal, name, spec, conversion in parsed:
        if name is None:
            yield literal, None
            continue
        if spec or conversion:
            raise TemplateError(f"format specs and conversions are not allowed in {text!r}")
        if name not in VARIABLES:
            hint = (
                "attribute access and indexing are not allowed; " if set(".[") & set(name) else ""
            )
            allowed = ", ".join(sorted(VARIABLES))
            raise TemplateError(f"unknown variable '{name}' in {text!r} ({hint}allowed: {allowed})")
        yield literal, name


def check(text: str) -> None:
    """Raise TemplateError if the text uses anything but the allowed variables."""
    for _ in _fields(text):
        pass


def render(text: str, values: dict[str, str]) -> str:
    out = []
    for lit, name in _fields(text):
        if name and name not in values:
            raise TemplateError(
                f"no value for '{name}' in {text!r}: set 'authorization_id' at the top of the "
                "file, or run the impersonation step first"
            )
        out.append(lit + (values[name] if name else ""))
    return "".join(out)


def walk(value: Any, fn) -> Any:
    """Apply `fn` to every string inside nested dicts and lists; other values are untouched."""
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {k: walk(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [walk(v, fn) for v in value]
    return value


def check_all(value: Any) -> None:
    walk(value, lambda s: (check(s), s)[1])


def render_all(value: Any, values: dict[str, str]) -> Any:
    return walk(value, lambda s: render(s, values))
