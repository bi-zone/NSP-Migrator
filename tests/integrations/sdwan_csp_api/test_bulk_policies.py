import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.infrastructure.http_requester.requester import HttpxRequester
from app.integrations.sdwan_csp_api.client import SDWANCspHttpClient
from app.integrations.sdwan_csp_api.exceptions import (
    SDWANCspBulkUnconfirmedError,
    SDWANCspHttpError,
    SDWANCspHttpResponseError,
)
from app.modules.settings.csp_profiles.domain.enums import CSPApiVersion


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["fw", "nat"])
@pytest.mark.parametrize("size", [1, 2])
async def test_bulk_sends_one_ordered_array(kind, size):
    requests = []
    ids = [801, 605][:size]
    payloads = [{"kind": kind, "name": name} for name in ("first", "second")][:size]

    def respond(request):
        requests.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(201, json=ids)

    async with _client(CSPApiVersion.V26_2_0, respond) as client:
        created = await client.create_policies_bulk(kind, payloads)

    assert created.ids == ids
    assert requests == [("POST", f"/so/v2/policies/{kind}", payloads)]


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["{}", "[]", "[1]", "[1, 1]", "[1, true]", "invalid"])
async def test_bad_bulk_response_cannot_confirm_any_policy(body):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(201, text=body)

    async with _client(CSPApiVersion.V26_2_0, respond) as client:
        with pytest.raises(SDWANCspHttpResponseError, match="not confirmed"):
            await client.create_policies_bulk("nat", [{"name": "a"}, {"name": "b"}])
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_legacy_controller_never_receives_bulk_or_nat_requests():
    def respond(_request):
        pytest.fail("CSP 1.7.6 must not receive a NAT or bulk request")

    async with _client(CSPApiVersion.V1_7_6, respond) as client:
        with pytest.raises(SDWANCspHttpResponseError, match="26.2.0"):
            await client.create_policies_bulk("fw", [{"name": "one"}])
        with pytest.raises(SDWANCspHttpResponseError, match="26.2.0"):
            await client.get_nat_policies("device")


@asynccontextmanager
async def _client(version, respond):
    requester = HttpxRequester()
    await requester.aclose()
    requester._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    client = SDWANCspHttpClient(
        base_url="https://csp.test",
        username="user",
        password="test",
        vpc_id="test-vpc",
        requester=requester,
        api_version=version,
    )
    client._get_auth_headers = AsyncMock(return_value={"Authorization": "test"})
    try:
        yield client
    finally:
        await client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 422, 500])
async def test_failed_bulk_is_not_resent(status):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, json={"error": "rejected"})

    async with _client(CSPApiVersion.V26_2_0, respond) as client:
        with pytest.raises(SDWANCspHttpError, match=f"HTTP {status}"):
            await client.create_policies_bulk("fw", [{"name": "a"}])
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_bulk_timeout_reports_an_unconfirmed_post():
    calls = []

    def respond(request):
        calls.append(request)
        raise httpx.ReadTimeout("response lost", request=request)

    async with _client(CSPApiVersion.V26_2_0, respond) as client:
        with pytest.raises(SDWANCspBulkUnconfirmedError, match="Review changes in CSP"):
            await client.create_policies_bulk("nat", [{"name": "a"}])
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("version", "expected_path"),
    [
        (CSPApiVersion.V1_7_6, "/so/v2/policies"),
        (CSPApiVersion.V26_2_0, "/so/v2/policies/fw"),
    ],
)
async def test_fw_reads_use_profile_endpoint_for_prepare_and_lookup_by_ids(
    version, expected_path
):
    requests = []

    def respond(request):
        requests.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path != expected_path:
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "data": [],
                "meta": {"total": 0, "prev_page": None, "next_page": None},
            },
        )

    async with _client(version, respond) as client:
        client.get_device_objects = AsyncMock(
            return_value=[SimpleNamespace(parent_dev_obj_ids=["global"])]
        )
        assert await client.get_policies(dev_obj_id="device") == []
        assert await client.get_policies_by_ids([71]) == []

    assert [(method, path) for method, path, _ in requests] == [
        ("GET", expected_path),
        ("GET", expected_path),
    ]
    assert requests[0][2]["parents"] == "global, device"
    assert requests[1][2]["query"] == "policy_id = (71)"


_FW_26_ROW = {
    "policy_id": 89,
    "kind": "fw",
    "parents": ["device"],
    "order": "6/1",
    "priority": "post",
    "name": "New rule test",
    "description": "",
    "tags": [],
    "activated": True,
    "action": "ACCEPT",
    "log": False,
    "l4_inspection": False,
    "ambiguous": False,
    "ambiguous_reason": None,
    "created_at": "2026-12-13T18:17:00.875704Z",
    "updated_at": "2026-12-13T18:17:00.875704Z",
    "src_zone": {"kind": "custom", "zones": [9]},
    "dst_zone": {"kind": "custom", "zones": [10, 11]},
    "src_interface": None,
    "dst_interface": None,
    "src_address": [{"type": "addr_group", "id": 6}],
    "dst_address": [{"type": "addr_group", "id": 6}],
    "service": [33, 108],
    "src_idents": [],
    "dst_idents": [],
}


@pytest.mark.asyncio
@pytest.mark.parametrize("by_ids", [False, True])
async def test_fw_26_decodes_zone_policies_and_counts_null_rows_across_pages(by_ids):
    def respond(request):
        assert request.url.path == "/so/v2/policies/fw"
        if "cursor" in request.url.params:
            data = [_FW_26_ROW]
            next_page = None
        else:
            data = [{"kind": "null_policy", "parents": ["device"], "priority": "pre"}]
            next_page = "fw-page-2"
        return httpx.Response(
            200,
            json={
                "data": data,
                "meta": {"total": 2, "prev_page": None, "next_page": next_page},
            },
        )

    async with _client(CSPApiVersion.V26_2_0, respond) as client:
        if by_ids:
            [policy] = await client.get_policies_by_ids([89])
        else:
            [policy] = await client.get_policies()

    assert policy.policy_id == 89
    assert policy.ingress_zone == [9]
    assert policy.egress_zone == [10, 11]
    assert policy.snat is None and policy.dnat is None
    assert policy.type == "policy"
    assert policy.service == [33, 108]
    assert [(address.type, address.id) for address in policy.dst_address] == [
        ("addr_group", 6)
    ]


@pytest.mark.asyncio
async def test_fw_26_rejects_incomplete_pages_even_with_null_placeholders():
    async with _client(
        CSPApiVersion.V26_2_0,
        lambda _: httpx.Response(
            200,
            json={
                "data": [{"kind": "null_policy"}, _FW_26_ROW],
                "meta": {"total": 3, "prev_page": None, "next_page": None},
            },
        ),
    ) as client:
        with pytest.raises(SDWANCspHttpResponseError, match="expected 3, got 2"):
            await client.get_policies()
