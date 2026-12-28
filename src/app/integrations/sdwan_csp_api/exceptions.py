from app.infrastructure.interfaces.http_requester import RawHttpResponse


class SDWANCspHttpError(Exception):
    """Base exception for SD-WAN CSP API integration."""


class SDWANCspHttpAuthError(SDWANCspHttpError):
    """Authentication or authorization error."""


class SDWANCspHttpConnectionError(SDWANCspHttpError):
    """Network/connectivity/timeout error while calling SD-WAN CSP API."""


class SDWANCspHttpResponseError(SDWANCspHttpError):
    """Unexpected or invalid response received from SD-WAN CSP API."""


class SDWANCspBulkUnconfirmedError(SDWANCspHttpResponseError):
    """CSP may have applied changes without a usable bulk result."""

    def __init__(self, message: str, response: RawHttpResponse | None = None) -> None:
        super().__init__(message)
        self.response = response
