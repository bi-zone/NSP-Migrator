import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from ipaddress import IPv4Address
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from streamlit.testing.v1 import AppTest

from app.infrastructure.cache.ttl_store import InMemoryTTLStore
from app.infrastructure.http_requester.requester import HttpxRequester
from app.integrations.sdwan_csp_api.client import SDWANCspHttpClient
from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanAddrObjectType,
    SdwanServiceL4Proto,
    SdwanZoneType,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanAddrObject,
    SdwanFullCatalog,
    SdwanService,
    SdwanZone,
)
from app.modules.canonical.nat.domain.enums import NatProxyArpMode
from app.modules.execute.adapters.nat_reports_writer import ExecuteNatReportsWriter
from app.modules.execute.adapters.sdwan_gateway import ExecuteSDWANGateway
from app.modules.execute.application.use_cases.push_nat_rules import PushNatRulesUseCase
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.reports.domain.enums import ReportRuleMigrationResult
from app.modules.settings.csp_profiles.domain.enums import CSPApiVersion
from streamlit_app.components.execute import nat


def test_nat_execute_prepares_posts_and_retries_commit_without_reposting(monkeypatch):
    scope = SimpleNamespace(
        id=uuid4(),
        title="Test NAT",
        sdwan_target_name="Test device",
        sdwan_target_id="test-device",
        rules_priority=MappingScopeRulesPriority.LOCAL,
        csp_profile_id=uuid4(),
        vpc_id="test-vpc",
        created_at=datetime.now(UTC),
    )

    def policy(name, src_id):
        return {
            "kind": "nat",
            "name": name,
            "parent": scope.sdwan_target_id,
            "priority": "local",
            "activated": True,
            "nat_type": "snat",
            "policy_position": {"position": "tail"},
            "endpoint": {
                "endpoint_type": "zone",
                "src_zone": {"kind": "custom", "zones": [1]},
                "dst_zone": {"kind": "custom", "zones": [2]},
            },
            "src_address": [{"type": "host", "id": src_id}],
            "dst_address": [{"type": "host", "id": 20}],
            "service": [33],
            "snat": {"mode": "out_iface"},
        }

    payloads = [
        {**policy("Rejected", 10), "snat": {"mode": "dynamic"}},
        policy("Incomplete", 11),
        policy("Created", 12),
        policy("Conflict", 13),
    ]
    rules = [
        SimpleNamespace(
            source=SimpleNamespace(
                rule=SimpleNamespace(
                    name=payload["name"],
                    id=uuid4(),
                    enabled=True,
                    proxy_arp_mode=NatProxyArpMode.ENABLED
                    if payload["name"] == "Created"
                    else None,
                )
            ),
            ready=payload["name"] != "Incomplete",
            target=payload,
            pending_snat_host=IPv4Address("192.0.2.5")
            if payload["name"] == "Rejected"
            else None,
            combined_into_rule_id=None,
            snat_note=None,
            pair_warning="Частичная миграция. Готово только направление Forward."
            if payload["name"] == "Created"
            else None,
            needs_mapping=["Выберите зону назначения (LLD FR.NAT.02.16)."]
            if payload["name"] == "Incomplete"
            else [],
            limitations=[],
        )
        for payload in payloads
    ]
    catalog = SdwanFullCatalog(
        [
            SdwanZone(1, 1, "LAN", SdwanZoneType.LAN),
            SdwanZone(2, 2, "WAN", SdwanZoneType.WAN),
        ],
        [SdwanService(33, "Any", SdwanServiceL4Proto.ANY, None, None)],
        [
            SdwanAddrObject(
                i, (), str(i), SdwanAddrObjectType.HOST, host=IPv4Address(i)
            )
            for i in (10, 11, 12, 13, 20)
        ],
        [],
    )
    projection = SimpleNamespace(scope=scope, rules=rules)
    posts = []
    commit_attempts = 0

    def as_existing(payload, policy_id, order):
        return {
            **payload,
            **payload["endpoint"],
            "policy_id": policy_id,
            "parents": [scope.sdwan_target_id],
            "order": order,
            "ambiguous": False,
        }

    existing = [
        as_existing({**payloads[3], "snat": {"mode": "no_translation"}}, 5, "1/1"),
    ]

    def csp(request):
        nonlocal commit_attempts
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [{"kind": "null_policy"}, *existing],
                    "meta": {
                        "total": len(existing) + 1,
                        "prev_page": None,
                        "next_page": None,
                    },
                },
            )
        if request.url.path.endswith("/commits"):
            commit_attempts += 1
            return httpx.Response(500 if commit_attempts == 1 else 200, json=12)
        payloads = json.loads(request.content)
        posts.append(payloads)
        ids = []
        for payload in payloads:
            policy_id = 41 + len(existing)
            existing.append(as_existing(payload, policy_id, f"{len(existing) + 1}/1"))
            ids.append(policy_id)
        return httpx.Response(201, json=ids)

    @asynccontextmanager
    async def acquire(profile_id, vpc_id, *, scope_created_at):
        assert scope_created_at == scope.created_at
        assert (profile_id, vpc_id) == (scope.csp_profile_id, scope.vpc_id)
        requester = HttpxRequester()
        await requester.aclose()
        async with httpx.AsyncClient(transport=httpx.MockTransport(csp)) as raw:
            requester._client = raw
            client = SDWANCspHttpClient(
                base_url="https://csp.test",
                username="test",
                password="test",
                requester=requester,
                vpc_id=vpc_id,
                api_version=CSPApiVersion.V26_2_0,
            )
            client._token = "test-token"
            client.get_device_objects = AsyncMock(
                return_value=[SimpleNamespace(parent_dev_obj_ids=[])]
            )
            yield ExecuteSDWANGateway(client, None)

    get_projection = AsyncMock(return_value=(projection, catalog))
    save_nat_report = AsyncMock(
        side_effect=[RuntimeError("DB unavailable"), None, None, None, None]
    )
    push = PushNatRulesUseCase(
        SimpleNamespace(load_with_catalog=get_projection),
        SimpleNamespace(acquire=acquire),
        SimpleNamespace(execute=AsyncMock(side_effect=ValueError("Range rejected"))),
        InMemoryTTLStore(ttl_seconds=60, max_entries=10),
        reports_writer=ExecuteNatReportsWriter(
            lambda: SimpleNamespace(execute=save_nat_report)
        ),
    )
    monkeypatch.setattr(
        nat,
        "get_nat_mapping_scope",
        lambda: SimpleNamespace(execute=AsyncMock(return_value=scope)),
    )
    monkeypatch.setattr(nat, "get_push_nat_rules", lambda: push)
    app = AppTest.from_string(
        f"""
from uuid import UUID
from streamlit_app.session.context import get_context
from streamlit_app.views.execute_rules import render

get_context().nat_mapping_scope_id = UUID("{scope.id}")
render()
"""
    ).run()
    assert not app.exception
    assert [button.label for button in app.button] == ["Prepare execute plan"]
    assert not posts

    app.button[0].click().run()
    assert not app.exception
    assert not app.error
    notes = [
        note
        for table in app.dataframe
        if "Comment" in table.value
        for note in table.value["Comment"].dropna()
        if note
    ]
    assert any("Частичная миграция" in node.value for node in app.warning)
    assert len(notes) == 1
    assert "Proxy ARP" in notes[0] and "включён" in notes[0]
    assert app.button[1].disabled
    app.radio[0].set_value("Skip").run()
    assert not app.button[1].disabled
    assert all("Диапазон SNAT" not in table.value.columns for table in app.dataframe)

    app.button[1].click().run()
    assert not app.exception
    assert posts == [[payloads[2]]]
    assert [item.value for item in app.text_area] == ["[42]"]
    assert any("Range rejected" in item.value for item in app.error)
    assert any("Incomplete, Conflict" in item.value for item in app.warning)
    assert commit_attempts == 1
    save_nat_report.assert_not_awaited()

    next(
        button for button in app.button if button.label == "Retry Commit"
    ).click().run()
    assert not app.exception
    assert commit_attempts == 2
    assert len(posts) == 1
    assert any("Commit #12" in item.value for item in app.success)
    assert save_nat_report.await_count == 1
    next(
        button for button in app.button if button.label == "Retry saving report"
    ).click().run()
    assert not app.exception
    assert save_nat_report.await_count == 2
    first, retry = [call.args[0] for call in save_nat_report.await_args_list]
    assert first == retry
    assert retry.commit_id == 12
    assert "FR.NAT.02.16" in retry.rules[1].reason
    assert [rule.migration_result for rule in retry.rules] == [
        ReportRuleMigrationResult.FAILED,
        ReportRuleMigrationResult.SKIPPED,
        ReportRuleMigrationResult.PUSHED,
        ReportRuleMigrationResult.SKIPPED,
    ]
    assert retry.rules[3].nat_details.related_policy_id == 5
    assert any(
        "Migration report saved in Reports" in item.value for item in app.caption
    )
    assert commit_attempts == 2
    assert len(posts) == 1

    app.button[0].click().run()
    assert not app.exception
    assert any("Matched exactly rules [1]" == item.label for item in app.expander)
    assert app.radio[0].value is None
    assert len(posts) == 1

    app.radio[0].set_value("Push").run()
    existing[0]["activated"] = False
    app.button[1].click().run()
    assert not app.exception
    assert any("Mapping or CSP policies changed" in item.value for item in app.warning)
    assert len(posts) == 1

    existing[0]["activated"] = True
    app.button[0].click().run()
    assert app.radio[0].value is None
    app.radio[0].set_value("Push").run()
    app.button[1].click().run()
    assert not app.exception
    assert posts == [[payloads[2]], [payloads[3]]]
    assert commit_attempts == 3
    report = save_nat_report.await_args.args[0]
    assert [rule.migration_result for rule in report.rules] == [
        ReportRuleMigrationResult.FAILED,
        ReportRuleMigrationResult.SKIPPED,
        ReportRuleMigrationResult.MATCHED,
        ReportRuleMigrationResult.PUSHED,
    ]

    app.button[0].click().run()
    assert not app.exception
    assert not app.radio
    assert any(
        "уже есть на выбранном уровне" in issue
        for table in app.dataframe
        if "Issues" in table.value
        for issue in table.value["Issues"]
    )
    assert len(posts) == 2

    app.button[1].click().run()
    assert not app.exception
    assert len(posts) == 2
    assert any("Range rejected" in item.value for item in app.error)
    assert commit_attempts == 3
    assert save_nat_report.await_count == 4
    assert save_nat_report.await_args.args[0].commit_id is None

    rules[:] = [rules[1]]
    app.button[0].click().run()
    assert not app.exception
    assert "SKIPPED" in app.expander[0].label
    assert app.button[1].label == "Сохранить отчёт без отправки в CSP"
    app.button[1].click().run()
    assert not app.exception
    assert len(posts) == 2 and commit_attempts == 3
    assert save_nat_report.await_count == 5
    report = save_nat_report.await_args.args[0]
    assert report.commit_id is None
    [skipped] = report.rules
    assert skipped.migration_result == ReportRuleMigrationResult.SKIPPED
    assert "FR.NAT.02.16" in skipped.reason
