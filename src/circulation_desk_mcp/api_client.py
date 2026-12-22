"""HTTP client for the Circulation Desk REST API."""

from typing import Any

import httpx


class ApiError(Exception):
    """An API call failed: error status, timeout or API not reachable.

    status is the HTTP status received, or None when no response arrived.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ApiClient:
    """Async client for the Circulation Desk REST API; raises ApiError on any failure."""

    def __init__(self, base_url: str, timeout: float = 5.0) -> None:
        self._base_url = base_url
        self._timeout = timeout
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout)

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        # Drop None values so optional filters are not sent as "?page=None".
        query = {key: value for key, value in (params or {}).items() if value is not None}
        return await self._request("GET", path, params=query)

    async def post(self, path: str, json: dict[str, Any] | None = None) -> Any:
        return await self._request("POST", path, json=json)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as e:
            raise ApiError(
                f"Circulation Desk API at {self._base_url} did not respond within {self._timeout} s"
            ) from e
        except httpx.TransportError as e:
            raise ApiError(f"Circulation Desk API is not reachable at {self._base_url}") from e
        except httpx.RequestError as e:
            raise ApiError(
                f"Request to the Circulation Desk API at {self._base_url} failed "
                f"({type(e).__name__})"
            ) from e

        if response.is_error:
            raise ApiError(_error_message(response), status=response.status_code)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as e:
            raise ApiError(
                f"Circulation Desk API at {self._base_url} returned a response that is not JSON",
                status=response.status_code,
            ) from e


def _error_message(response: httpx.Response) -> str:
    """Read the message from a NestJS error body, which may be a string or list."""
    fallback = f"API error {response.status_code}"
    try:
        body = response.json()
    except ValueError:
        return fallback
    message = body.get("message") if isinstance(body, dict) else None
    if isinstance(message, list):
        message = "; ".join(str(item) for item in message)
    return str(message) if message else fallback
