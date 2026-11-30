"""HTTP client for the platform API, with retries and exponential backoff."""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from .logs import get_logger
from .schema import KEY_LABEL, DesiredSource, Impersonation, RemoteSource, SourceAccount

log = get_logger()

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class ApiError(Exception):
    """The API answered with a non-retryable error, or retries were exhausted."""

    def __init__(self, status_code: int | None, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"{status_code or 'network'}: {detail}")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 30.0

    def backoff(self, attempt: int, rand: float) -> float:
        """Exponential backoff with 'equal jitter': half fixed, half random."""
        ceiling = min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
        return ceiling / 2 + rand * ceiling / 2


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:  # HTTP-date form is not supported by the mock platform
        return None


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", response.text))
    except ValueError:
        return response.text


class PlatformClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        http: httpx.Client | None = None,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
        timeout: float = 10.0,
    ):
        self._base_url = base_url.rstrip("/")
        self._http = http or httpx.Client(timeout=timeout)
        self._headers = {"Authorization": f"Bearer {token}"}
        self._retry = retry or RetryPolicy()
        self._sleep = sleep
        self._rand = rand
        self.acting_as: str | None = None  # set by impersonate(); sent on every later call
        self.last_status: int | None = None  # status of the last successful response

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = f"{self._base_url}{path}"
        acting = {"X-Acting-As": self.acting_as} if self.acting_as else {}
        headers = {**self._headers, **acting, **(kwargs.pop("headers", None) or {})}
        for attempt in range(1, self._retry.max_attempts + 1):
            last = attempt == self._retry.max_attempts
            try:
                response = self._http.request(method, url, headers=headers, **kwargs)
            except httpx.TransportError as exc:  # includes timeouts and connection errors
                if last:
                    raise ApiError(None, f"{type(exc).__name__}: {exc}") from exc
                delay = self._retry.backoff(attempt, self._rand())
                reason = type(exc).__name__
            else:
                if response.status_code not in RETRYABLE_STATUS:
                    if response.is_error:
                        raise ApiError(response.status_code, _detail(response))
                    self.last_status = response.status_code
                    return response
                if last:
                    raise ApiError(response.status_code, _detail(response))
                hinted = _retry_after(response)
                delay = (
                    min(hinted, self._retry.max_delay)
                    if hinted is not None
                    else self._retry.backoff(attempt, self._rand())
                )
                reason = f"http_{response.status_code}"
            log.warning(
                "retrying",
                method=method,
                path=path,
                attempt=attempt,
                delay=round(delay, 2),
                reason=reason,
            )
            self._sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    def impersonate(self, parent_account: str) -> Impersonation:
        """Act as the customer (a simplified mock of a step in the original tool).

        Returns the authorization id. Every later call is made on the customer's behalf.
        """
        response = self._request(
            "POST", "/v1/impersonation", json={"parent_account": parent_account}
        )
        result = Impersonation.model_validate(response.json())
        self.acting_as = result.parent_account
        return result

    def get_openapi(self) -> dict[str, Any]:
        """The API's own OpenAPI document (FastAPI serves it)."""
        return self._request("GET", "/openapi.json").json()

    def list_sources(self) -> list[RemoteSource]:
        items: list[RemoteSource] = []
        offset = 0
        while True:
            page = self._request(
                "GET", "/v1/sources", params={"limit": 200, "offset": offset}
            ).json()
            items.extend(RemoteSource.model_validate(i) for i in page["items"])
            offset += len(page["items"])
            if not page["items"] or offset >= page["total"]:
                return items

    def list_source_accounts(self, parent_account: str) -> list[SourceAccount]:
        """Every source account reachable under a parent account (all pages)."""
        items: list[SourceAccount] = []
        offset = 0
        while True:
            page = self._request(
                "GET",
                "/v1/source-accounts",
                params={"limit": 200, "offset": offset},
                headers={"X-Parent-Account": parent_account},
            ).json()
            items.extend(SourceAccount.model_validate(i) for i in page["items"])
            offset += len(page["items"])
            if not page["items"] or offset >= page["total"]:
                return items

    def find_by_key(self, key: str) -> RemoteSource | None:
        """The source carrying this managed key, whatever its name is now."""
        matches = [s for s in self.list_sources() if s.labels.get(KEY_LABEL) == key]
        return min(matches, key=lambda s: s.id) if matches else None

    def find_by_name(self, name: str) -> RemoteSource | None:
        page = self._request("GET", "/v1/sources", params={"name": name}).json()
        return RemoteSource.model_validate(page["items"][0]) if page["items"] else None

    def create_source(self, desired: DesiredSource) -> RemoteSource:
        response = self._request("POST", "/v1/sources", json=desired.payload())
        return RemoteSource.model_validate(response.json())

    def update_source(
        self, source_id: int, desired: DesiredSource, *, keep_name: str | None = None
    ) -> RemoteSource:
        """Replace a source. `keep_name` sends the name it has now instead of the declared
        one, so a name changed by hand is not reverted."""
        payload = desired.payload()
        if keep_name is not None:
            payload["name"] = keep_name
        response = self._request("PUT", f"/v1/sources/{source_id}", json=payload)
        return RemoteSource.model_validate(response.json())

    def delete_source(self, source_id: int) -> None:
        """Delete a source. A 404 counts as success: the goal (it is gone) is met,
        and it is what a retried DELETE sees when the first response was lost."""
        try:
            self._request("DELETE", f"/v1/sources/{source_id}")
        except ApiError as exc:
            if exc.status_code != 404:
                raise
