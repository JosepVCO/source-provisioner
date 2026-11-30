"""Pydantic models for the desired-state YAML file and for API responses.

The client deliberately defines its own models instead of importing the API's:
the two sides only share the HTTP contract, as they would with a real platform.
"""

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from .errors import ProvisioningError
from .naming import DEFAULT_PATTERN
from .stagger import DEFAULT_INTERVAL_MINUTES, DEFAULT_MAX_PER_WINDOW, parse_hhmm
from .template import check, check_all

NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,62}$"

# Label that identifies a generated source: "<connector>/<dataset>/<account id>".
# It is how a source is recognised even if someone renames it by hand.
KEY_LABEL = "managed-key"


class SourceType(StrEnum):
    postgres = "postgres"
    csv = "csv"
    http_api = "http_api"
    s3_like = "s3_like"


# An account id as written by hand in the YAML, and an authorization id (a reference only).
AccountId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")]
AuthorizationId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]

# Config keys a generated source must have, per connector and (optionally) per dataset.
# A dataset entry replaces the connector entry. Everything else in `config` stays free-form.
REQUIRED_CONFIG: dict[tuple[str, str | None], tuple[str, ...]] = {
    ("postgres", None): ("host", "database"),
    ("csv", None): ("path",),
    ("http_api", None): ("url",),
    ("http_api", "insights"): ("url", "authorization_id"),
    ("s3_like", None): ("bucket",),
}


def required_config(connector: str, dataset: str) -> tuple[str, ...]:
    return REQUIRED_CONFIG.get((connector, dataset)) or REQUIRED_CONFIG.get((connector, None), ())


class DesiredSource(BaseModel):
    """One data source as declared in the YAML file."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    type: SourceType
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)

    def payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class Discovery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_account: str = Field(min_length=1)


class Schedule(BaseModel):
    """Start times for one dataset's window (each dataset has its own)."""

    model_config = ConfigDict(extra="forbid")

    start: str  # local time, HH:MM
    timezone: str = "UTC"  # IANA name, e.g. Europe/Prague
    interval_minutes: int = Field(DEFAULT_INTERVAL_MINUTES, ge=1)
    max_per_window: int = Field(DEFAULT_MAX_PER_WINDOW, ge=1)

    @field_validator("start")
    @classmethod
    def _valid_start(cls, value: str) -> str:
        try:
            parse_hhmm(value)
        except ProvisioningError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                f"unknown time zone '{value}' (use an IANA name such as Europe/Prague)"
            ) from exc
        return value


class SchemaColumn(BaseModel):
    """One column of the customer's expected schema. Stored as written, never checked."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    type: str = Field(min_length=1)


class PayloadTemplate(BaseModel):
    """The shape of every generated source; strings may use {account_id} and friends."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)
    # Written as "schema" in the YAML. Copied into config["schema"] as is. It is not validated
    # against the API or against the requested fields (known limitation).
    table_schema: list[SchemaColumn] | None = Field(default=None, alias="schema")


class GenerateBlock(BaseModel):
    """One dataset: a source is generated for every discovered account."""

    model_config = ConfigDict(extra="forbid")

    connector: SourceType
    dataset: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,30}$")
    name_pattern: str = DEFAULT_PATTERN
    template: PayloadTemplate = Field(default_factory=PayloadTemplate)
    schedule: Schedule | None = None

    @model_validator(mode="after")
    def _check_templates(self) -> "GenerateBlock":
        try:
            check(self.name_pattern)
        except ProvisioningError as exc:
            raise ValueError(f"name_pattern: {exc}") from exc
        for part in ("config", "labels"):
            try:
                check_all(getattr(self.template, part))
            except ProvisioningError as exc:
                raise ValueError(f"template.{part}: {exc}") from exc
        if KEY_LABEL in self.template.labels:
            raise ValueError(f"template.labels: '{KEY_LABEL}' is reserved")
        if "schema" in self.template.config:
            raise ValueError("template.config: 'schema' is reserved, use template.schema")
        missing = [
            k
            for k in required_config(self.connector.value, self.dataset)
            if k not in self.template.config
        ]
        if missing:
            raise ValueError(
                "; ".join(
                    f"template.config.{k}: required for {self.connector.value}/{self.dataset}"
                    for k in missing
                )
            )
        return self

    @property
    def key_prefix(self) -> str:
        return f"{self.connector.value}/{self.dataset}"


class SourcesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    sources: list[DesiredSource] = Field(default_factory=list)
    # The customer the whole run acts for, and the authorization already granted to it.
    # Both are references: a token never belongs in this file (unknown keys are rejected).
    parent_account: str | None = Field(default=None, min_length=1)
    authorization_id: AuthorizationId | None = None
    # Which accounts to loop over: written by hand (main path) or discovered (alternative).
    accounts: list[AccountId] | None = Field(default=None, min_length=1)
    discovery: Discovery | None = None
    # Only used by a retry file: the full list the start times are computed over, so a
    # retried account keeps the slot it had in the first run.
    schedule_accounts: list[AccountId] | None = Field(default=None, min_length=1)
    generate: list[GenerateBlock] = Field(default_factory=list)

    @property
    def acting_parent(self) -> str | None:
        """The parent account to impersonate: the top-level one, else the discovery one."""
        return self.parent_account or (self.discovery.parent_account if self.discovery else None)

    @model_validator(mode="after")
    def _consistent(self) -> "SourcesFile":
        if self.accounts is not None and self.discovery is not None:
            raise ValueError("use either 'accounts' or 'discovery', not both")
        for field_name in ("accounts", "schedule_accounts"):
            ids = getattr(self, field_name)
            if ids is not None and len(set(ids)) != len(ids):
                raise ValueError(f"{field_name}: duplicate account id")
        if self.schedule_accounts is not None:
            if self.accounts is None:
                raise ValueError("'schedule_accounts' needs an 'accounts' list")
            extra = sorted(set(self.accounts) - set(self.schedule_accounts))
            if extra:
                raise ValueError(f"schedule_accounts is missing accounts: {', '.join(extra)}")
        if self.accounts is not None and not self.generate:
            raise ValueError("'accounts' needs a 'generate' block")
        seen: set[str] = set()
        for source in self.sources:
            if source.name in seen:
                raise ValueError(f"duplicate source name '{source.name}'")
            seen.add(source.name)
        if self.generate and self.discovery is None and self.accounts is None:
            raise ValueError(
                "'generate' needs a 'discovery' block with the parent account, "
                "or an 'accounts' list"
            )
        prefixes: set[str] = set()
        for block in self.generate:
            if block.key_prefix in prefixes:
                raise ValueError(f"duplicate generate block for {block.key_prefix}")
            prefixes.add(block.key_prefix)
        return self


class RemoteSource(BaseModel):
    """A source as returned by the API. Unknown fields are ignored."""

    model_config = ConfigDict(extra="ignore")

    id: int
    name: str
    type: SourceType
    enabled: bool
    config: dict[str, Any]
    labels: dict[str, str]
    version: int


class SourceAccount(BaseModel):
    """An account returned by discovery. Only the id of an authorization, never a secret."""

    model_config = ConfigDict(extra="ignore")

    account_id: str
    display_name: str
    authorization_id: str


class Impersonation(BaseModel):
    """The answer to the impersonation step. Only the id of an authorization, never a secret."""

    model_config = ConfigDict(extra="ignore")

    parent_account: str
    authorization_id: str


class ConfigError(Exception):
    """The YAML file is unreadable or does not match the schema."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("Invalid sources file:\n" + "\n".join(f"  - {p}" for p in problems))


def parse_sources(text: str) -> SourcesFile:
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError([f"YAML syntax error: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise ConfigError(["top level must be a mapping with 'version' and 'sources'"])
    try:
        return SourcesFile.model_validate(raw)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}"
            for err in exc.errors()
        ]
        raise ConfigError(problems) from exc


def load_sources(path: str | Path) -> SourcesFile:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError([f"cannot read {path}: {exc}"]) from exc
    return parse_sources(text)
