from pathlib import Path

import pytest

from app.core.errors import ConflictError
from app.integrations.sdwan_csp_api.schemas import AddrObjectResponse, ServiceResponse
from app.modules.canonical.nat.domain.enums import NatOperandRole
from app.modules.execute.domain.enums import RuleMatchStatus
from app.modules.execute.domain.exceptions import ExecuteModuleConflictError
from app.modules.mapping.application.nat.edit_ports import SetNatRulePatPorts
from app.modules.mapping.application.nat.scope import CreateNatMappingScopeCommand
from app.modules.mapping.application.nat.zones import AssignNatInterfaceZonesCommand
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.mapping.domain.exceptions import MappingModuleDomainValidationError
from app.modules.reports.application.use_cases.get_report_rules import (
    GetReportRulesQuery,
)
from app.modules.reports.domain.enums import ReportRuleMigrationResult
from app.modules.settings.csp_profiles.application.create_profile import (
    CreateProfileCommand,
)
from app.modules.settings.csp_profiles.application.dto import CertificateBundleDTO
from app.modules.settings.csp_profiles.application.update_profile import (
    UpdateProfileCommand,
)
from app.modules.settings.csp_profiles.domain.enums import (
    CertificateBundleFormat,
    CSPApiVersion,
)
from app.modules.trace.application.dto import GetTraceForCanonicalSnapshotQuery
from app.modules.trace.domain.enums import TraceCanonicalKind
from tests.modules.end_to_end.flow_1.test_cisco_asa_nat_import import _upload

_SAMPLE = Path(__file__).parent / "fixtures" / "cisco_asa_nat_migration.cfg"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario",
    ["success", "retry_commit", "retry_report", "ambiguous", "stale", "legacy"],
)
async def test_nat_migration_preserves_policy_order_and_saves_report(
    backend_container, combined_client_pem, sdwan_state, scenario
):
    for object_id, name, data in (
        (300, "Any IPv4", {"type": "prefix", "prefix": "0.0.0.0/0"}),
        (301, "Edge source", {"type": "host", "host": "10.0.0.50"}),
        (302, "Outbound pool", {"type": "host", "host": "198.51.100.90"}),
        (303, "Public server", {"type": "host", "host": "198.51.100.40"}),
        (304, "Real server", {"type": "host", "host": "10.0.0.81"}),
    ):
        sdwan_state.address_objects.append(
            AddrObjectResponse.model_validate(
                {
                    **sdwan_state.address_objects[0].model_dump(),
                    "id": object_id,
                    "name": name,
                    "data": {**data, "raw": False},
                }
            )
        )
    sdwan_state.services.append(ServiceResponse(id=20, name="Any", l4_proto="any"))
    profiles = backend_container.settings_module().csp_profiles()
    profile = await profiles.create_profile_use_case().execute(
        CreateProfileCommand(
            name="NAT workflow",
            base_url="https://nat.flow-1.test",
            username="operator",
            password="test",
            api_version=(
                CSPApiVersion.V1_7_6 if scenario == "legacy" else CSPApiVersion.V26_2_0
            ),
            certificate_bundle=CertificateBundleDTO(
                data=combined_client_pem.encode(),
                format=CertificateBundleFormat.PEM,
                passphrase=None,
            ),
        )
    )
    imported = (
        await backend_container.cisco_asa_module()
        .run_cisco_mapping_use_case()
        .execute(await _upload(backend_container, _SAMPLE))
    )
    snapshot = imported.canonical_snapshot_id
    trace = (
        await backend_container.trace_module()
        .get_trace_for_canonical_snapshot_use_case()
        .execute(
            GetTraceForCanonicalSnapshotQuery(
                snapshot, canonical_kind=TraceCanonicalKind.NAT_RULE
            )
        )
    )
    rule_ids = tuple(dict.fromkeys(row.canonical_id for row in trace))
    assert len(rule_ids) == 3
    selection = (
        await backend_container.canonical_module()
        .nat.get_mapping_selection_use_case()
        .execute(snapshot, rule_ids)
    )
    ordered = tuple(detail.rule.id for detail in selection.rules)
    mapping = backend_container.mapping_module()
    scope_command = CreateNatMappingScopeCommand(
        canonical_snapshot_id=snapshot,
        canonical_nat_rule_ids=ordered[::-1],
        csp_profile_id=profile.id,
        vpc_id="vpc-flow-1",
        sdwan_target_id="device-flow-1",
        mapping_scope_title="NAT workflow",
        rules_priority=MappingScopeRulesPriority.LOCAL,
    )
    if scenario == "legacy":
        with pytest.raises(MappingModuleDomainValidationError, match="26.2.0"):
            await mapping.create_nat_mapping_scope_use_case().execute(scope_command)
        assert sdwan_state.nat_policies == []
        return

    scope = await mapping.create_nat_mapping_scope_use_case().execute(scope_command)
    scope_id = scope.nat_mapping_scope_id
    zones = mapping.assign_nat_interface_zones_use_case()
    await zones.execute(
        AssignNatInterfaceZonesCommand(scope_id, NatOperandRole.INGRESS_INTERFACE, (2,))
    )
    await zones.execute(
        AssignNatInterfaceZonesCommand(
            scope_id, NatOperandRole.ROUTED_EGRESS_INTERFACE, (1,)
        )
    )
    await mapping.edit_nat_rule_mapping_use_case().execute(
        SetNatRulePatPorts(scope_id, ordered[0], "5700-5800")
    )
    push = backend_container.execute_module().push_nat_rules_use_case()
    plan = await push.prepare(scope_id)
    assert [rule.match.status for rule in plan.rules] == [RuleMatchStatus.NEW] * 3
    assert sdwan_state.nat_policies == []
    assert len(sdwan_state.address_objects) == 11
    if scenario == "stale":
        await profiles.update_profile_use_case().execute(
            UpdateProfileCommand(profile_id=profile.id, name="Edited NAT profile")
        )
        with pytest.raises(ConflictError, match="profile changed"):
            await push.execute(plan.id, {})
        assert not sdwan_state.nat_policies and not sdwan_state.commits
        return

    sdwan_state.lose_nat_bulk_response = scenario == "ambiguous"
    sdwan_state.reject_next_commit = scenario == "retry_commit"
    sdwan_state.reject_next_report_lookup = scenario == "retry_report"
    batch = await push.execute(plan.id, {})
    if scenario == "ambiguous":
        assert all("not confirmed" in (result.error or "") for result in batch.results)
        assert len(sdwan_state.nat_policies) == 1
        assert not sdwan_state.commits and batch.report_id is None
        with pytest.raises(ExecuteModuleConflictError, match="already pushed"):
            await push.execute(plan.id, {})
        return
    if scenario == "retry_commit":
        assert batch.commit_error is not None
        assert batch.report_id is None
        batch = await push.retry_commit(plan.id)
    if scenario == "retry_report":
        assert batch.commit_id is not None
        assert batch.report_id is None
        batch = await push.retry_save_report(plan.id)
    assert [result.rule_id for result in batch.results] == list(ordered)
    assert all(result.succeeded for result in batch.results)
    assert batch.commit_id == 1
    assert batch.report_id == plan.id
    assert [item.src_address[0].id for item in sdwan_state.nat_policies] == [
        100,
        105,
        301,
    ]
    assert sdwan_state.nat_policies[0].snat == {
        "mode": "out_iface",
        "translated_port": {"from": 5700, "to": 5800},
    }
    reports = (
        await backend_container.reports_module()
        .get_report_rules_use_case()
        .execute(GetReportRulesQuery(report_id=plan.id))
    )
    assert [rule.migration_result for rule in reports.rules] == [
        ReportRuleMigrationResult.PUSHED,
        ReportRuleMigrationResult.PUSHED,
        ReportRuleMigrationResult.PUSHED,
    ]
    with pytest.raises(ExecuteModuleConflictError, match="already pushed"):
        await push.execute(plan.id, {})
    assert len(sdwan_state.nat_policies) == 3
    assert len(sdwan_state.commits) == 1

    refreshed = await push.prepare(scope_id)
    assert [rule.match.status for rule in refreshed.rules] == [
        RuleMatchStatus.EXACT_MATCH
    ] * 3
