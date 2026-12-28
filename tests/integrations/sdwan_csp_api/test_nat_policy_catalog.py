from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.integrations.sdwan_csp_api.client import SDWANCspHttpClient
from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpResponseError
from app.modules.settings.csp_profiles.domain.enums import CSPApiVersion


def client():
    instance = SDWANCspHttpClient(
        base_url="https://csp.test",
        username="user",
        password="test",
        requester=None,
        vpc_id="test-vpc",
        api_version=CSPApiVersion.V26_2_0,
    )
    instance.get_device_objects = AsyncMock(
        return_value=[SimpleNamespace(parent_dev_obj_ids=["global"])]
    )
    return instance


def page(total, cursor, *rows):
    return {
        "data": list(rows),
        "meta": {"total": total, "prev_page": None, "next_page": cursor},
    }


@pytest.mark.asyncio
async def test_nat_policies_count_placeholders_and_follow_returned_cursor():
    instance = client()
    instance.authorized_request = AsyncMock(
        side_effect=[
            page(
                2,
                "next",
                {"kind": "null_policy", "parents": ["global"], "priority": "pre"},
            ),
            page(
                2,
                None,
                {
                    "policy_id": 20,
                    "kind": "nat",
                    "parents": ["global"],
                    "order": "1/1",
                    "priority": "post",
                    "name": "Default LAN to WAN",
                    "activated": True,
                    "ambiguous": False,
                    "nat_type": "snat",
                    "snat": {"mode": "out_iface", "translated_port": None},
                    "src_zone": {"kind": "custom", "zones": [9]},
                    "dst_zone": {"kind": "custom", "zones": [10]},
                    "src_address": [{"type": "addr_group", "id": 6}],
                    "dst_address": [{"type": "addr_group", "id": 6}],
                    "service": [33],
                },
            ),
        ]
    )
    parents, rows = await instance.get_nat_policies("device")
    assert parents == ["global", "device"]
    assert [row.policy_id for row in rows] == [20]
    calls = instance.authorized_request.await_args_list
    assert [call.kwargs["path"] for call in calls] == ["/so/v2/policies/nat"] * 2
    assert calls[0].kwargs["params"] == {"limit": 30, "parents": "global, device"}
    assert calls[1].kwargs["params"]["cursor"] == "next"


@pytest.mark.asyncio
async def test_nat_policies_reject_incomplete_list():
    instance = client()
    instance.authorized_request = AsyncMock(
        return_value=page(2, None, {"kind": "null_policy"})
    )
    with pytest.raises(SDWANCspHttpResponseError, match="Incomplete"):
        await instance.get_nat_policies("device")
