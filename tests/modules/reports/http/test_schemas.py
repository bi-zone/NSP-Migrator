from types import SimpleNamespace
from uuid import uuid4

from app.core.fastapi.querying import PaginationResponse
from app.modules.reports.domain.enums import (
    ReportRuleAction,
    ReportRuleMigrationResult,
)
from app.modules.reports.http.schemas import (
    CSPProfileHeaderResponse,
    NatReportRuleResponse,
    ReportRuleResponse,
    ReportRulesListResponse,
)


def test_csp_profile_header_response_includes_base_url() -> None:
    response = CSPProfileHeaderResponse.model_validate(
        SimpleNamespace(
            id=uuid4(),
            name="Production",
            base_url="https://sdwan.example.test",
        )
    )

    assert response.base_url == "https://sdwan.example.test"


def test_report_rule_response_includes_priority() -> None:
    response = ReportRuleResponse.model_validate(
        SimpleNamespace(
            policy_name="allow-web",
            action=ReportRuleAction.ACCEPT,
            priority=10,
            src_zone_names=("LAN",),
            dst_zone_names=("WAN",),
            src_addr_values=("10.10.0.0/24",),
            dst_addr_values=("203.0.113.10",),
            service_values=("tcp/443",),
            migration_result=ReportRuleMigrationResult.PUSHED,
            reason="Success",
        )
    )

    assert response.priority == 10


def test_nat_report_rule_exposes_position_and_translations() -> None:
    response = NatReportRuleResponse.model_validate(
        SimpleNamespace(
            policy_name="test NAT",
            priority=2,
            src_zone_names=("LAN",),
            dst_zone_names=("WAN",),
            src_addr_values=("10.10.0.0/24",),
            dst_addr_values=("203.0.113.10",),
            service_values=("tcp/443",),
            migration_result=ReportRuleMigrationResult.COMBINED,
            reason="Combined into forward rule",
            nat_details={
                "source_rule_id": uuid4(),
                "nat_type": "twice",
                "active": False,
                "placement": "local",
                "snat": {"mode": "dynamic", "address_values": ["203.0.113.40"]},
                "dnat": {"mode": "static", "ports": [8443, 8443]},
            },
        ),
    )
    payload = ReportRulesListResponse(
        rules=[response], pagination=PaginationResponse(limit=1, offset=0, total=1)
    ).model_dump(mode="json", by_alias=True)["rules"][0]
    assert payload["position"] == 2
    assert "action" not in payload
    assert "priority" not in payload
    assert payload["nat_details"]["snat"]["address_values"] == ["203.0.113.40"]
    assert payload["nat_details"]["dnat"]["ports"] == [8443, 8443]
