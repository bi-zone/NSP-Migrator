from contextlib import asynccontextmanager
from dataclasses import replace
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.infrastructure.cache.ttl_store import InMemoryTTLStore
from app.infrastructure.interfaces.http_requester import RawHttpResponse
from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpResponseError
from app.integrations.sdwan_csp_api.interfaces import BulkPolicyCreateResponse
from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanAddrObjectType,
    SdwanDeviceObjectType,
    SdwanServiceL4Proto,
    SdwanZoneType,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanAddrObject,
    SdwanDeviceObject,
    SdwanFullCatalog,
    SdwanService,
    SdwanZone,
)
from app.modules.canonical.application.dto import CanonicalInterfaceSummaryDTO
from app.modules.canonical.application.mappers import (
    interface_summary_to_dto,
    object_summary_to_dto,
    object_to_dto,
)
from app.modules.canonical.domain.enums import ObjectKind
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.application.mappers import (
    operand_to_hydrated_dto,
    rule_to_dto,
    translation_to_hydrated_dto,
)
from app.modules.canonical.nat.application.targets import NatTargets
from app.modules.canonical.nat.application.use_cases.get_nat_mapping_selection import (
    NatMappingSelection,
)
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatAddressMode,
    NatAddressSource,
    NatEgressMode,
    NatMatchMode,
    NatNormalizationStatus,
    NatOperandOperator,
    NatOperandRole,
    NatPortMode,
    NatProxyArpMode,
    NatTranslationSide,
    NatTranslationTrigger,
)
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.execute.adapters.nat_reports_writer import ExecuteNatReportsWriter
from app.modules.execute.application.use_cases.push_nat_rules import PushNatRulesUseCase
from app.modules.execute.domain.exceptions import ExecuteModuleConflictError
from app.modules.imports.cisco_asa.adapters.normalizer import CiscoAsaNormalizerAdapter
from app.modules.imports.cisco_asa.adapters.parser import CiscoAsaParserAdapter
from app.modules.mapping.adapters.canonical_reader import CanonicalNatReader
from app.modules.mapping.adapters.runtime_cache.nat_scope_repository import (
    RuntimeCacheNatMappingScopeRepository,
)
from app.modules.mapping.adapters.runtime_cache.repositories import (
    RuntimeCacheMappingRepository,
)
from app.modules.mapping.application.auto_select_with_auto_create import (
    AutoSelectEntitiesWithCreateForScopeCommand,
    AutoSelectEntitiesWithCreateForScopeUseCase,
)
from app.modules.mapping.application.nat.address_ranges import (
    EnsureSingleHostRangeUseCase,
)
from app.modules.mapping.application.nat.edit_ports import (
    EditNatRuleMappingUseCase,
    SetNatRulePatPorts,
)
from app.modules.mapping.application.nat.projection import (
    GetNatMappingProjectionUseCase,
    build_nat_mapping_projection,
)
from app.modules.mapping.application.nat.scope import (
    CreateNatMappingScopeCommand,
    CreateNatMappingScopeUseCase,
    GetNatMappingScopeUseCase,
)
from app.modules.mapping.application.nat.zones import (
    AssignNatInterfaceZonesCommand,
    AssignNatInterfaceZonesUseCase,
    AssignNatRuleZonesCommand,
)
from app.modules.mapping.application.refresh_mapping_scope_catalog_fingerprint import (
    RefreshMappingScopeCatalogFingerprintUseCase,
)
from app.modules.mapping.application.select_entity_candidate import (
    SelectEntityCandidateCommand,
    SelectEntityCandidateUseCase,
)
from app.modules.mapping.application.select_entity_with_create_on_sdwan import (
    SelectEntityWithCreateOnSdwanUseCase,
)
from app.modules.mapping.application.select_sdwan_entity_directly import (
    SelectSdwanEntityDirectlyCommand,
    SelectSdwanEntityDirectlyUseCase,
)
from app.modules.mapping.domain.enums import (
    MappingScopeRulesPriority,
)
from app.modules.mapping.domain.exceptions import (
    MappingModuleDomainValidationError,
    MappingModuleNotFoundError,
)
from app.modules.mapping.domain.value_objects import CreateAddrObjectPayload
from app.modules.mapping.ports.canonical_reader.schemas import (
    CanonicalAddrObject,
    CanonicalAddrObjKind,
    CanonicalScopeEntities,
    CanonicalZone,
)
from app.modules.mapping.ports.nat_scope import CanonicalNatScopeSelection


@pytest.fixture
def scenario():
    first_rule, second_rule = uuid4(), uuid4()
    command = CreateNatMappingScopeCommand(
        mapping_scope_title=" NAT migration ",
        canonical_snapshot_id=uuid4(),
        canonical_nat_rule_ids=(second_rule, first_rule, second_rule),
        csp_profile_id=uuid4(),
        vpc_id="vpc",
        sdwan_target_id="target",
    )
    rules = tuple(
        CanonicalNatRuleDetailDTO(
            rule_to_dto(
                CanonicalNatRule(
                    id=rule_id,
                    canonical_snapshot_id=command.canonical_snapshot_id,
                    rule_set_id=uuid4(),
                    rule_key=str(rule_id),
                    position=position,
                    name=f"NAT {position}",
                    normalization_status=NatNormalizationStatus.RESOLVED,
                    match_mode=NatMatchMode.ALL,
                    action=NatAction.NO_TRANSLATION,
                    egress_mode=NatEgressMode.ROUTED,
                )
            ),
            [],
            [],
        )
        for position, rule_id in enumerate((first_rule, second_rule), 1)
    )
    reader = SimpleNamespace(
        execute=AsyncMock(
            return_value=CanonicalNatScopeSelection(
                rules, CanonicalScopeEntities([], [], []), {}, set()
            )
        )
    )
    get_target = AsyncMock(
        return_value=SdwanDeviceObject(
            "target", "Test device", SdwanDeviceObjectType.DEVICE, "test-cpe"
        )
    )

    catalog = SdwanFullCatalog([], [], [], [])
    gateway = SimpleNamespace(
        require_nat_support=Mock(),
        get_device_object=get_target,
        get_sdwan_full_catalog=AsyncMock(return_value=catalog),
        get_zones=AsyncMock(return_value=catalog.zones),
        get_addr_objects=AsyncMock(return_value=catalog.addr_objs),
        get_addr_object=AsyncMock(
            side_effect=lambda obj_id: next(
                (obj for obj in catalog.addr_objs if obj.id == obj_id), None
            )
        ),
        get_nat_policies=AsyncMock(return_value=(["target"], [])),
        commit_csp_state=AsyncMock(return_value=5),
        create_service=AsyncMock(),
        create_addr_object=AsyncMock(),
    )

    @asynccontextmanager
    async def acquire(profile_id, vpc_id, *, scope_created_at=None):
        assert (profile_id, vpc_id) == (command.csp_profile_id, command.vpc_id)
        yield gateway

    provider = SimpleNamespace(
        discover_vpcs=AsyncMock(return_value=[SimpleNamespace(vpc_id="vpc")]),
        acquire=acquire,
    )
    cache = InMemoryTTLStore(ttl_seconds=60, max_entries=10)
    repository = RuntimeCacheNatMappingScopeRepository(cache)
    use_case = CreateNatMappingScopeUseCase(reader, provider, repository)
    return SimpleNamespace(
        command=command,
        reader=reader,
        get_target=get_target,
        provider=provider,
        gateway=gateway,
        catalog=catalog,
        cache=cache,
        repository=repository,
        use_case=use_case,
        ordered_ids=(first_rule, second_rule),
    )


@pytest.mark.asyncio
async def test_creates_and_reads_nat_scope_in_evaluation_order(scenario):
    result = await scenario.use_case.execute(scenario.command)
    scope = await GetNatMappingScopeUseCase(
        RuntimeCacheNatMappingScopeRepository(scenario.cache)
    ).execute(result.nat_mapping_scope_id)
    first_rule, second_rule = scenario.ordered_ids
    scenario.reader.execute.assert_awaited_once_with(
        scenario.command.canonical_snapshot_id, (second_rule, first_rule)
    )
    scenario.provider.discover_vpcs.assert_awaited_once_with(
        scenario.command.csp_profile_id
    )
    scenario.get_target.assert_awaited_once_with(
        dev_obj_id=scenario.command.sdwan_target_id
    )
    assert scope is not None
    assert scope.title == "NAT migration"
    assert scope.canonical_nat_rule_ids == scenario.ordered_ids
    assert scope.canonical_snapshot_id == scenario.command.canonical_snapshot_id
    assert scope.csp_profile_id == scenario.command.csp_profile_id
    assert scope.vpc_id == scenario.command.vpc_id
    assert scope.sdwan_target_id == scenario.command.sdwan_target_id
    assert scope.sdwan_target_type == SdwanDeviceObjectType.DEVICE
    assert scope.rules_priority == MappingScopeRulesPriority.LOCAL
    assert (
        await RuntimeCacheMappingRepository(scenario.cache).get_scope_by_id(scope.id)
        is None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"canonical_nat_rule_ids": ()}, "Select at least one"),
        ({"rules_priority": "invalid"}, "must be LOCAL, PRE or POST"),
    ],
)
async def test_invalid_scope_settings_fail_before_io(scenario, changes, message):
    persist = AsyncMock()
    scenario.repository.add_nat_scope = persist
    with pytest.raises(MappingModuleDomainValidationError, match=message):
        await scenario.use_case.execute(replace(scenario.command, **changes))
    scenario.reader.execute.assert_not_awaited()
    scenario.provider.discover_vpcs.assert_not_awaited()
    persist.assert_not_awaited()


@pytest.mark.asyncio
async def test_rejects_a_rule_outside_the_snapshot_or_of_the_wrong_type(scenario):
    first_rule = scenario.ordered_ids[0]
    selection = scenario.reader.execute.return_value
    scenario.reader.execute.return_value = replace(selection, rules=selection.rules[:1])
    command = replace(scenario.command, canonical_nat_rule_ids=(first_rule, uuid4()))
    persist = AsyncMock()
    scenario.repository.add_nat_scope = persist
    with pytest.raises(MappingModuleDomainValidationError, match="must belong"):
        await scenario.use_case.execute(command)
    scenario.provider.discover_vpcs.assert_not_awaited()
    persist.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailable", ["vpc", "target"])
async def test_rejects_unavailable_csp_destination(scenario, unavailable):
    if unavailable == "vpc":
        scenario.provider.discover_vpcs.return_value = []
    else:
        scenario.get_target.return_value = None
    persist = AsyncMock()
    scenario.repository.add_nat_scope = persist
    with pytest.raises(MappingModuleNotFoundError, match="unavailable"):
        await scenario.use_case.execute(scenario.command)
    persist.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("priority", [MappingScopeRulesPriority.PRE, MappingScopeRulesPriority.POST])
async def test_nat_group_placement_and_recent_scope_list(scenario, priority):
    scenario.get_target.return_value = SdwanDeviceObject(
        "target", "Test group", SdwanDeviceObjectType.GROUP, None
    )
    with pytest.raises(MappingModuleDomainValidationError, match="must be PRE or POST"):
        await scenario.use_case.execute(scenario.command)
    created = await scenario.use_case.execute(
        replace(scenario.command, rules_priority=priority)
    )
    [scope] = await GetNatMappingScopeUseCase(scenario.repository).list_recent()
    assert scope.id == created.nat_mapping_scope_id
    assert scope.rules_priority == priority
    assert len(await scenario.repository.list_results(scope_id=scope.id)) == 2


def make_operand(rule, role, *, interface=None, **fields):
    return operand_to_hydrated_dto(
        CanonicalNatRuleOperand(
            canonical_snapshot_id=rule.canonical_snapshot_id,
            rule_id=rule.id,
            clause_no=1,
            role=role,
            position=1,
            operator=NatOperandOperator.IN,
            target_interface_id=interface.id if interface else None,
            **fields,
        ),
        target_object=None,
        target_zone=None,
        target_interface=interface,
    )


def make_translation(rule, side, **fields):
    return translation_to_hydrated_dto(
        CanonicalNatTranslation(
            canonical_snapshot_id=rule.canonical_snapshot_id,
            rule_id=rule.id,
            side=side,
            position=1,
            trigger=NatTranslationTrigger.ALWAYS,
            **fields,
        ),
        target_object=None,
        target_interface=None,
        original_address_object=None,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("group", [True, False])
async def test_nat_preview_reuses_shared_mapping_and_explicit_zones(scenario, group):
    command = scenario.command
    if group:
        command = replace(command, rules_priority=MappingScopeRulesPriority.POST)
        scenario.get_target.return_value = SdwanDeviceObject(
            "target", "Test group", SdwanDeviceObjectType.GROUP, None
        )
    selection = scenario.reader.execute.return_value
    original, second = selection.rules
    rule = replace(original.rule, action=NatAction.TRANSLATE, enabled=False)
    lan_id, addr_group_id, addr_id, dest_id = (uuid4() for _ in range(4))
    interface = CanonicalInterfaceSummaryDTO(uuid4(), "overlay", "overlay", [])
    operands = [
        make_operand(rule, NatOperandRole.INGRESS_ZONE, target_zone_id=lan_id),
        make_operand(rule, NatOperandRole.ROUTED_EGRESS_INTERFACE, interface=interface),
        make_operand(rule, NatOperandRole.SRC_OBJECT, target_object_id=addr_group_id),
        make_operand(rule, NatOperandRole.DST_OBJECT, target_object_id=dest_id),
        make_operand(rule, NatOperandRole.PROTOCOL, protocol_number=17),
        make_operand(rule, NatOperandRole.DST_PORT, port_from=20000, port_to=20000),
    ]
    rewrites = [
        make_translation(
            rule,
            NatTranslationSide.SOURCE,
            address_mode=NatAddressMode.DYNAMIC,
            address_source=NatAddressSource.INTERFACE,
            target_interface_id=interface.id,
            port_mode=NatPortMode.FIXED if group else NatPortMode.ALLOCATE,
            fixed_port=55922 if group else None,
            allocate_port_from=None if group else 5700,
            allocate_port_to=None if group else 7000,
        )
    ]
    if not group:
        rewrites.append(
            make_translation(
                rule,
                NatTranslationSide.DESTINATION,
                address_mode=NatAddressMode.PRESERVE,
                address_source=NatAddressSource.NONE,
                port_mode=NatPortMode.PRESERVE,
            )
        )
    rules = (
        replace(original, rule=rule, operands=operands, translations=rewrites),
        replace(
            second,
            operands=[
                make_operand(second.rule, NatOperandRole.PROTOCOL, protocol_number=17),
                make_operand(
                    second.rule, NatOperandRole.SRC_PORT, port_from=10, port_to=10
                ),
            ],
        ),
    )
    scenario.reader.execute.return_value = replace(
        selection,
        rules=rules,
        entities=CanonicalScopeEntities(
            [CanonicalZone(lan_id, "lan", "LAN")],
            [
                CanonicalAddrObject(
                    addr_group_id, CanonicalAddrObjKind.ADDR_GROUP, "LAN addresses"
                ),
                CanonicalAddrObject(
                    addr_id,
                    CanonicalAddrObjKind.SUBNET,
                    "LAN subnet",
                    parent_ids=(addr_group_id,),
                    cidr="192.0.2.0/24",
                ),
                CanonicalAddrObject(
                    dest_id,
                    CanonicalAddrObjKind.SUBNET,
                    "Routed subnet",
                    cidr="198.51.100.0/24",
                ),
            ],
            [],
        ),
        interface_zone_hints={interface.id: "Overlay"},
    )
    catalog = scenario.catalog
    catalog.zones.extend(
        [
            SdwanZone(9, 9, "LAN", SdwanZoneType.LAN),
            SdwanZone(10, 10, "WAN", SdwanZoneType.WAN),
            SdwanZone(12, 12, "Overlay", SdwanZoneType.WGD),
        ]
    )
    catalog.addr_objs.extend(
        [
            SdwanAddrObject(
                5,
                (),
                "LAN prefix A",
                SdwanAddrObjectType.PREFIX,
                prefix=IPv4Network("192.0.2.0/24"),
            ),
            SdwanAddrObject(
                6,
                (),
                "LAN prefix B",
                SdwanAddrObjectType.PREFIX,
                prefix=IPv4Network("192.0.2.0/24"),
            ),
            SdwanAddrObject(
                11,
                (),
                "Routed subnet",
                SdwanAddrObjectType.NETWORK,
                network_id="subnet",
                network=IPv4Network("198.51.100.0/24"),
            ),
        ]
    )
    created_service = SdwanService(
        33, "UDP/20000", SdwanServiceL4Proto.UDP, ((20000, 20000),), None
    )

    async def create_service(*, payload):
        assert payload.port_start == payload.port_end == 20000
        catalog.services.append(created_service)
        return created_service

    scenario.gateway.create_service.side_effect = create_service
    scope_id = (await scenario.use_case.execute(command)).nat_mapping_scope_id
    object_repo = RuntimeCacheMappingRepository(scenario.cache, include_nat=True)
    projection_use_case = GetNatMappingProjectionUseCase(
        scenario.repository, object_repo, scenario.provider
    )
    projection = await projection_use_case.execute(scope_id)
    before, unsupported = projection.rules
    assert not before.ready
    assert before.target["endpoint"]["dst_zone"]["zones"] == []
    assert any(
        "Выберите зону назначения" in message for message in before.needs_mapping
    )
    assert any("порт источника (10)" in message for message in unsupported.limitations)

    results = await object_repo.list_results(scope_id=scope_id)
    ambiguous = next(item for item in results if item.canonical_object_id == addr_id)
    candidate = next(item for item in ambiguous.candidates if item.sdwan_entity_id == 5)
    await SelectEntityCandidateUseCase(object_repo).execute(
        SelectEntityCandidateCommand(scope_id, ambiguous.id, candidate.id)
    )
    await SelectSdwanEntityDirectlyUseCase(object_repo, scenario.provider).execute(
        SelectSdwanEntityDirectlyCommand(scope_id, ambiguous.id, 6)
    )
    refresh = RefreshMappingScopeCatalogFingerprintUseCase(
        object_repo, scenario.provider
    )
    creator = SelectEntityWithCreateOnSdwanUseCase(
        object_repo, scenario.provider, SimpleNamespace(), refresh
    )
    await AutoSelectEntitiesWithCreateForScopeUseCase(
        object_repo, creator, refresh,
        AssignNatInterfaceZonesUseCase(scenario.repository, scenario.provider),
    ).execute(AutoSelectEntitiesWithCreateForScopeCommand(scope_id))
    scenario.gateway.create_service.assert_awaited_once()
    assign = AssignNatInterfaceZonesUseCase(scenario.repository, scenario.provider)
    with pytest.raises(MappingModuleDomainValidationError, match="unavailable"):
        await assign.execute(
            AssignNatInterfaceZonesCommand(
                scope_id,
                NatOperandRole.ROUTED_EGRESS_INTERFACE,
                (99,),
                operands[1].id,
            )
        )
    await assign.execute(
        AssignNatInterfaceZonesCommand(
            scope_id,
            NatOperandRole.ROUTED_EGRESS_INTERFACE,
            (10, 10),
            operands[1].id if group else None,
        )
    )
    after = (await projection_use_case.execute(scope_id)).rules[0]
    assert after.ready
    if group:
        assert [
            mapping.canonical_group_name
            for mapping in after.mappings
            if mapping.role == "Source address"
        ] == ["LAN addresses"]
    assert after.target == {
        "kind": "nat",
        "name": rule.name,
        "description": "",
        "tags": [],
        "activated": False,
        "parent": "target",
        "priority": command.rules_priority.value,
        "policy_position": {"position": "tail"},
        "endpoint": {
            "endpoint_type": "zone",
            "src_zone": {"kind": "custom", "zones": [9]},
            "dst_zone": {"kind": "custom", "zones": [10]},
        },
        "src_address": [{"id": 6, "type": "prefix"}],
        "dst_address": [{"id": 11, "type": "network"}],
        "service": [33],
        "nat_type": "snat" if group else "twice",
        "snat": {
            "mode": "out_iface",
            "translated_port": (
                {"from": 55922, "to": 55922} if group else {"from": 5700, "to": 7000}
            ),
        },
        **({} if group else {"dnat": {"mode": "no_translation"}}),
    }
    static = make_translation(
        rule,
        NatTranslationSide.DESTINATION,
        address_mode=NatAddressMode.STATIC,
        address_source=NatAddressSource.OBJECT,
        port_mode=NatPortMode.PRESERVE,
        target_object_id=dest_id,
    )
    modified = await scenario.repository.get_scope_by_id(scope_id)
    assert modified is not None
    results = await object_repo.list_results(scope_id=scope_id)
    dnat_only = replace(
        modified, source_rules=(replace(rules[0], translations=[static]),)
    )
    [projected] = build_nat_mapping_projection(dnat_only, results, catalog).rules
    assert projected.target["nat_type"] == "dnat"
    assert projected.target["dnat"] == {"mode": "static"}
    assert projected.field_issues["dnat"] == "limited"
    assert not projected.needs_mapping
    assert projected.target["endpoint"]["dst_zone"] == {"kind": "custom", "zones": []}
    assert projected.field_issues["dst_zone"] == "limited"
    assert any("RR.NAT.08" in reason for reason in projected.limitations)
    if group:
        assert any(
            "static недоступен" in reason
            for reason in projected.limitations
        )
        unchanged = replace(
            static,
            address_mode=NatAddressMode.PRESERVE,
            address_source=NatAddressSource.NONE,
            target_object_id=None,
        )
        with_dnat = replace(
            rules[0],
            operands=[row for row in operands if row.id != operands[1].id],
            translations=[unchanged],
        )
        legacy = replace(modified, sdwan_target_type=None, source_rules=(with_dnat,))
        [projected] = build_nat_mapping_projection(legacy, results, catalog).rules
        assert projected.ready
        assert projected.target["dnat"] == {"mode": "no_translation"}
        assert projected.target["policy_position"] == {"position": "tail"}

        twice = replace(
            with_dnat,
            translations=[replace(unchanged, side=NatTranslationSide.SOURCE), unchanged],
        )
        [projected] = build_nat_mapping_projection(
            replace(legacy, source_rules=(twice,)), results, catalog
        ).rules
        assert projected.target["nat_type"] == "twice"
        assert projected.field_issues["nat_type"] == "limited"
        assert any("RR.NAT.09" in reason for reason in projected.limitations)

        for port in (5699, 5700, 65535, 65536):
            ingress_rewrite = replace(
                rewrites[0],
                address_source=NatAddressSource.INGRESS_INTERFACE,
                target_interface_id=None,
                fixed_port=port,
            )
            [projected] = build_nat_mapping_projection(
                replace(legacy, source_rules=(replace(with_dnat, translations=[ingress_rewrite]),)),
                results,
                catalog,
            ).rules
            assert projected.payload is None
            assert projected.field_issues["dst_zone"] == "mapping"
            [projected] = build_nat_mapping_projection(
                replace(legacy, source_rules=(replace(rules[0], translations=[ingress_rewrite]),)),
                results,
                catalog,
            ).rules
            assert projected.target["snat"]["mode"] == "in_iface"
            assert projected.ready == (5700 <= port <= 65535)
            if projected.ready:
                assert projected.target["snat"]["translated_port"] == {
                    "from": port, "to": port,
                }
            else:
                assert projected.field_issues["snat"] == "limited"
                assert "translated_port" not in projected.target["snat"]
        return

    assert projected.field_issues["dst_address"] == "limited"
    combined = replace(
        dnat_only,
        source_rules=(replace(rules[0], translations=[rewrites[0], static]),),
    )
    [projected] = build_nat_mapping_projection(combined, results, catalog).rules
    assert not projected.needs_mapping
    assert projected.target["nat_type"] == "twice"
    assert projected.target["snat"]["mode"] == "out_iface"
    assert projected.target["dnat"]["mode"] == "static"
    assert "nat_type" not in projected.field_issues

    with pytest.raises(MappingModuleDomainValidationError, match="LAN or WAN"):
        await assign.execute(
            AssignNatInterfaceZonesCommand(
                scope_id, NatOperandRole.ROUTED_EGRESS_INTERFACE, (12,), operands[1].id
            )
        )
    assert (await projection_use_case.execute(scope_id)).rules[0].ready

    source_interface = make_operand(
        rule,
        NatOperandRole.INGRESS_INTERFACE,
        interface=CanonicalInterfaceSummaryDTO(uuid4(), "inside", "inside", []),
    )
    override_rule = replace(
        rules[0],
        rule=replace(
            rule,
            egress_mode=NatEgressMode.OVERRIDE,
            egress_override_interface_id=interface.id,
        ),
        operands=[source_interface, *operands[2:]],
        translations=[rewrites[0], static],
        egress_override_interface=interface,
    )
    override_scope = replace(modified, id=uuid4(), source_rules=(override_rule,))
    await scenario.repository.add_nat_scope(override_scope, results)
    [before] = build_nat_mapping_projection(override_scope, results, catalog).rules
    assert before.field_issues.get("dst_zone") == "mapping"
    assert not any("FR.NAT.02.27" in reason for reason in before.limitations)
    with pytest.raises(MappingModuleDomainValidationError, match="unavailable"):
        await assign.execute(
            AssignNatRuleZonesCommand(
                override_scope.id, rule.id, {source_interface.id: (9,), rule.id: (99,)}
            )
        )
    untouched = await scenario.repository.get_scope_by_id(override_scope.id)
    assert untouched is not None
    assert untouched.interface_zones == override_scope.interface_zones

    await assign.execute(
        AssignNatRuleZonesCommand(
            override_scope.id, rule.id, {source_interface.id: (9,), rule.id: (10,)}
        )
    )
    saved = await scenario.repository.get_scope_by_id(override_scope.id)
    assert saved is not None
    assert saved.interface_zones[source_interface.id] == (9,)
    assert saved.interface_zones[rule.id] == (10,)
    [after] = (await projection_use_case.execute(override_scope.id)).rules
    assert after.target["endpoint"]["dst_zone"]["zones"] == [10]
    assert "dst_zone" not in after.field_issues
    assert "nat_type" not in after.field_issues
    assert after.field_issues["dst_address"] == "limited"
    await assign.execute(
        AssignNatInterfaceZonesCommand(
            override_scope.id, NatOperandRole.ROUTED_EGRESS_INTERFACE, (), rule.id
        )
    )
    assert (await projection_use_case.execute(override_scope.id)).rules[0].field_issues[
        "dst_zone"
    ] == "mapping"
    await assign.execute(
        AssignNatInterfaceZonesCommand(
            override_scope.id, NatOperandRole.ROUTED_EGRESS_INTERFACE, (10,)
        )
    )
    assert (await projection_use_case.execute(override_scope.id)).rules[0].target[
        "endpoint"
    ]["dst_zone"]["zones"] == [10]


@pytest.mark.asyncio
async def test_device_twice_supports_dynamic_ip_range_and_static_host(scenario):
    selection = scenario.reader.execute.return_value
    source = selection.rules[0]
    rule = replace(source.rule, action=NatAction.TRANSLATE)
    source_zone, destination_zone, src, dst, pool, host = (uuid4() for _ in range(6))
    static = make_translation(
        rule,
        NatTranslationSide.DESTINATION,
        address_mode=NatAddressMode.STATIC,
        address_source=NatAddressSource.OBJECT,
        port_mode=NatPortMode.PRESERVE,
        target_object_id=host,
    )
    dynamic = make_translation(
        rule,
        NatTranslationSide.SOURCE,
        address_mode=NatAddressMode.DYNAMIC,
        address_source=NatAddressSource.POOL,
        port_mode=NatPortMode.ALLOCATE,
        target_object_id=pool,
        allocate_port_from=6000,
        allocate_port_to=6700,
    )
    detail = replace(
        source,
        rule=rule,
        translations=[dynamic, static],
        operands=[
            make_operand(rule, NatOperandRole.INGRESS_ZONE, target_zone_id=source_zone),
            make_operand(
                rule, NatOperandRole.ROUTED_EGRESS_ZONE, target_zone_id=destination_zone
            ),
            make_operand(rule, NatOperandRole.SRC_OBJECT, target_object_id=src),
            make_operand(rule, NatOperandRole.DST_OBJECT, target_object_id=dst),
        ],
    )
    scenario.reader.execute.return_value = replace(
        selection,
        rules=(detail,),
        entities=CanonicalScopeEntities(
            [
                CanonicalZone(source_zone, "lan", "LAN"),
                CanonicalZone(destination_zone, "wan", "WAN"),
            ],
            [
                CanonicalAddrObject(
                    src, CanonicalAddrObjKind.SUBNET, "LAN network", cidr="192.0.2.0/24"
                ),
                CanonicalAddrObject(
                    dst, CanonicalAddrObjKind.HOST, "External", cidr="198.51.100.22/32"
                ),
                CanonicalAddrObject(
                    pool,
                    CanonicalAddrObjKind.RANGE,
                    "Pool",
                    range_start="192.0.2.28",
                    range_end="192.0.2.29",
                ),
                CanonicalAddrObject(
                    host, CanonicalAddrObjKind.HOST, "Server", cidr="192.0.2.21/32"
                ),
            ],
            [],
        ),
    )
    catalog = scenario.catalog
    catalog.zones.extend(
        [
            SdwanZone(9, 9, "LAN", SdwanZoneType.LAN),
            SdwanZone(10, 10, "WAN", SdwanZoneType.WAN),
        ]
    )
    catalog.addr_objs.extend(
        [
            SdwanAddrObject(
                11,
                (),
                "LAN network",
                SdwanAddrObjectType.NETWORK,
                network_id="lan",
                network=IPv4Network("192.0.2.0/24"),
            ),
            SdwanAddrObject(
                22,
                (),
                "External",
                SdwanAddrObjectType.HOST,
                host=IPv4Address("198.51.100.22"),
            ),
            SdwanAddrObject(
                29,
                (),
                "Pool",
                SdwanAddrObjectType.IP_RANGE,
                ip_range_from=IPv4Address("192.0.2.28"),
                ip_range_to=IPv4Address("192.0.2.29"),
            ),
            SdwanAddrObject(
                21,
                (),
                "Server",
                SdwanAddrObjectType.HOST,
                host=IPv4Address("192.0.2.21"),
            ),
        ]
    )
    catalog.services.append(
        SdwanService(33, "Any", SdwanServiceL4Proto.ANY, None, None)
    )
    scope_id = (
        await scenario.use_case.execute(
            replace(scenario.command, canonical_nat_rule_ids=(rule.id,))
        )
    ).nat_mapping_scope_id
    scope = await scenario.repository.get_scope_by_id(scope_id)
    assert scope is not None
    results = await scenario.repository.list_results(scope_id=scope_id)
    [projected] = build_nat_mapping_projection(scope, results, catalog).rules
    assert projected.ready
    assert not projected.field_issues
    assert projected.target["nat_type"] == "twice"
    assert projected.target["snat"] == {
        "mode": "dynamic",
        "translated_address": {"id": 29, "type": "ip_range"},
        "translated_port": {"from": 6000, "to": 6700},
    }
    assert projected.target["dnat"] == {
        "mode": "static",
        "translated_address": {"id": 21, "type": "host"},
        "translated_port": None,
    }

    dynamic_host = replace(
        dynamic, address_source=NatAddressSource.OBJECT, target_object_id=dst
    )
    override = CanonicalInterfaceSummaryDTO(uuid4(), "outside", "outside", [])
    rule_with_override = replace(
        rule, egress_mode=NatEgressMode.OVERRIDE, egress_override_interface_id=override.id
    )
    host_scope = replace(
        scope,
        source_rules=(replace(
            detail,
            rule=rule_with_override,
            translations=[dynamic_host, static],
            egress_override_interface=override,
        ),),
    )
    [projected] = build_nat_mapping_projection(host_scope, results, catalog).rules
    assert projected.target["snat"]["mode"] == "dynamic"
    assert "translated_address" not in projected.target["snat"]
    assert projected.pending_snat_host == IPv4Address("198.51.100.22")
    assert "snat" not in projected.field_issues
    assert "dst_zone" not in projected.field_issues
    assert "dnat" not in projected.field_issues
    assert projected.target["dnat"]["mode"] == "static"
    assert projected.ready
    assert projected.payload is None

    interface_rewrite = replace(
        dynamic,
        address_source=NatAddressSource.ROUTED_EGRESS_INTERFACE,
        target_object_id=None,
        allocate_port_from=None,
        allocate_port_to=None,
    )
    overlay_catalog = replace(
        catalog,
        zones=[
            replace(zone, type=SdwanZoneType.WGD) if zone.id == 10 else zone
            for zone in catalog.zones
        ],
    )
    interface_scope = replace(
        scope, source_rules=(replace(detail, translations=[interface_rewrite, static]),)
    )
    [projected] = build_nat_mapping_projection(
        interface_scope, results, catalog
    ).rules
    assert projected.ready
    assert projected.target["snat"] == {"mode": "out_iface"}
    assert projected.target["dnat"]["mode"] == "static"

    [projected] = build_nat_mapping_projection(
        interface_scope, results, overlay_catalog
    ).rules
    assert not projected.ready
    assert projected.field_issues["dst_zone"] == "limited"
    assert any("Несовместимые зоны · WAN" in reason for reason in projected.limitations)

    dnat_only = replace(
        detail,
        operands=[row for row in detail.operands if row.role != NatOperandRole.ROUTED_EGRESS_ZONE],
        translations=[static],
    )
    [projected] = build_nat_mapping_projection(
        replace(scope, source_rules=(dnat_only,)), results, catalog
    ).rules
    assert projected.ready
    assert projected.target["nat_type"] == "dnat"
    assert projected.target["policy_position"] == {"position": "tail"}

    dnat_with_port = replace(
        dnat_only, translations=[replace(static, port_mode=NatPortMode.FIXED, fixed_port=8080)]
    )
    port_scope = replace(scope, source_rules=(dnat_with_port,))
    [projected] = build_nat_mapping_projection(port_scope, results, catalog).rules
    assert projected.field_issues["service"] == "limited"
    assert any("TCP или UDP" in reason for reason in projected.limitations)
    assert projected.payload is None

    for last_port in (443, 444):
        port_catalog = replace(
            catalog,
            services=[SdwanService(33, "HTTPS", SdwanServiceL4Proto.TCP, ((443, last_port),), None)],
        )
        [projected] = build_nat_mapping_projection(port_scope, results, port_catalog).rules
        assert ("service" in projected.field_issues) == (last_port != 443)
        assert projected.ready == (last_port == 443)
        if projected.ready:
            assert projected.target["dnat"]["translated_port"] == {"from": 8080, "to": 8080}

    prefix_catalog = replace(
        catalog,
        addr_objs=[
            *[obj for obj in catalog.addr_objs if obj.id not in (21, 22)],
            SdwanAddrObject(
                22, (), "External", SdwanAddrObjectType.PREFIX,
                prefix=IPv4Network("198.51.100.0/24"),
            ),
            SdwanAddrObject(
                21, (), "Server", SdwanAddrObjectType.PREFIX,
                prefix=IPv4Network("192.0.2.0/25"),
            ),
        ],
    )
    [projected] = build_nat_mapping_projection(
        replace(scope, source_rules=(dnat_only,)), results, prefix_catalog
    ).rules
    assert projected.field_issues["dst_address"] == "limited"
    assert any("по типу и размеру" in reason for reason in projected.limitations)


def _config_one_selection():
    sample = Path(__file__).resolve().parents[4] / "docs/samples/config_one.cfg"
    return _asa_selection(sample.read_text(), expected_counts=(12, 48, 24))


def _asa_selection(raw, expected_counts=None):
    parsed = CiscoAsaParserAdapter().parse(raw)
    result = CiscoAsaNormalizerAdapter().normalize(parsed, source_snapshot_id=uuid4())
    canonical = result.canonical
    graph = canonical.nat
    assert graph is not None
    assert str(graph.coverage_status) == "complete"
    if expected_counts:
        assert (len(graph.rules), len(graph.operands), len(graph.translations)) == expected_counts
    targets = NatTargets(
        objects={obj.id: object_summary_to_dto(obj) for obj in canonical.objects},
        zones={},
        interfaces={item.id: interface_summary_to_dto(item) for item in graph.interfaces},
    )
    parents = {}
    for member in canonical.object_members:
        parents.setdefault(member.child_object_id, []).append(member.parent_object_id)
    return NatMappingSelection(
        rules=tuple(
            CanonicalNatRuleDetailDTO(
                rule_to_dto(rule),
                [targets.operand(row) for row in graph.operands if row.rule_id == rule.id],
                [targets.translation(row) for row in graph.translations if row.rule_id == rule.id],
                targets.interfaces.get(rule.egress_override_interface_id),
            )
            for rule in graph.rules
        ),
        objects=[
            object_to_dto(obj, parent_ids=tuple(parents.get(obj.id, ())))
            for obj in canonical.objects
        ],
        zones=[],
        interface_zone_hints={},
    )


def _seed_config_one_catalog(catalog, objects):
    catalog.zones.extend(
        [
            SdwanZone(10, 10, "LAN", SdwanZoneType.LAN),
            SdwanZone(11, 11, "WAN", SdwanZoneType.WAN),
            SdwanZone(12, 12, "Overlay", SdwanZoneType.WGD),
            SdwanZone(13, 13, "RA VPN", SdwanZoneType.WGRA),
        ]
    )
    catalog.services.append(SdwanService(33, "Any", SdwanServiceL4Proto.ANY, None, None))
    addresses = {}
    for obj in objects:
        if obj.cidr and obj.cidr not in addresses:
            if obj.object_kind == ObjectKind.HOST:
                data = {"host": IPv4Network(obj.cidr).network_address}
                obj_type = SdwanAddrObjectType.HOST
            elif obj.object_kind == ObjectKind.SUBNET:
                data = {"prefix": IPv4Network(obj.cidr)}
                obj_type = SdwanAddrObjectType.PREFIX
            else:
                continue
            addresses[obj.cidr] = SdwanAddrObject(
                len(addresses) + 100, (), obj.name, obj_type, **data
            )
    catalog.addr_objs.extend(addresses.values())
    catalog.addr_objs.append(
        SdwanAddrObject(
            19, (), "Network matching ASA 319", SdwanAddrObjectType.NETWORK,
            network_id="network-319", network=IPv4Network("100.117.2.0/24"),
        )
    )
    return addresses


@pytest.mark.asyncio
async def test_config_one_nat_materializes_host_ranges_on_send(scenario):
    selection = _config_one_selection()
    assert [row.rule.name.rsplit(" ", 1)[-1] for row in selection.rules] == [
        str(line) for line in range(315, 327)
    ]
    ids = tuple(row.rule.id for row in selection.rules)
    reader = CanonicalNatReader(SimpleNamespace(execute=AsyncMock(return_value=selection)))
    scenario.reader.execute.return_value = await reader.execute(
        scenario.command.canonical_snapshot_id, ids
    )
    addresses = _seed_config_one_catalog(scenario.catalog, selection.objects)
    range_318 = SdwanAddrObject(
        25, (), "Pool 318", SdwanAddrObjectType.IP_RANGE,
        ip_range_from=IPv4Address("100.117.0.91"), ip_range_to=IPv4Address("100.117.0.91"),
    )
    range_319 = SdwanAddrObject(
        26, (), "Pool 319", SdwanAddrObjectType.IP_RANGE,
        ip_range_from=IPv4Address("10.255.35.1"), ip_range_to=IPv4Address("10.255.35.1"),
    )
    scenario.catalog.addr_objs.append(range_318)
    scope_id = (await scenario.use_case.execute(
        replace(scenario.command, canonical_nat_rule_ids=tuple(reversed(ids)))
    )).nat_mapping_scope_id
    zones = AssignNatInterfaceZonesUseCase(scenario.repository, scenario.provider)
    for dst_zones in ((12, 13), (11, 12)):
        with pytest.raises(MappingModuleDomainValidationError, match="LAN or WAN"):
            await zones.execute(AssignNatRuleZonesCommand(
                scope_id, ids[0], {ids[0]: dst_zones}
            ))
    for source in selection.rules:
        await zones.execute(
            AssignNatRuleZonesCommand(scope_id, source.rule.id, {
                source.operands[0].id: (10, ),
                source.rule.id: (11 if source.rule.position <= 3 else 10, ),
            })
        )
    project = GetNatMappingProjectionUseCase(
        scenario.repository, scenario.repository, scenario.provider
    )
    edit = EditNatRuleMappingUseCase(scenario.repository, project)
    before = await project.execute(scope_id)
    first, _, _, fourth, fifth, *_ = before.rules
    assert first.target["snat"] == {"mode": "out_iface"}
    assert first.after_dnat["destination_address"][0]["id"] == addresses["10.39.220.13/32"].id
    assert first.ready
    assert fourth.target["snat"]["translated_address"] == {"id": 25, "type": "ip_range"}
    assert fourth.target["dst_address"] == [
        {"id": addresses["100.117.0.91/32"].id, "type": "host"}
    ]
    assert fifth.target["dst_address"] == [
        {"id": addresses["100.117.2.0/24"].id, "type": "prefix"}
    ]
    assert fifth.ready and fifth.pending_snat_host == IPv4Address("10.255.35.1")
    assert fifth.payload is None
    original_results = await scenario.repository.list_results(scope_id=scope_id)
    snat_mapping = next(mapping for mapping in fifth.mappings if mapping.field == "snat")
    assert snat_mapping.result is not None
    select = SelectSdwanEntityDirectlyUseCase(scenario.repository, scenario.provider)
    different_host = addresses["10.39.220.13/32"]
    await select.execute(SelectSdwanEntityDirectlyCommand(
        scope_id, snat_mapping.result.id, different_host.id
    ))
    updated = (await project.execute(scope_id)).rules[4]
    assert updated.ready and updated.pending_snat_host == different_host.host
    assert updated.source == fifth.source
    await select.execute(SelectSdwanEntityDirectlyCommand(
        scope_id, snat_mapping.result.id, range_318.id
    ))
    updated = (await project.execute(scope_id)).rules[4]
    assert updated.ready and updated.pending_snat_host is None
    assert updated.target["snat"]["translated_address"] == {"id": 25, "type": "ip_range"}
    await scenario.repository.save_result(snat_mapping.result)
    create = scenario.gateway.create_addr_object
    create.assert_not_awaited()

    for text in ("5699-6000", "5800-", "6000-5800", "5800-5800", "65536"):
        with pytest.raises(MappingModuleDomainValidationError, match="ascending"):
            await edit.execute(SetNatRulePatPorts(scope_id, ids[0], text))
    await edit.execute(SetNatRulePatPorts(scope_id, ids[0], "5800"))
    assert (await project.execute(scope_id)).rules[0].target["snat"]["translated_port"] == {
        "from": 5800, "to": 5800
    }
    await edit.execute(SetNatRulePatPorts(scope_id, ids[0], "5800 - 6000"))
    with_range = (await project.execute(scope_id)).rules[0]
    assert with_range.ready
    assert with_range.target["snat"]["translated_port"] == {"from": 5800, "to": 6000}
    await edit.execute(SetNatRulePatPorts(scope_id, ids[0], ""))
    assert (await project.execute(scope_id)).rules[0].target["snat"] == {"mode": "out_iface"}
    await edit.execute(SetNatRulePatPorts(scope_id, ids[4], "6000"))
    assert (await project.execute(scope_id)).rules[4].target["snat"]["translated_port"] == {
        "from": 6000, "to": 6000
    }
    create.assert_not_awaited()

    post = scenario.gateway.create_nat_policies = AsyncMock(side_effect=_created_policies)
    save_nat_report = AsyncMock()
    push = PushNatRulesUseCase(
        project,
        scenario.provider,
        EnsureSingleHostRangeUseCase(scenario.provider),
        InMemoryTTLStore(ttl_seconds=60, max_entries=10),
        reports_writer=ExecuteNatReportsWriter(
            lambda: SimpleNamespace(execute=save_nat_report)
        ),
    )
    dnat_target = addresses["10.125.9.0/24"]
    prepared = await push.prepare(scope_id)
    scenario.catalog.addr_objs.remove(dnat_target)
    with pytest.raises(ExecuteModuleConflictError, match="Mapping or CSP policies changed"):
        await push.execute(prepared.id, {})
    post.assert_not_awaited()
    create.assert_not_awaited()
    create.side_effect = SDWANCspHttpResponseError("Unexpected create")
    blocked = await push.execute((await push.prepare(scope_id)).id, {})
    assert fifth.source.rule.name in blocked.skipped_rules
    assert all(
        call.args[0].ip_range_from != "10.255.35.1"
        for call in create.await_args_list
    )
    scenario.catalog.addr_objs.append(dnat_target)
    post.reset_mock()
    create.reset_mock()
    create.side_effect = SDWANCspHttpResponseError("CSP rejected create")
    failure = await push.execute((await push.prepare(scope_id)).id, {})
    assert next(row for row in failure.results if row.rule_name == first.source.rule.name).succeeded
    assert "CSP rejected create" in next(
        row for row in failure.results if row.rule_name == fifth.source.rule.name
    ).error
    assert all(item["name"] != fifth.source.rule.name for call in post.await_args_list for item in call.args[0])

    def create_range(payload):
        if payload.ip_range_from != "10.255.35.1":
            raise SDWANCspHttpResponseError("Another host")
        scenario.catalog.addr_objs.append(range_319)
        return range_319

    def reject_bulk(_payloads):
        raise SDWANCspHttpResponseError("CSP bulk creation was not confirmed")

    create.side_effect = create_range
    post.side_effect = reject_bulk
    failure = await push.execute((await push.prepare(scope_id)).id, {})
    assert all(not row.succeeded for row in failure.results)
    assert failure.commit_id is None
    scenario.catalog.zones[1] = replace(scenario.catalog.zones[1], type=SdwanZoneType.WGD)
    post.reset_mock()
    post.side_effect = _created_policies
    batch = await push.execute((await push.prepare(scope_id)).id, {})
    assert first.source.rule.name in batch.skipped_rules
    assert next(row for row in batch.results if row.rule_name == fifth.source.rule.name).succeeded
    sent = next(item for item in post.await_args.args[0] if item["name"] == fifth.source.rule.name)
    assert sent["snat"]["translated_address"] == {"id": 26, "type": "ip_range"}
    assert sent["dnat"] == fifth.target["dnat"]
    expected_create = CreateAddrObjectPayload(
        SdwanAddrObjectType.IP_RANGE, ip_range_from="10.255.35.1", ip_range_to="10.255.35.1"
    )
    assert sum(call.args == (expected_create,) for call in create.await_args_list) == 2
    after = await project.execute(scope_id)
    assert after.scope.source_rules == before.scope.source_rules
    assert after.scope.entities == before.scope.entities
    assert await scenario.repository.list_results(scope_id=scope_id) == original_results


@pytest.mark.asyncio
@pytest.mark.parametrize("arp_mode", [None, NatProxyArpMode.ENABLED, NatProxyArpMode.DISABLED])
async def test_cluster_sends_mirrored_bidirectional_pair_as_one_policy(scenario, arp_mode):
    scenario.get_target.return_value = SdwanDeviceObject(
        "target", "Cluster", SdwanDeviceObjectType.GROUP, None, is_cluster=True
    )
    selection = scenario.reader.execute.return_value
    forward, reverse = selection.rules
    original, translated, peer, lan, wan = (uuid4() for _ in range(5))
    forward_rule = replace(
        forward.rule, action=NatAction.TRANSLATE, proxy_arp_mode=arp_mode
    )
    reverse_rule = replace(
        reverse.rule, action=NatAction.TRANSLATE, reverse_of_rule_id=forward_rule.id,
        rule_set_id=forward_rule.rule_set_id,
    )
    forward = replace(
        forward,
        rule=forward_rule,
        operands=[
            make_operand(forward_rule, NatOperandRole.INGRESS_ZONE, target_zone_id=lan),
            make_operand(forward_rule, NatOperandRole.ROUTED_EGRESS_ZONE, target_zone_id=wan),
            make_operand(forward_rule, NatOperandRole.SRC_OBJECT, target_object_id=original),
            make_operand(forward_rule, NatOperandRole.DST_OBJECT, target_object_id=peer),
        ],
        translations=[
            make_translation(
                forward_rule, NatTranslationSide.SOURCE,
                address_mode=NatAddressMode.STATIC, address_source=NatAddressSource.OBJECT,
                port_mode=NatPortMode.PRESERVE, target_object_id=translated,
                original_address_object_id=original,
            )
        ],
    )
    reverse = replace(
        reverse,
        rule=reverse_rule,
        operands=[
            make_operand(reverse_rule, NatOperandRole.INGRESS_ZONE, target_zone_id=wan),
            make_operand(reverse_rule, NatOperandRole.ROUTED_EGRESS_ZONE, target_zone_id=lan),
            make_operand(reverse_rule, NatOperandRole.SRC_OBJECT, target_object_id=peer),
            make_operand(reverse_rule, NatOperandRole.DST_OBJECT, target_object_id=translated),
        ],
        translations=[
            make_translation(
                reverse_rule, NatTranslationSide.DESTINATION,
                address_mode=NatAddressMode.STATIC, address_source=NatAddressSource.OBJECT,
                port_mode=NatPortMode.PRESERVE, target_object_id=original,
                original_address_object_id=translated,
            )
        ],
    )
    any_id = 33 if arp_mode is None else 87
    scenario.catalog.services.append(
        SdwanService(any_id, "Any", SdwanServiceL4Proto.ANY, None, None)
    )
    hosts = [
        (original, "Original", "192.0.2.10"),
        (translated, "Translated", "198.51.100.10"),
        (peer, "Peer", "203.0.113.10"),
    ]
    scenario.catalog.zones.extend([
        SdwanZone(9, 9, "LAN", SdwanZoneType.LAN),
        SdwanZone(10, 10, "WAN", SdwanZoneType.WAN),
    ])
    scenario.catalog.addr_objs.extend(
        SdwanAddrObject(index, (), name, SdwanAddrObjectType.HOST, host=IPv4Address(ip))
        for index, (_, name, ip) in enumerate(hosts, 20)
    )
    scenario.reader.execute.return_value = replace(
        selection,
        rules=(forward, reverse),
        entities=CanonicalScopeEntities(
            [CanonicalZone(lan, "lan", "LAN"), CanonicalZone(wan, "wan", "WAN")],
            [
                CanonicalAddrObject(host_id, CanonicalAddrObjKind.HOST, name, cidr=f"{ip}/32")
                for host_id, name, ip in hosts
            ],
            [],
        ),
    )
    with pytest.raises(MappingModuleDomainValidationError, match="Cluster must be LOCAL"):
        await scenario.use_case.execute(
            replace(scenario.command, rules_priority=MappingScopeRulesPriority.POST)
        )
    scope_id = (await scenario.use_case.execute(scenario.command)).nat_mapping_scope_id
    project = GetNatMappingProjectionUseCase(
        scenario.repository, scenario.repository, scenario.provider
    )
    main, merged = (await project.execute(scope_id)).rules
    assert main.ready
    assert merged.combined_into_rule_id == forward_rule.id
    assert not merged.ready
    assert main.source.rule.proxy_arp_mode == arp_mode
    assert "proxy_arp_mode" not in main.target
    assert main.target["nat_type"] == "bidir"
    assert main.target["service"] == [any_id]
    assert main.target["priority"] == "local"
    assert main.target["parent"] == "target"
    assert main.target["snat"]["translated_address"] == {"id": 21, "type": "host"}
    assert "dnat" not in main.target

    post = scenario.gateway.create_nat_policies = AsyncMock(side_effect=_created_policies)
    save_nat_report = AsyncMock()
    push = PushNatRulesUseCase(
        project,
        scenario.provider,
        EnsureSingleHostRangeUseCase(scenario.provider),
        InMemoryTTLStore(ttl_seconds=60, max_entries=10),
        reports_writer=ExecuteNatReportsWriter(
            lambda: SimpleNamespace(execute=save_nat_report)
        ),
    )
    batch = await push.execute((await push.prepare(scope_id)).id, {})
    assert [row.rule_name for row in batch.results] == [forward_rule.name]
    assert not batch.skipped_rules
    post.assert_awaited_once_with([main.target])
    [sent] = post.await_args.args[0]
    assert sent["service"] == [any_id]
    assert "dnat" not in sent
    for services in ([], [SdwanService(any_id, "HTTPS", SdwanServiceL4Proto.TCP, ((443, 443),), None)]):
        scenario.catalog.services[:] = services
        invalid, _ = (await project.execute(scope_id)).rules
        assert invalid.payload is None
        assert "service" in invalid.field_issues
    first, second = save_nat_report.await_args.args[0].rules
    assert first.nat_details.source_rule_id == forward_rule.id
    assert first.nat_details.nat_type == "bidir"
    assert first.migration_result == "PUSHED"
    assert second.nat_details.source_rule_id == reverse_rule.id
    assert second.nat_details.combined_into_rule_id == forward_rule.id
    assert second.migration_result == "COMBINED"


def _created_policies(payloads):
    ids = list(range(100, 100 + len(payloads)))
    return BulkPolicyCreateResponse(ids, RawHttpResponse(201, str(ids)))


@pytest.mark.asyncio
@pytest.mark.parametrize("https", [False, True], ids=["identity", "https"])
async def test_unsupported_asa_pair_is_reported_without_push_or_commit(scenario, https):
    selection = scenario.reader.execute.return_value
    forward, reverse = selection.rules
    action = NatAction.TRANSLATE if https else NatAction.NO_TRANSLATION
    pair = []
    for detail, side, port_role in (
        (forward, NatTranslationSide.DESTINATION, NatOperandRole.DST_PORT),
        (reverse, NatTranslationSide.SOURCE, NatOperandRole.SRC_PORT),
    ):
        rule = replace(
            detail.rule,
            action=action,
            reverse_of_rule_id=forward.rule.id if detail is reverse else None,
        )
        operands = []
        translations = []
        if https:
            operands = [
                make_operand(rule, NatOperandRole.PROTOCOL, protocol_number=6),
                make_operand(rule, port_role, port_from=443, port_to=443),
            ]
            translations = [
                make_translation(
                    rule, side,
                    address_mode=NatAddressMode.STATIC,
                    address_source=NatAddressSource.OBJECT,
                    port_mode=NatPortMode.PRESERVE,
                    target_object_id=uuid4(),
                )
            ]
        pair.append(replace(detail, rule=rule, operands=operands, translations=translations))
    scenario.reader.execute.return_value = replace(selection, rules=tuple(pair))
    scope_id = (await scenario.use_case.execute(scenario.command)).nat_mapping_scope_id
    project = GetNatMappingProjectionUseCase(
        scenario.repository, scenario.repository, scenario.provider
    )
    scenario.catalog.zones.append(SdwanZone(9, 9, "LAN", SdwanZoneType.LAN))
    save = AsyncMock()
    scenario.gateway.create_nat_policies = AsyncMock()
    push = PushNatRulesUseCase(
        project,
        scenario.provider,
        EnsureSingleHostRangeUseCase(scenario.provider),
        InMemoryTTLStore(ttl_seconds=60, max_entries=10),
        reports_writer=ExecuteNatReportsWriter(lambda: SimpleNamespace(execute=save)),
    )
    plan = await push.prepare(scope_id)
    assert len(plan.rules) == 2
    for row in plan.rules:
        assert row.mapping_skipped
        assert row.projection.target["endpoint"]["src_zone"]["zones"] == []
        assert "FR.NAT.02.15" in row.match.reason
        assert "Bidirectional" not in row.match.reason
        if not https:
            assert row.projection.target["snat"] == {"mode": "no_translation"}
            assert row.projection.target["dnat"] == {"mode": "no_translation"}
    batch = await push.execute(plan.id, {})
    assert batch.report_id == plan.id
    assert batch.commit_id is None
    scenario.gateway.create_nat_policies.assert_not_awaited()
    scenario.gateway.commit_csp_state.assert_not_awaited()
    assert [r.migration_result for r in save.await_args.args[0].rules] == ["SKIPPED"] * 2
    assert [r.reason for r in save.await_args.args[0].rules] == [r.match.reason for r in plan.rules]


@pytest.mark.asyncio
@pytest.mark.parametrize("https", [False, True], ids=["identity", "https"])
async def test_split_nat_pair_pushes_each_mappable_direction(scenario, https):
    raw = """object network CLIENT
 host 192.0.2.10
object network PUBLIC
 host 198.51.100.10
object network SERVER
 host 203.0.113.10
object service HTTPS_TEST
 service tcp destination eq https
nat (outside,inside) source static CLIENT CLIENT destination static PUBLIC """
    raw += "SERVER service HTTPS_TEST HTTPS_TEST" if https else "PUBLIC"
    selection = _asa_selection(raw + " no-proxy-arp\n")
    ids = tuple(item.rule.id for item in selection.rules)
    assert len(ids) == 2
    reader = CanonicalNatReader(SimpleNamespace(execute=AsyncMock(return_value=selection)))
    scenario.reader.execute.return_value = await reader.execute(
        scenario.command.canonical_snapshot_id, ids
    )
    _seed_config_one_catalog(scenario.catalog, selection.objects)
    scenario.catalog.services.append(
        SdwanService(44, "HTTPS", SdwanServiceL4Proto.TCP, ((443, 443),), None)
    )
    scope_id = (await scenario.use_case.execute(
        replace(scenario.command, canonical_nat_rule_ids=ids)
    )).nat_mapping_scope_id
    assign = AssignNatInterfaceZonesUseCase(scenario.repository, scenario.provider)
    for detail in selection.rules:
        ingress = next(o for o in detail.operands if o.role == NatOperandRole.INGRESS_INTERFACE)
        src, dst = (11, 10) if detail.rule.id == ids[0] else (10, 11)
        assignments = {ingress.id: (src,)}
        if not https or detail.rule.id == ids[1]:
            assignments[detail.rule.id] = (dst,)
        await assign.execute(AssignNatRuleZonesCommand(scope_id, detail.rule.id, assignments))
    project = GetNatMappingProjectionUseCase(
        scenario.repository, scenario.repository, scenario.provider
    )
    save = AsyncMock()
    post = scenario.gateway.create_nat_policies = AsyncMock(side_effect=_created_policies)
    push = PushNatRulesUseCase(
        project, scenario.provider, EnsureSingleHostRangeUseCase(scenario.provider),
        InMemoryTTLStore(ttl_seconds=60, max_entries=10),
        reports_writer=ExecuteNatReportsWriter(lambda: SimpleNamespace(execute=save)),
    )
    plan = await push.prepare(scope_id)
    first, second = plan.rules
    assert first.projection.ready, first.match.reason
    assert all(row.projection.combined_into_rule_id is None for row in plan.rules)
    assert second.mapping_skipped == https
    await push.execute(plan.id, {})
    sent = post.await_args.args[0]
    report = save.await_args.args[0].rules
    assert [row.nat_details.source_rule_id for row in report] == list(ids)
    assert [row.migration_result for row in report] == ["PUSHED", "SKIPPED" if https else "PUSHED"]
    if https:
        assert [row["nat_type"] for row in sent] == ["dnat"]
        assert sent[0]["service"] == [44]
        assert "Reverse" in first.projection.pair_warning
        assert "443" in report[1].reason
        assert "Reverse" in report[0].reason
    else:
        assert [row["nat_type"] for row in sent] == ["twice", "twice"]
        assert all(row["snat"] == row["dnat"] == {"mode": "no_translation"} for row in sent)
        assert sent[0]["name"] != sent[1]["name"]
        assert sent[0]["src_address"] == sent[1]["dst_address"]
        assert sent[0]["dst_address"] == sent[1]["src_address"]
        assert not any(row.projection.pair_warning for row in plan.rules)
        scope = await scenario.repository.get_scope_by_id(scope_id)
        results = await scenario.repository.list_results(scope_id=scope_id)
        for detail in selection.rules:
            single = replace(scope, source_rules=(detail,), reverse_origin_ids={ids[0]})
            [item] = build_nat_mapping_projection(single, results, scenario.catalog).rules
            assert item.ready
            assert "не выбрано" in item.pair_warning


@pytest.mark.asyncio
async def test_any_interface_is_manual_or_auto_filled_but_never_bulk_assigned(scenario):
    from app.modules.mapping.domain.nat_scope import interface_zone_targets

    selection = _asa_selection("""object network CLIENT
 subnet 192.0.2.0 255.255.255.0
object network SERVER
 subnet 198.51.100.0 255.255.255.0
nat (any,outside) source static CLIENT CLIENT destination static SERVER SERVER no-proxy-arp route-lookup
""")
    ids = tuple(item.rule.id for item in selection.rules)
    reader = CanonicalNatReader(SimpleNamespace(execute=AsyncMock(return_value=selection)))
    scenario.reader.execute.return_value = await reader.execute(
        scenario.command.canonical_snapshot_id, ids
    )
    _seed_config_one_catalog(scenario.catalog, selection.objects)
    scope_id = (await scenario.use_case.execute(
        replace(scenario.command, canonical_nat_rule_ids=ids)
    )).nat_mapping_scope_id
    assign = AssignNatInterfaceZonesUseCase(scenario.repository, scenario.provider)
    project = GetNatMappingProjectionUseCase(
        scenario.repository, scenario.repository, scenario.provider
    )
    auto = AutoSelectEntitiesWithCreateForScopeUseCase(
        scenario.repository, Mock(), Mock(), assign
    )
    command = AutoSelectEntitiesWithCreateForScopeCommand(scope_id)
    for role in (NatOperandRole.INGRESS_INTERFACE, NatOperandRole.ROUTED_EGRESS_INTERFACE):
        await assign.execute(AssignNatInterfaceZonesCommand(scope_id, role, (11,)))
    forward, reverse = (await project.execute(scope_id)).rules
    assert forward.target["endpoint"]["src_zone"]["zones"] == []
    assert reverse.target["endpoint"]["dst_zone"]["zones"] == []
    assert forward.target["endpoint"]["dst_zone"]["zones"] == [11]
    assert reverse.target["endpoint"]["src_zone"]["zones"] == [11]
    assert (await auto.execute(command)).assigned_any_sides == 2
    forward, reverse = (await project.execute(scope_id)).rules
    assert forward.ready and reverse.ready
    assert forward.target["endpoint"]["src_zone"]["zones"] == [10, 11, 12, 13]
    assert reverse.target["endpoint"]["dst_zone"]["zones"] == [10, 11, 12, 13]
    target = next(t for t in interface_zone_targets(forward.source) if t.is_any)
    await assign.execute(AssignNatRuleZonesCommand(scope_id, ids[0], {target.id: (10, 12)}))
    await assign.execute(
        AssignNatInterfaceZonesCommand(scope_id, NatOperandRole.INGRESS_INTERFACE, (13,))
    )
    assert (await auto.execute(command)).assigned_any_sides == 0
    forward, reverse = (await project.execute(scope_id)).rules
    assert forward.target["endpoint"]["src_zone"]["zones"] == [10, 12]
    assert reverse.target["endpoint"]["src_zone"]["zones"] == [13]
    assert reverse.target["endpoint"]["dst_zone"]["zones"] == [10, 11, 12, 13]


@pytest.mark.asyncio
async def test_unidirectional_twice_subnet_to_host_uses_one_dynamic_range(scenario):
    selection = _asa_selection("""object network CLIENTS
 subnet 192.0.2.0 255.255.255.128
object network NAT_HOST
 host 198.51.100.1
object network PUBLIC
 host 203.0.113.1
object network SERVER
 host 192.0.2.200
nat (inside,outside) source static CLIENTS NAT_HOST destination static PUBLIC SERVER unidirectional description To VPN
""")
    [source] = selection.rules
    ids = (source.rule.id,)
    reader = CanonicalNatReader(SimpleNamespace(execute=AsyncMock(return_value=selection)))
    scenario.reader.execute.return_value = await reader.execute(
        scenario.command.canonical_snapshot_id, ids
    )
    addresses = _seed_config_one_catalog(scenario.catalog, selection.objects)
    scope_id = (await scenario.use_case.execute(
        replace(scenario.command, canonical_nat_rule_ids=ids)
    )).nat_mapping_scope_id
    zones = AssignNatInterfaceZonesUseCase(scenario.repository, scenario.provider)
    for role in (NatOperandRole.INGRESS_INTERFACE, NatOperandRole.ROUTED_EGRESS_INTERFACE):
        await zones.execute(AssignNatInterfaceZonesCommand(scope_id, role, (10,)))
    project = GetNatMappingProjectionUseCase(
        scenario.repository, scenario.repository, scenario.provider
    )
    preview = await project.execute(scope_id)
    [item] = preview.rules
    host = IPv4Address("198.51.100.1")
    assert item.ready and item.pending_snat_host == host
    assert item.target["description"].startswith("To VPN\n")
    assert item.snat_note and item.snat_note in item.target["description"]
    assert item.source.rule.description == "To VPN"

    # Selecting only Forward from a pair must not make it unidirectional.
    paired = replace(preview.scope, reverse_origin_ids=set(ids))
    results = await scenario.repository.list_results(scope_id=scope_id)
    [blocked] = build_nat_mapping_projection(paired, results, scenario.catalog).rules
    assert not blocked.ready and blocked.snat_note is None
    assert any("RR.NAT.04" in reason for reason in blocked.limitations)

    scenario.gateway.create_addr_object.return_value = SdwanAddrObject(
        42, (), "Pool", SdwanAddrObjectType.IP_RANGE, ip_range_from=host, ip_range_to=host
    )
    post = scenario.gateway.create_nat_policies = AsyncMock(side_effect=_created_policies)
    save = AsyncMock()
    push = PushNatRulesUseCase(
        project,
        scenario.provider,
        EnsureSingleHostRangeUseCase(scenario.provider),
        InMemoryTTLStore(ttl_seconds=60, max_entries=10),
        reports_writer=ExecuteNatReportsWriter(lambda: SimpleNamespace(execute=save)),
    )
    await push.execute((await push.prepare(scope_id)).id, {})
    [sent] = post.await_args.args[0]
    assert sent["nat_type"] == "twice"
    assert sent["snat"] == {"mode": "dynamic", "translated_address": {"id": 42, "type": "ip_range"}}
    assert sent["dnat"]["mode"] == "static"
    assert sent["dnat"]["translated_address"]["id"] == addresses["192.0.2.200/32"].id
    assert item.snat_note in save.await_args.args[0].rules[0].reason
