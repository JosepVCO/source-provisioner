"""A "retry" file: the same YAML, reduced to the accounts (and sources) that failed.

Rerunning it is safe because the sync is idempotent. Start times are kept: the file carries
the full account list as ``schedule_accounts``, so a retried account gets the slot it had.
"""

from pathlib import Path
from typing import Any

import yaml

from .errors import ProvisioningError
from .report import Report
from .schema import SourcesFile

HEADER = (
    "# Retry file: only the accounts and sources that failed in the last run.\n"
    "# Run it like any other file. Accounts already done are not in it.\n"
)


def retry_document(desired: SourcesFile, report: Report) -> dict[str, Any] | None:
    """The retry file as a dict, or None if nothing failed."""
    failed = report.failed()
    if not failed:
        return None
    failed_accounts = {r.account_id for r in failed if r.account_id}
    failed_names = {r.name for r in failed if not r.account_id}
    if failed_accounts and desired.accounts is None:
        raise ProvisioningError(
            "a retry file needs an 'accounts' list; this file uses 'discovery'. "
            "Run it again as it is: the sync only changes what is still missing."
        )
    doc = desired.model_dump(mode="json", by_alias=True, exclude_none=True)
    doc["sources"] = [s for s in doc.get("sources", []) if s["name"] in failed_names]
    if failed_accounts:
        doc["schedule_accounts"] = list(desired.schedule_accounts or desired.accounts or [])
        doc["accounts"] = [a for a in desired.accounts or [] if a in failed_accounts]
    else:
        for key in ("accounts", "schedule_accounts", "generate"):
            doc.pop(key, None)
    return doc


def write_retry_file(desired: SourcesFile, report: Report, path: str | Path) -> Path | None:
    doc = retry_document(desired, report)
    if doc is None:
        return None
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER + yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path
