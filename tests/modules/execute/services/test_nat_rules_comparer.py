from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network

import pytest

from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanAddrObjectType as AddressType,
)
from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanServiceL4Proto,
    SdwanZoneType,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanAddrObject,
    SdwanFullCatalog,
    SdwanService,
    SdwanZone,
)
from app.integrations.sdwan_csp_api.schemas import NatPolicyResponse
from app.modules.execute.domain.enums import RuleMatchStatus
from app.modules.execute.services.nat_rules_comparer import NatRulesComparer


def ref(id_, type_="host"):
    return {"id": id_, "type": type_}


def zones(*ids):
    return {"kind": "custom", "zones": list(ids)}


@pytest.fixture
def catalog():
    return SdwanFullCatalog(
        zones=[
            SdwanZone(9, 900, "LAN", SdwanZoneType.LAN),
            SdwanZone(10, 1000, "WAN", SdwanZoneType.WAN),
            SdwanZone(11, 1100, "WAN", SdwanZoneType.WAN),
        ],
        services=[
            SdwanService(33, "Any", SdwanServiceL4Proto.ANY, None, None),
            SdwanService(34, "TCP/80", SdwanServiceL4Proto.TCP, ((80, 80),), None),
            SdwanService(35, "TCP/75–85", SdwanServiceL4Proto.TCP, ((75, 85),), None),
            SdwanService(36, "TCP/85–90", SdwanServiceL4Proto.TCP, ((85, 90),), None),
        ],
        addr_objs=[
            SdwanAddrObject(6, (), "Any", AddressType.ADDR_GROUP, addr_group=6),
            SdwanAddrObject(
                100, (6,), "IPv4", AddressType.PREFIX, prefix=IPv4Network("0.0.0.0/0")
            ),
            *(
                SdwanAddrObject(
                    id_, (), value, AddressType.HOST, host=IPv4Address(value)
                )
                for id_, value in (
                    (30, "10.39.220.13"),
                    (31, "10.39.220.14"),
                    (32, "10.39.8.118"),
                    (33, "100.117.1.13"),
                    (34, "100.117.1.14"),
                    (35, "100.117.0.118"),
                    (36, "100.117.0.91"),
                    (37, "178.170.197.91"),
                    (39, "10.39.220.13"),
                )
            ),
            *(
                SdwanAddrObject(
                    id_, (), value, AddressType.PREFIX, prefix=IPv4Network(value)
                )
                for id_, value in (
                    (24, "172.31.64.0/21"),
                    (25, "172.31.128.0/21"),
                    (38, "10.0.0.0/8"),
                    (54, "100.117.1.0/24"),
                    (55, "10.39.220.0/24"),
                    (56, "10.39.221.0/24"),
                )
            ),
            SdwanAddrObject(
                53,
                (),
                "318 range",
                AddressType.IP_RANGE,
                ip_range_from=IPv4Address("100.117.0.91"),
                ip_range_to=IPv4Address("100.117.0.91"),
            ),
        ],
        networks=[],
    )


def planned(**fields):
    return {
        "name": "Planned",
        "parent": "device",
        "priority": "local",
        "activated": True,
        "nat_type": "twice",
        "endpoint": {
            "endpoint_type": "zone",
            "src_zone": zones(9),
            "dst_zone": zones(10),
        },
        "src_address": [ref(24, "prefix"), ref(25, "prefix")],
        "dst_address": [ref(33)],
        "service": [33],
        "snat": {"mode": "out_iface"},
        "dnat": {"mode": "static", "translated_address": ref(30)},
        **fields,
    }


def existing(
    draft, policy_id, order, *, parents=("global", "group", "device"), **fields
):
    return NatPolicyResponse.model_validate(
        {
            **draft,
            **draft["endpoint"],
            "kind": "nat",
            "policy_id": policy_id,
            "parents": list(parents),
            "order": order,
            "ambiguous": False,
            **fields,
        }
    )


def compare(catalog, policies, draft, pending=None):
    return NatRulesComparer(catalog, ["global", "group", "device"], policies).compare(
        draft, pending
    )


def test_csp_twice_policies_315_through_318_are_exact(catalog):
    drafts = [
        planned(),
        planned(
            dst_address=[ref(34)],
            dnat={"mode": "static", "translated_address": ref(31)},
        ),
        planned(
            dst_address=[ref(35)],
            dnat={"mode": "static", "translated_address": ref(32)},
        ),
        planned(
            src_address=[ref(38, "prefix")],
            dst_address=[ref(36)],
            snat={"mode": "dynamic", "translated_address": ref(53, "ip_range")},
            dnat={"mode": "static", "translated_address": ref(37)},
        ),
    ]
    policies = [
        existing(draft, 48 + position, f"{position}/1")
        for position, draft in enumerate(drafts, 1)
    ]
    policies[0].snat["translated_port"] = None
    policies[0].dnat["translated_port"] = None
    policies[0].dnat["translated_address"]["id"] = 39
    policies.append(
        existing(
            planned(
                nat_type="snat",
                src_address=[ref(6, "addr_group")],
                dst_address=[ref(6, "addr_group")],
                dnat=None,
            ),
            20,
            "1/1",
            parents=("global",),
            priority="post",
        )
    )
    for position, draft in enumerate(drafts, 1):
        match = compare(catalog, list(reversed(policies)), draft)
        assert match.status == RuleMatchStatus.EXACT_MATCH
        assert match.policy.policy_id == 48 + position

    pending_draft = deepcopy(drafts[3])
    del pending_draft["snat"]["translated_address"]
    match = compare(catalog, policies, pending_draft, IPv4Address("100.117.0.91"))
    assert match.status == RuleMatchStatus.EXACT_MATCH


def test_coverage_uses_static_offset_and_expanded_address_services(catalog):
    draft = planned(service=[34])
    broad = planned(
        src_address=[ref(6, "addr_group")],
        dst_address=[ref(54, "prefix")],
        dnat={"mode": "static", "translated_address": ref(55, "prefix")},
        service=[35],
    )
    policy = existing(broad, 1, "1/1")
    match = compare(catalog, [policy], draft)
    assert match.status == RuleMatchStatus.COVERED_MATCH
    assert {detail.field.value for detail in match.coverage} == {
        "SRC_ADDR_OBJECTS",
        "DST_ADDR_OBJECTS",
        "SERVICES",
    }

    policy.dnat["translated_address"] = ref(56, "prefix")
    match = compare(catalog, [policy], draft)
    assert match.conflict and match.policy.policy_id == 1


def test_conflict_at_applicable_priority_requires_decision_and_avoids_duplicate(
    catalog,
):
    draft = planned(nat_type="snat", dnat=None, service=[35])
    conflicting = planned(
        nat_type="snat",
        dnat=None,
        service=[36],
        snat={"mode": "out_iface", "translated_port": {"from": 5800, "to": 6000}},
    )
    earlier = existing(conflicting, 2, "1/1", parents=("global",), priority="pre")
    later = earlier.model_copy(update={"priority": "post"})
    assert compare(catalog, [later], draft).status == RuleMatchStatus.NEW

    match = compare(catalog, [earlier], draft)
    assert match.status == RuleMatchStatus.MATCH_ERROR and match.conflict

    created = existing(draft, 3, "1/1")
    match = compare(catalog, [created, earlier], draft)
    assert match.status == RuleMatchStatus.MATCH_ERROR and not match.conflict
    assert "уже есть на выбранном уровне" in match.reason

    earlier.activated = False
    assert compare(catalog, [earlier], draft).status == RuleMatchStatus.NEW


def test_fraction_order_beats_lexical_order(catalog):
    draft = planned()
    exact = existing(draft, 1, "2/1")
    conflicting = existing(
        planned(dnat={"mode": "static", "translated_address": ref(31)}), 2, "10/1"
    )
    assert (
        compare(catalog, [conflicting, exact], draft).status
        == RuleMatchStatus.EXACT_MATCH
    )
    conflicting.order = "3/2"
    assert compare(catalog, [exact, conflicting], draft).policy.policy_id == 2


def test_uninterpretable_policy_before_tail_cannot_justify_new(catalog):
    draft = planned()
    unknown = existing(draft, 2, "1/1", nat_type="unrecognized")
    match = compare(catalog, [unknown], draft)
    assert match.status == RuleMatchStatus.MATCH_ERROR and not match.conflict
    assert match.policy.policy_id == 2


def test_bidirectional_reverse_is_compared_with_standalone_dnat(catalog):
    draft = planned(
        nat_type="bidir",
        src_address=[ref(33)],
        dst_address=[ref(36)],
        service=[],
        snat={"mode": "static", "translated_address": ref(30)},
        dnat={"mode": "static", "translated_address": ref(33)},
    )
    reverse = planned(
        nat_type="dnat",
        endpoint={"src_zone": zones(10), "dst_zone": zones()},
        src_address=[ref(36)],
        dst_address=[ref(30)],
        snat=None,
        dnat={"mode": "static", "translated_address": ref(31)},
    )
    policy = existing(reverse, 1, "1/1")
    pair = existing(draft, 2, "2/1")
    del draft["dnat"]
    assert compare(catalog, [pair], draft).status == RuleMatchStatus.EXACT_MATCH
    match = compare(catalog, [pair, policy], draft)
    assert match.policy.policy_id == 1
    assert not match.conflict  # Reposting an existing, shadowed policy cannot help.
    assert compare(catalog, [policy], draft).conflict


def test_group_post_is_evaluated_before_global_post(catalog):
    draft = planned(nat_type="snat", dnat=None, priority="post", parent="group")
    group = existing(draft, 1, "3/1", parents=("global", "group"))
    different = planned(
        nat_type="snat",
        dnat=None,
        snat={"mode": "no_translation"},
    )
    global_post = existing(different, 2, "1/1", parents=("global",), priority="post")
    assert compare(catalog, [global_post, group], draft).policy.policy_id == 1

    global_pre = global_post.model_copy(update={"priority": "pre"})
    match = compare(catalog, [group, global_pre], draft)
    assert match.policy.policy_id == 2
    assert match.status == RuleMatchStatus.MATCH_ERROR


def test_later_inherited_match_does_not_cover_group_with_unseen_descendants(catalog):
    draft = planned(nat_type="snat", dnat=None, priority="pre", parent="group")
    root_post = existing(draft, 1, "1/1", parents=("global",), priority="post")
    assert compare(catalog, [root_post], draft).status == RuleMatchStatus.NEW
