"""Declarative, idempotent provisioning of data sources."""

from .client import ApiError, PlatformClient, RetryPolicy
from .diff import Action, plan
from .errors import ProvisioningError
from .extend import Discoverer, Transform, resolve
from .generate import accounts_from_list, build_pipeline, discover_accounts
from .logs import configure_logging
from .preflight import PreflightError, Problem, check_bodies
from .report import Report
from .retry import retry_document, write_retry_file
from .schema import ConfigError, DesiredSource, SourcesFile, load_sources, parse_sources
from .sync import CanaryFailed, sync

__all__ = [
    "Action",
    "ApiError",
    "CanaryFailed",
    "ConfigError",
    "DesiredSource",
    "Discoverer",
    "PlatformClient",
    "PreflightError",
    "Problem",
    "ProvisioningError",
    "Report",
    "RetryPolicy",
    "SourcesFile",
    "Transform",
    "accounts_from_list",
    "build_pipeline",
    "check_bodies",
    "configure_logging",
    "discover_accounts",
    "load_sources",
    "parse_sources",
    "plan",
    "resolve",
    "retry_document",
    "sync",
    "write_retry_file",
]
