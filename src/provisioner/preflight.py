"""Pre-flight check: every body is validated against the API's own OpenAPI spec.

The create-source request schema is read from the spec FastAPI serves, so the check
cannot drift from what the API accepts. Nothing is sent to any /v1 endpoint here.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator

from .errors import ProvisioningError
from .schema import KEY_LABEL, DesiredSource

CREATE_PATH = "/v1/sources"


@dataclass(frozen=True)
class Problem:
    account_id: str  # empty for a hand-written source
    name: str
    path: str  # where in the body, e.g. "name" or "labels.team"
    message: str

    def __str__(self) -> str:
        who = self.account_id or self.name
        return f"{who}: {self.path or '<body>'}: {self.message}"


class PreflightError(ProvisioningError):
    """Some bodies do not match the API's schema. Nothing was sent."""

    def __init__(self, problems: Sequence[Problem]):
        self.problems = list(problems)
        super().__init__(
            "Pre-flight check failed, nothing was sent:\n" + "\n".join(f"  - {p}" for p in problems)
        )


def create_body_validator(spec: dict[str, Any]) -> Draft202012Validator:
    """A validator for the request body of POST /v1/sources, taken from the OpenAPI spec."""
    try:
        ref = spec["paths"][CREATE_PATH]["post"]["requestBody"]["content"]["application/json"][
            "schema"
        ]
    except KeyError as exc:
        raise ProvisioningError(
            f"the OpenAPI spec has no request body for POST {CREATE_PATH} ({exc})"
        ) from exc
    # The $ref points into "#/components/...", so the components travel with the schema.
    return Draft202012Validator({**ref, "components": spec.get("components", {})})


def check_bodies(spec: dict[str, Any], sources: Sequence[DesiredSource]) -> list[Problem]:
    validator = create_body_validator(spec)
    problems: list[Problem] = []
    for source in sources:
        key = source.labels.get(KEY_LABEL, "")
        account_id = key.rsplit("/", 1)[-1] if key else ""
        for error in validator.iter_errors(source.payload()):
            path = ".".join(str(p) for p in error.absolute_path)
            problems.append(Problem(account_id, source.name, path, error.message))
    return problems
