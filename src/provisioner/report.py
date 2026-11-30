"""Sync results and their presentation."""

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pandas as pd
from rich.console import Console
from rich.table import Table

Outcome = Literal["created", "updated", "unchanged", "deleted", "failed"]
OUTCOMES: tuple[Outcome, ...] = ("created", "updated", "unchanged", "deleted", "failed")
_STYLES = {
    "created": "green",
    "updated": "yellow",
    "unchanged": "dim",
    "deleted": "magenta",
    "failed": "bold red",
}


@dataclass(frozen=True)
class Result:
    name: str
    outcome: Outcome
    detail: str = ""
    status: int | None = None  # HTTP status of the last response; None if nothing was sent
    account_id: str = ""  # empty for a hand-written source


@dataclass
class Report:
    # In a dry run the outcomes describe what *would* happen; nothing was sent.
    dry_run: bool = False
    results: list[Result] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {o: sum(r.outcome == o for r in self.results) for o in OUTCOMES}

    @property
    def ok(self) -> bool:
        return not any(r.outcome == "failed" for r in self.results)

    def to_dataframe(self) -> pd.DataFrame:
        return pd.DataFrame(
            [(r.name, r.outcome, r.detail) for r in self.results],
            columns=["name", "outcome", "detail"],
        )

    def failed(self) -> list[Result]:
        return [r for r in self.results if r.outcome == "failed"]

    def to_csv(self, path: str | Path) -> Path:
        """One row per source: name, account id, outcome, HTTP status and the API's message."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["source_name", "account_id", "outcome", "http_status", "message"])
            for r in self.results:
                writer.writerow(
                    [
                        r.name,
                        r.account_id,
                        r.outcome,
                        "" if r.status is None else r.status,
                        r.detail,
                    ]
                )
        return path

    def render(self, console: Console | None = None) -> None:
        console = console or Console()
        title = "Sync plan (dry run, nothing applied)" if self.dry_run else "Sync report"
        table = Table(title=title)
        for col in ("name", "outcome", "http", "detail"):
            table.add_column(col)
        for r in self.results:
            table.add_row(
                r.name,
                f"[{_STYLES[r.outcome]}]{r.outcome}[/]",
                "" if r.status is None else str(r.status),
                r.detail,
            )
        console.print(table)
        console.print("  ".join(f"{k}={v}" for k, v in self.counts().items()))
