from unittest.mock import AsyncMock

import pytest

from app.infrastructure.interfaces.http_requester import HttpResponseStatusError
from app.integrations.sdwan_csp_api.client import SDWANCspHttpClient
from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpError
from app.integrations.sdwan_csp_api.interfaces import SDWANHttpMethod
from app.modules.settings.csp_profiles.domain.enums import CSPApiVersion


@pytest.mark.asyncio
async def test_logs_404_with_method_route_and_version_without_request_details(caplog):
    client = SDWANCspHttpClient(
        base_url="https://test.invalid",
        username="operator",
        password="test-password",
        vpc_id="test-vpc",
        requester=AsyncMock(),
        api_version=CSPApiVersion.V26_2_0,
    )
    client._token = "test-token"
    client._requester.request.side_effect = HttpResponseStatusError(
        status_code=404, message="Not Found", response_body="private-response"
    )

    with pytest.raises(SDWANCspHttpError, match="404"):
        await client.authorized_request(
            method=SDWANHttpMethod.GET,
            path="/so/v2/policies?value=private-query",
            params={"other": "private-param"},
        )

    assert "[FW-PREPARE-DEBUG]" in caplog.text
    assert "api_version=26.2.0" in caplog.text
    assert "method=GET path=/so/v2/policies status=404" in caplog.text
    assert "private-" not in caplog.text
    assert "test-token" not in caplog.text
    assert "test-password" not in caplog.text
