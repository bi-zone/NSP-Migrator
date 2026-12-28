import json
from dataclasses import dataclass, field
from uuid import uuid4

import httpx
import pytest

from app.infrastructure.http_requester.requester import HttpxRequester
from app.integrations.sdwan_csp_api.client import SDWANCspHttpClient
from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanAddrObjectType,
    SdwanDeviceObjectType,
    SdwanRulePriority,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanAddrObject,
    SdwanDeviceObject,
    SdwanFullCatalog,
)
from app.integrations.sdwan_csp_api.schemas import CreatePolicyRequest, RuleAction
from app.modules.execute.adapters.sdwan_gateway import ExecuteSDWANGateway
from app.modules.execute.domain.entities import ExecutePlan, ExecutePlanRule
from app.modules.execute.domain.enums import RuleMatchStatus, SdwanRuleAction
from app.modules.execute.domain.exceptions import ExecuteModuleNotFoundError
from app.modules.execute.domain.value_objects import PlannedRuleDraft
from app.modules.settings.csp_profiles.domain.enums import CSPApiVersion


@dataclass(slots=True)
class _HttpClientStub:
    api_version = CSPApiVersion.V1_7_6
    created_policies: list[CreatePolicyRequest] = field(default_factory=list)

    async def create_policy(self, payload: CreatePolicyRequest) -> int:
        self.created_policies.append(payload)
        return len(self.created_policies)


@dataclass(slots=True)
class _PartiallyFailingHttpClientStub:
    api_version = CSPApiVersion.V1_7_6
    failed_policy_name: str
    attempted_policy_names: list[str] = field(default_factory=list)
    created_policies: list[CreatePolicyRequest] = field(default_factory=list)

    async def create_policy(self, payload: CreatePolicyRequest) -> int:
        self.attempted_policy_names.append(payload.name)
        if payload.name == self.failed_policy_name:
            raise RuntimeError("SD-WAN rejected policy")

        self.created_policies.append(payload)
        return len(self.created_policies)


@dataclass(slots=True)
class _CatalogGatewayStub:
    target: SdwanDeviceObject | None

    async def get_sdwan_device_object(
        self, dev_obj_id: str
    ) -> SdwanDeviceObject | None:
        if self.target is not None:
            assert dev_obj_id == self.target.dev_obj_id
        return self.target


def _plan_rule(plan: ExecutePlan, *, name: str) -> ExecutePlanRule:
    return ExecutePlanRule.create(
        execute_plan_id=plan.id,
        mapping_scope_rule_id=uuid4(),
        priority=0,
        draft=PlannedRuleDraft(
            name=name,
            action=SdwanRuleAction.ACCEPT,
            src_zones=[1],
            dst_zones=[2],
            src_addr_objects=[10],
            dst_addr_objects=[20],
            services=[100],
        ),
        matched_sdwan_rule_id=None,
        match_status=RuleMatchStatus.NEW,
        match_info="Clearly new rule for migration",
    )


@pytest.mark.asyncio
async def test_push_rules_uses_name_from_execute_plan_draft() -> None:
    target = SdwanDeviceObject(
        dev_obj_id="target-1",
        name="Target",
        type=SdwanDeviceObjectType.DEVICE,
        cpe_id="cpe-1",
    )
    http_client = _HttpClientStub()
    gateway = ExecuteSDWANGateway(
        sdwan_http_client=http_client,  # type: ignore[arg-type]
        catalog_gateway=_CatalogGatewayStub(target),  # type: ignore[arg-type]
    )
    plan = ExecutePlan.create(
        mapping_scope_id=uuid4(),
        catalog_fingerprint="catalog-fingerprint",
    )

    push_results = await gateway.push_rules(
        sdwan_target_id=target.dev_obj_id,
        plan_rules=[_plan_rule(plan, name="ACL_IN:42")],
        priority=SdwanRulePriority.LOCAL,
        catalog=SdwanFullCatalog([], [], [], []),
    )

    assert [result.rule_name for result in push_results] == ["ACL_IN:42"]
    assert [result.sdwan_rule_id for result in push_results] == [1]
    assert [result.error for result in push_results] == [None]
    assert [request.name for request in http_client.created_policies] == ["ACL_IN:42"]
    request = http_client.created_policies[0]
    assert request.parent == "target-1"
    assert request.parent_type == "device"
    assert request.priority == "local"
    assert request.action == RuleAction.ACCEPT
    assert request.ingress_zone == [1]
    assert request.egress_zone == [2]
    assert request.src_address == [10]
    assert request.dst_address == [20]
    assert request.service == [100]


@pytest.mark.asyncio
async def test_push_rules_fails_before_creating_policy_when_target_is_missing() -> None:
    http_client = _HttpClientStub()
    gateway = ExecuteSDWANGateway(
        sdwan_http_client=http_client,  # type: ignore[arg-type]
        catalog_gateway=_CatalogGatewayStub(None),  # type: ignore[arg-type]
    )
    plan = ExecutePlan.create(
        mapping_scope_id=uuid4(),
        catalog_fingerprint="catalog-fingerprint",
    )

    with pytest.raises(ExecuteModuleNotFoundError, match="target-1"):
        await gateway.push_rules(
            sdwan_target_id="target-1",
            plan_rules=[_plan_rule(plan, name="ACL_IN:42")],
            priority=SdwanRulePriority.LOCAL,
            catalog=SdwanFullCatalog([], [], [], []),
        )

    assert http_client.created_policies == []


@pytest.mark.asyncio
async def test_push_rules_continues_after_one_policy_creation_error() -> None:
    target = SdwanDeviceObject(
        dev_obj_id="target-1",
        name="Target",
        type=SdwanDeviceObjectType.DEVICE,
        cpe_id="cpe-1",
    )
    http_client = _PartiallyFailingHttpClientStub(failed_policy_name="ACL_IN:2")
    gateway = ExecuteSDWANGateway(
        sdwan_http_client=http_client,  # type: ignore[arg-type]
        catalog_gateway=_CatalogGatewayStub(target),  # type: ignore[arg-type]
    )
    plan = ExecutePlan.create(
        mapping_scope_id=uuid4(),
        catalog_fingerprint="catalog-fingerprint",
    )
    plan_rules = [
        _plan_rule(plan, name="ACL_IN:1"),
        _plan_rule(plan, name="ACL_IN:2"),
        _plan_rule(plan, name="ACL_IN:3"),
    ]

    push_results = await gateway.push_rules(
        sdwan_target_id=target.dev_obj_id,
        plan_rules=plan_rules,
        priority=SdwanRulePriority.LOCAL,
        catalog=SdwanFullCatalog([], [], [], []),
    )

    assert http_client.attempted_policy_names == ["ACL_IN:1", "ACL_IN:2", "ACL_IN:3"]
    assert [request.name for request in http_client.created_policies] == [
        "ACL_IN:1",
        "ACL_IN:3",
    ]
    assert [
        (
            result.execute_plan_rule_id,
            result.rule_name,
            result.sdwan_rule_id,
            result.error,
        )
        for result in push_results
    ] == [
        (plan_rules[0].id, "ACL_IN:1", 1, None),
        (plan_rules[1].id, "ACL_IN:2", None, "SD-WAN rejected policy"),
        (plan_rules[2].id, "ACL_IN:3", 2, None),
    ]


@pytest.mark.asyncio
async def test_262_fw_bulk_serializes_zone_endpoints_and_typed_addresses():
    target = SdwanDeviceObject(
        "device-flow", "Group", SdwanDeviceObjectType.GROUP, None
    )
    plan = ExecutePlan.create(mapping_scope_id=uuid4(), catalog_fingerprint="catalog")
    rule = ExecutePlanRule.create(
        execute_plan_id=plan.id,
        mapping_scope_rule_id=uuid4(),
        priority=0,
        draft=PlannedRuleDraft(
            name="New rule test",
            action=SdwanRuleAction.ACCEPT,
            src_zones=[9],
            dst_zones=[10, 11],
            src_addr_objects=[6],
            dst_addr_objects=[6],
            services=[33, 108],
        ),
        match_status=RuleMatchStatus.NEW,
        match_info="",
        matched_sdwan_rule_id=None,
    )
    requests = []

    def respond(request):
        requests.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(201, json=[71])

    requester = HttpxRequester()
    await requester.aclose()
    requester._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    client = SDWANCspHttpClient(
        base_url="https://csp.test",
        username="test",
        password="test",
        vpc_id="test-vpc",
        requester=requester,
        api_version=CSPApiVersion.V26_2_0,
    )
    client._token = "test-token"
    catalog = SdwanFullCatalog(
        [],
        [],
        [SdwanAddrObject(6, (), "Group", SdwanAddrObjectType.ADDR_GROUP, addr_group=6)],
        [],
    )
    try:
        results = await ExecuteSDWANGateway(
            client,
            _CatalogGatewayStub(target),  # type: ignore[arg-type]
        ).push_rules(target.dev_obj_id, [rule], SdwanRulePriority.POST, catalog=catalog)
    finally:
        await client.aclose()

    assert [result.sdwan_rule_id for result in results] == [71]
    assert requests == [
        (
            "POST",
            "/so/v2/policies/fw",
            [
                {
                    "name": "New rule test",
                    "description": "",
                    "tags": [],
                    "activated": True,
                    "action": "ACCEPT",
                    "log": False,
                    "l4_inspection": False,
                    "endpoint": {
                        "endpoint_type": "zone",
                        "src_zone": {"kind": "custom", "zones": [9]},
                        "dst_zone": {"kind": "custom", "zones": [10, 11]},
                    },
                    "src_address": [{"id": 6, "type": "addr_group"}],
                    "dst_address": [{"id": 6, "type": "addr_group"}],
                    "service": [33, 108],
                    "src_idents": [],
                    "src_new_idents": [],
                    "parent": "device-flow",
                    "priority": "post",
                    "policy_position": {"position": "tail"},
                    "kind": "fw",
                }
            ],
        )
    ]
