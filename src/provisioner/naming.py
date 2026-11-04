"""Automatic source names: <connector>-<dataset>-<account id> by default."""

import re

from .errors import ProvisioningError
from .template import render

DEFAULT_PATTERN = "{connector}-{dataset}-{account_id}"
VALID_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")  # the platform's naming rule
MAX_LENGTH = 63


class NamingError(ProvisioningError):
    pass


def normalize(text: str) -> str:
    """Lowercase, turn every run of invalid characters into one '-', trim the ends."""
    return re.sub(r"[^a-z0-9_-]+", "-", text.lower()).strip("-_")


def build_name(pattern: str, values: dict[str, str]) -> str:
    """Render and normalise a name. Never truncates: a name that is too long is an error."""
    name = normalize(render(pattern, values))
    if len(name) > MAX_LENGTH:
        raise NamingError(
            f"name '{name}' is {len(name)} characters, the limit is {MAX_LENGTH} "
            f"(pattern {pattern!r}); use a shorter pattern or dataset name"
        )
    if not VALID_NAME.match(name):
        raise NamingError(
            f"pattern {pattern!r} gives '{name}', which is not a valid name (2 to 63 characters: "
            "lowercase letters, digits, '-' and '_', starting with a letter or digit)"
        )
    return name
