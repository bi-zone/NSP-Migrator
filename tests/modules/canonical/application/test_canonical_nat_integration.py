"""Canonical NAT persistence and versioned HTTP tests against PostgreSQL."""

from asyncio import gather
from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.fastapi.error_handlers import register_exception_handlers
from app.http.router import build_api_router
from app.modules.canonical import application as canonical
from app.modules.canonical.application.use_cases.save_canonical_snapshot import (
    SaveCanonicalSnapshotCommand,
)
from app.modules.canonical.domain import CanonicalIssue, CanonicalObject, CanonicalZone
from app.modules.canonical.domain.enums import ObjectFamily, ObjectKind
from app.modules.canonical.domain.object import CanonicalObjectMember

API_PREFIX = (
    f"/{settings.server.api_version}/{settings.server.api_slug}/canonical/snapshots"
)


def _nat_command(source_snapshot_id: UUID) -> SaveCanonicalSnapshotCommand:
    placeholder = uuid4()
    zone = CanonicalZone.create(
        canonical_snapshot_id=placeholder, zone_key="outside-zone", name="Untrusted"
    )
    outside = canonical.CanonicalInterface(
        canonical_snapshot_id=placeholder,
        interface_key="outside",
        name="outside",
        addresses=["203.0.113.7/24", "2001:db8::1/64", "2001:db8::2"],
        zone_id=zone.id,
    )
    real_server = CanonicalObject.create(
        canonical_snapshot_id=placeholder,
        object_key="jitsi-real",
        object_family=ObjectFamily.ADDR,
        object_kind=ObjectKind.HOST,
        ip_version=4,
        cidr="192.0.2.20/32",
        name="Jitsi real",
    )
    mapped_server = replace(
        real_server, id=uuid4(), object_key="jitsi-mapped", cidr="198.51.100.186/32"
    )
    vpn_group = CanonicalObject.create(
        canonical_snapshot_id=placeholder,
        object_key="vpn-group",
        object_family=ObjectFamily.ADDR,
        object_kind=ObjectKind.ADDR_GROUP,
        name="VPN group",
    )
    stage = canonical.CanonicalNatStage(
        canonical_snapshot_id=placeholder,
        stage_key="combined",
        position=1,
        evaluation_point=canonical.NatEvaluationPoint.COMBINED,
        packet_basis=canonical.NatPacketBasis.ORIGINAL,
        egress_basis=canonical.NatEgressBasis.ORIGINAL_ROUTE,
        set_selection=canonical.NatSetSelection.SINGLE,
        on_match=canonical.NatOnMatch.FINISH_NAT,
    )
    later_stage = replace(
        stage,
        id=uuid4(),
        stage_key="after-policy",
        position=2,
        evaluation_point=canonical.NatEvaluationPoint.AFTER_POLICY,
        set_selection=canonical.NatSetSelection.FIRST_MATCHING_SCOPE,
    )
    rule_set = canonical.CanonicalNatRuleSet(
        canonical_snapshot_id=placeholder,
        stage_id=stage.id,
        set_key="main",
        selection_rank=1,
    )
    later_set = replace(rule_set, id=uuid4(), stage_id=later_stage.id, set_key="later")
    last_set = replace(later_set, id=uuid4(), set_key="fallback", selection_rank=2)
    scope = canonical.CanonicalNatRuleSetScope(
        canonical_snapshot_id=placeholder,
        rule_set_id=later_set.id,
        side=canonical.NatScopeSide.INGRESS,
        zone_id=zone.id,
    )
    jitsi = canonical.CanonicalNatRule(
        canonical_snapshot_id=placeholder,
        rule_set_id=rule_set.id,
        rule_key="jitsi",
        name="Jitsi",
        position=1,
        normalization_status=canonical.NatNormalizationStatus.RESOLVED,
        match_mode=canonical.NatMatchMode.OPERANDS,
        action=canonical.NatAction.TRANSLATE,
        egress_mode=canonical.NatEgressMode.OVERRIDE,
        egress_override_interface_id=outside.id,
    )
    pat = replace(
        jitsi,
        id=uuid4(),
        rule_key="pat",
        name="Source PAT",
        position=2,
        egress_mode=canonical.NatEgressMode.ROUTED,
        egress_override_interface_id=None,
    )
    exemption = replace(
        pat,
        id=uuid4(),
        rule_set_id=last_set.id,
        rule_key="exemption",
        name="Exemption",
        position=0,
        enabled=False,
        match_mode=canonical.NatMatchMode.ALL,
        action=canonical.NatAction.NO_TRANSLATION,
        reverse_of_rule_id=jitsi.id,
    )
    identity = replace(
        exemption,
        id=uuid4(),
        rule_set_id=later_set.id,
        rule_key="identity",
        name="Identity NAT",
        match_mode=canonical.NatMatchMode.OPERANDS,
        position=5,
        reverse_of_rule_id=None,
    )
    jitsi_ingress = canonical.CanonicalNatRuleOperand(
        canonical_snapshot_id=placeholder,
        rule_id=jitsi.id,
        clause_no=1,
        role=canonical.NatOperandRole.INGRESS_INTERFACE,
        position=1,
        operator=canonical.NatOperandOperator.IN,
        target_interface_id=outside.id,
    )
    jitsi_source = replace(
        jitsi_ingress,
        id=uuid4(),
        role=canonical.NatOperandRole.SRC_OBJECT,
        target_interface_id=None,
        target_object_id=vpn_group.id,
    )
    jitsi_destination = replace(
        jitsi_source,
        id=uuid4(),
        role=canonical.NatOperandRole.DST_OBJECT,
        target_object_id=mapped_server.id,
    )
    jitsi_snat = canonical.CanonicalNatTranslation(
        canonical_snapshot_id=placeholder,
        rule_id=jitsi.id,
        side=canonical.NatTranslationSide.SOURCE,
        position=1,
        trigger=canonical.NatTranslationTrigger.ALWAYS,
        address_mode=canonical.NatAddressMode.DYNAMIC,
        address_source=canonical.NatAddressSource.INTERFACE,
        port_mode=canonical.NatPortMode.ALLOCATE,
        target_interface_id=outside.id,
        allocate_port_from=1024,
        allocate_port_to=65535,
    )
    jitsi_dnat = canonical.CanonicalNatTranslation(
        canonical_snapshot_id=placeholder,
        rule_id=jitsi.id,
        side=canonical.NatTranslationSide.DESTINATION,
        position=1,
        trigger=canonical.NatTranslationTrigger.ALWAYS,
        address_mode=canonical.NatAddressMode.STATIC,
        address_source=canonical.NatAddressSource.OBJECT,
        port_mode=canonical.NatPortMode.PRESERVE,
        target_object_id=real_server.id,
        original_address_object_id=mapped_server.id,
    )
    return SaveCanonicalSnapshotCommand(
        source_snapshot_id=source_snapshot_id,
        normalizer_code="canonical_nat_test",
        normalizer_version="1",
        zones=[zone],
        objects=[real_server, mapped_server, vpn_group],
        object_members=[
            CanonicalObjectMember.create(
                parent_object_id=vpn_group.id, child_object_id=real_server.id
            ),
        ],
        rules=[],
        operands=[],
        issues=[],
        nat=canonical.CanonicalNatGraph(
            coverage_status=canonical.NatCoverageStatus.COMPLETE,
            interfaces=[outside],
            stages=[later_stage, stage],
            rule_sets=[last_set, later_set, rule_set],
            scopes=[scope],
            rules=[exemption, identity, pat, jitsi],
            operands=[
                jitsi_ingress,
                jitsi_source,
                jitsi_destination,
                replace(
                    jitsi_ingress,
                    id=uuid4(),
                    rule_id=identity.id,
                    role=canonical.NatOperandRole.INGRESS_ZONE,
                    target_interface_id=None,
                    target_zone_id=zone.id,
                ),
                replace(jitsi_ingress, id=uuid4(), rule_id=pat.id),
                replace(jitsi_source, id=uuid4(), rule_id=pat.id),
                replace(
                    jitsi_ingress,
                    id=uuid4(),
                    rule_id=pat.id,
                    role=canonical.NatOperandRole.ROUTED_EGRESS_INTERFACE,
                ),
            ],
            translations=[
                jitsi_snat,
                jitsi_dnat,
                replace(jitsi_snat, id=uuid4(), rule_id=pat.id),
            ],
        ),
    )


@pytest.fixture
def nat_app(canonical_container):
    app = FastAPI()
    app.state.di_container = SimpleNamespace(
        canonical_module=lambda: canonical_container
    )
    register_exception_handlers(app)
    app.include_router(build_api_router())
    return app


async def _get_json(client: AsyncClient, url: str, **kwargs):
    response = await client.get(url, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_jitsi_and_source_pat_round_trip(
    nat_app,
    canonical_scenario_factory,
    canonical_container,
):
    legacy = await canonical_scenario_factory()
    command = _nat_command(legacy.source_snapshot_id)
    graph = command.nat
    assert graph is not None
    later_stage, stage = graph.stages
    _, later_set, rule_set = graph.rule_sets
    interface = graph.interfaces[0]
    _, _, _, jitsi = graph.rules

    first, second = await gather(
        canonical_container.save_canonical_snapshot_use_case().execute(command),
        canonical_container.save_canonical_snapshot_use_case().execute(command),
    )
    assert sorted([first.created, second.created]) == [False, True]
    assert first.canonical_snapshot_id == second.canonical_snapshot_id
    repeated = await canonical_container.save_canonical_snapshot_use_case().execute(
        command
    )
    assert not repeated.created
    assert repeated.canonical_snapshot_id == first.canonical_snapshot_id

    base = f"{API_PREFIX}/{first.canonical_snapshot_id}"
    legacy_base = f"{API_PREFIX}/{legacy.snapshot_id}"
    async with AsyncClient(
        transport=ASGITransport(app=nat_app), base_url="http://test"
    ) as client:
        snapshot = await _get_json(client, base)
        assert snapshot["nat_coverage_status"] == "complete"
        assert snapshot["rules_total"] == 0
        assert (await _get_json(client, legacy_base))["nat_coverage_status"] is None

        interfaces = await _get_json(client, f"{base}/interfaces")
        assert len(interfaces) == 1
        assert interfaces[0]["addresses"] == [
            "203.0.113.7/24",
            "2001:db8::1/64",
            "2001:db8::2/128",
        ]
        assert (
            await _get_json(client, f"{base}/interfaces/{interface.id}")
            == interfaces[0]
        )

        stages = await _get_json(client, f"{base}/nat/stages")
        assert [row["id"] for row in stages] == [str(stage.id), str(later_stage.id)]
        assert await _get_json(client, f"{base}/nat/stages/{stage.id}") == stages[0]
        sets = await _get_json(
            client, f"{base}/nat/rule-sets", params={"stage_id": str(later_stage.id)}
        )
        assert [row["set_key"] for row in sets] == ["later", "fallback"]
        set_detail = await _get_json(client, f"{base}/nat/rule-sets/{later_set.id}")
        assert set_detail["rule_set"] == sets[0]
        assert set_detail["scopes"][0]["zone_id"] == str(command.zones[0].id)

        page = await _get_json(client, f"{base}/nat/rules")
        rules = page["rules"]
        assert page["pagination"] == {"limit": None, "offset": 0, "total": 4}
        assert [row["rule_key"] for row in rules] == [
            "jitsi",
            "pat",
            "identity",
            "exemption",
        ]
        read_selected_ids = canonical_container.nat().get_selected_rule_ids_use_case()
        first_nat_id, last_nat_id = UUID(rules[0]["id"]), UUID(rules[3]["id"])
        selected_ids = await read_selected_ids.execute(
            first.canonical_snapshot_id,
            (last_nat_id, legacy.rules["nested"].id, first_nat_id),
        )
        assert selected_ids == (first_nat_id, last_nat_id)
        selection = (
            await canonical_container.nat()
            .get_mapping_selection_use_case()
            .execute(
                first.canonical_snapshot_id,
                (last_nat_id, legacy.rules["nested"].id, first_nat_id),
            )
        )
        assert tuple(item.rule.id for item in selection.rules) == selected_ids
        assert selection.interface_zone_hints == {interface.id: "Untrusted"}
        assert selection.reverse_origin_ids == {first_nat_id}
        selected_objects = {obj.object_key: obj for obj in selection.objects}
        assert selected_objects["jitsi-real"].parent_ids == (
            selected_objects["vpn-group"].id,
        )
        assert "jitsi-mapped" in selected_objects

        assert (
            await read_selected_ids.execute(legacy.snapshot_id, (first_nat_id,)) == ()
        )
        assert len(rules[0]["translations"]) == 2
        assert len(rules[1]["translations"]) == 1
        assert rules[3]["reverse_of_rule_id"] == str(jitsi.id)
        assert "target_object" not in rules[0]["operands"][0]
        page = await _get_json(
            client,
            f"{base}/nat/rules",
            params={
                "stage_id": str(stage.id),
                "rule_set_id": str(rule_set.id),
                "action": "translate",
                "enabled": "true",
                "normalization_status": "resolved",
                "limit": 1,
                "offset": 1,
            },
        )
        assert page == {
            "rules": [rules[1]],
            "pagination": {"limit": 1, "offset": 1, "total": 2},
        }
        page = await _get_json(client, f"{base}/nat/rules", params={"offset": 10})
        assert page["rules"] == []
        assert page["pagination"]["total"] == 4

        detail = await _get_json(client, f"{base}/nat/rules/{jitsi.id}")
        assert detail["rule"]["id"] == str(jitsi.id)
        operands = {row["role"]: row for row in detail["operands"]}
        assert operands["src_object"]["target_object"]["object_key"] == "vpn-group"
        assert operands["ingress_interface"]["target_interface"]["id"] == str(
            interface.id
        )
        translations = {row["side"]: row for row in detail["translations"]}
        assert (
            translations["destination"]["target_object"]["object_key"] == "jitsi-real"
        )
        assert (
            translations["destination"]["original_address_object"]["object_key"]
            == "jitsi-mapped"
        )
        assert translations["source"]["target_interface"]["id"] == str(interface.id)
        assert translations["source"]["allocate_port_to"] == 65535
        identity_detail = await _get_json(client, f"{base}/nat/rules/{rules[2]['id']}")
        assert identity_detail["operands"][0]["target_zone"]["name"] == "Untrusted"

        for suffix in (
            f"/interfaces/{interface.id}",
            f"/nat/stages/{stage.id}",
            f"/nat/rule-sets/{rule_set.id}",
            f"/nat/rules/{jitsi.id}",
        ):
            missing = await client.get(legacy_base + suffix)
            assert missing.status_code == 404
            assert missing.json()["code"] == "not_found"
        assert (
            await client.get(f"{API_PREFIX}/{uuid4()}/nat/stages")
        ).status_code == 404
        assert (
            await _get_json(
                client,
                f"{legacy_base}/nat/rule-sets",
                params={"stage_id": str(stage.id)},
            )
            == []
        )
        for params in (
            {"limit": 201},
            {"offset": -1},
            {"stage_id": "bad"},
            {"action": "permit"},
            {"unknown": 1},
        ):
            assert (
                await client.get(f"{base}/nat/rules", params=params)
            ).status_code == 422


def test_canonical_openapi_registers_nat_reads(nat_app):
    paths = nat_app.openapi()["paths"]
    suffixes = {
        "/interfaces",
        "/interfaces/{interface_id}",
        "/nat/stages",
        "/nat/stages/{stage_id}",
        "/nat/rule-sets",
        "/nat/rule-sets/{rule_set_id}",
        "/nat/rules",
        "/nat/rules/{rule_id}",
    }
    for suffix in suffixes:
        assert "get" in paths[f"{API_PREFIX}/{{snapshot_id}}{suffix}"]
    params = paths[f"{API_PREFIX}/{{snapshot_id}}/nat/rules"]["get"]["parameters"]
    assert {item["name"] for item in params if item["in"] == "query"} == {
        "limit",
        "offset",
        "stage_id",
        "rule_set_id",
        "action",
        "enabled",
        "normalization_status",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    ["cross-snapshot", "duplicate-position", "partial-range", "wrong-target-kind"],
)
async def test_invalid_nat_rolls_back_parent_snapshot_and_catalogs(
    failure,
    db_session,
    canonical_scenario_factory,
    canonical_container,
):
    legacy = await canonical_scenario_factory()
    command = _nat_command(legacy.source_snapshot_id)
    graph = command.nat
    assert graph is not None
    operand = graph.operands[0]
    if failure == "cross-snapshot":
        graph.operands[0] = replace(
            operand,
            role=canonical.NatOperandRole.SRC_OBJECT,
            target_interface_id=None,
            target_object_id=legacy.objects["payroll_host"].id,
            position=2,
        )
        error = "fk_nat_rule_operand_target_object_id"
    elif failure == "duplicate-position":
        graph.rules[2] = replace(graph.rules[2], position=graph.rules[3].position)
        error = "uq_nat_rule_position"
    elif failure == "wrong-target-kind":
        graph.operands[0] = replace(operand, role=canonical.NatOperandRole.SRC_PORT)
        error = "ck_nat_rule_operand_role_target"
    else:
        graph.operands[0] = replace(
            operand,
            role=canonical.NatOperandRole.SRC_PORT,
            target_interface_id=None,
            port_from=443,
        )
        error = "ck_nat_rule_operand_port_range"

    with pytest.raises(IntegrityError, match=error):
        await canonical_container.save_canonical_snapshot_use_case().execute(command)
    queries = (
        (
            "SELECT id FROM canonical_snapshot WHERE normalizer_code = :value",
            command.normalizer_code,
        ),
        (
            "SELECT id FROM canonical_interface WHERE id = :value",
            graph.interfaces[0].id,
        ),
        ("SELECT id FROM canonical_zone WHERE id = :value", command.zones[0].id),
        ("SELECT id FROM canonical_object WHERE id = :value", command.objects[0].id),
        ("SELECT id FROM canonical_nat_stage WHERE id = :value", graph.stages[0].id),
    )
    for query, value in queries:
        assert await db_session.scalar(text(query), {"value": value}) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("coverage_status", list(canonical.NatCoverageStatus))
async def test_empty_nat_returns_coverage_and_issues(
    coverage_status,
    nat_app,
    canonical_scenario_factory,
    canonical_container,
):
    legacy = await canonical_scenario_factory()
    command = _nat_command(legacy.source_snapshot_id)
    graph = command.nat
    assert graph is not None
    if coverage_status == canonical.NatCoverageStatus.COMPLETE:
        command.nat = canonical.CanonicalNatGraph(
            coverage_status=coverage_status,
            stages=[graph.stages[1]],
            rule_sets=[graph.rule_sets[2]],
        )
    else:
        command.nat = canonical.CanonicalNatGraph(coverage_status=coverage_status)
        command.issues.append(
            CanonicalIssue.create(
                canonical_snapshot_id=uuid4(),
                entity_type="nat_import",
                issue_code="NAT_TEST_COVERAGE",
                message="NAT analysis is limited",
            )
        )
    saved = await canonical_container.save_canonical_snapshot_use_case().execute(
        command
    )
    base = f"{API_PREFIX}/{saved.canonical_snapshot_id}"
    async with AsyncClient(
        transport=ASGITransport(app=nat_app), base_url="http://test"
    ) as client:
        assert (await _get_json(client, base))[
            "nat_coverage_status"
        ] == coverage_status.value
        assert (await _get_json(client, f"{base}/nat/rules"))["pagination"][
            "total"
        ] == 0
        issues = await _get_json(client, f"{base}/issues")
        assert len(issues) == len(command.issues)
        if issues:
            assert issues[0]["entity_type"] == "nat_import"
