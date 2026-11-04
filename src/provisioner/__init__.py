"""Declarative, idempotent provisioning of data sources."""

from .client import ApiError, PlatformClient, RetryPolicy
from .diff import Action, plan
from .errors import ProvisioningError
from .extend import Discoverer, Transform, resolve
from .generate import build_pipeline, discover_accounts
from .logs import configure_logging
from .report import Report
from .schema import ConfigError, DesiredSource, SourcesFile, load_sources, parse_sources
from .sync import sync

__all__ = [
    "Action",
    "ApiError",
    "ConfigError",
    "DesiredSource",
    "Discoverer",
    "PlatformClient",
    "ProvisioningError",
    "Report",
    "RetryPolicy",
    "SourcesFile",
    "Transform",
    "build_pipeline",
    "configure_logging",
    "discover_accounts",
    "load_sources",
    "parse_sources",
    "plan",
    "resolve",
    "sync",
]
