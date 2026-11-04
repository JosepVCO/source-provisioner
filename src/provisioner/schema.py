"""Pydantic models for the desired-state YAML file and for API responses.

The client deliberately defines its own models instead of importing the API's:
the two sides only share the HTTP contract, as they would with a real platform.
"""

from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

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


class PayloadTemplate(BaseModel):
    """The shape of every generated source; strings may use {account_id} and friends."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)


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
        return self

    @property
    def key_prefix(self) -> str:
        return f"{self.connector.value}/{self.dataset}"


class SourcesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    sources: list[DesiredSource] = Field(default_factory=list)
    discovery: Discovery | None = None
    generate: list[GenerateBlock] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> "SourcesFile":
        seen: set[str] = set()
        for source in self.sources:
            if source.name in seen:
                raise ValueError(f"duplicate source name '{source.name}'")
            seen.add(source.name)
        if self.generate and self.discovery is None:
            raise ValueError("'generate' needs a 'discovery' block with the parent account")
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
