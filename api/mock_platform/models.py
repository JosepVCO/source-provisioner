"""Database table and request/response schemas for data sources."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column
from sqlmodel import Field as SQLField
from sqlmodel import SQLModel

NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,62}$"


class SourceType(StrEnum):
    postgres = "postgres"
    csv = "csv"
    http_api = "http_api"
    s3_like = "s3_like"


def _now() -> datetime:
    return datetime.now(UTC)


class Source(SQLModel, table=True):
    """A data source registered in the mock platform."""

    __tablename__ = "sources"

    id: int | None = SQLField(default=None, primary_key=True)
    name: str = SQLField(index=True, unique=True)
    type: SourceType
    enabled: bool = True
    config: dict[str, Any] = SQLField(default_factory=dict, sa_column=Column(JSON))
    labels: dict[str, str] = SQLField(default_factory=dict, sa_column=Column(JSON))
    version: int = 1
    created_at: datetime = SQLField(default_factory=_now)
    updated_at: datetime = SQLField(default_factory=_now)


class SourceIn(BaseModel):
    """Payload for create (POST) and full replace (PUT)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    type: SourceType
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    type: SourceType
    enabled: bool
    config: dict[str, Any]
    labels: dict[str, str]
    version: int
    created_at: datetime
    updated_at: datetime


class SourceList(BaseModel):
    items: list[SourceOut]
    total: int
    limit: int
    offset: int


class SourceAccountOut(BaseModel):
    """An account a data source can be created for, under a parent account."""

    account_id: str
    display_name: str
    authorization_id: str  # id of an authorization already granted; never a secret


class SourceAccountList(BaseModel):
    items: list[SourceAccountOut]
    total: int
    limit: int
    offset: int


class ImpersonationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_account: str = Field(min_length=1)


class ImpersonationOut(BaseModel):
    """Result of acting as a customer. The id of an authorization, never a secret."""

    parent_account: str
    authorization_id: str
