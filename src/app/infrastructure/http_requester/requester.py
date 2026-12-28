import ssl
from pathlib import Path
from typing import Any

import httpx

from app.infrastructure.interfaces.http_requester import (
    HttpMethod,
    HttpRequesterJsonValue,
    HttpRequestTimeoutError,
    HttpRequestTransportError,
    HttpResponseStatusError,
    IAsyncHttpRequester,
    RawHttpResponse,
)


class HttpxRequester(IAsyncHttpRequester):
    def __init__(
        self,
        *,
        verify_server_ssl: bool | ssl.SSLContext = True,
        cert_path: str | None = None,
        timeout: float = 20.0,
        owned_cert_path: str | None = None,
    ) -> None:
        self._owned_cert_path = Path(owned_cert_path) if owned_cert_path else None
        self._client = httpx.AsyncClient(
            verify=verify_server_ssl,
            cert=cert_path,
            timeout=httpx.Timeout(timeout),
        )

    async def request(
        self,
        method: HttpMethod,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json: HttpRequesterJsonValue | None = None,
    ) -> HttpRequesterJsonValue:
        response = await self._send(
            method, url, params=params, headers=headers, json=json
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            body: str | None
            try:
                body = exc.response.text
            except Exception:
                body = None

            raise HttpResponseStatusError(
                status_code=exc.response.status_code,
                message=f"HTTP request failed with status {exc.response.status_code}",
                response_body=body,
            ) from exc
        return response.json()

    async def request_raw(
        self,
        method: HttpMethod,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: HttpRequesterJsonValue | None = None,
    ) -> RawHttpResponse:
        response = await self._send(method, url, headers=headers, json=json)
        return RawHttpResponse(response.status_code, response.text)

    async def _send(
        self,
        method: HttpMethod,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json: HttpRequesterJsonValue | None = None,
    ) -> httpx.Response:
        try:
            return await self._client.request(
                method=method, url=url, params=params, headers=headers, json=json
            )
        except httpx.TimeoutException as exc:
            raise HttpRequestTimeoutError() from exc
        except httpx.RequestError as exc:
            raise HttpRequestTransportError() from exc

    async def aclose(self) -> None:
        try:
            await self._client.aclose()
        finally:
            if self._owned_cert_path is not None:
                self._owned_cert_path.unlink(missing_ok=True)
                self._owned_cert_path = None
