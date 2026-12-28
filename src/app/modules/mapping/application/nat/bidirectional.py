from uuid import UUID

from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatAddressMode,
    NatAddressSource,
    NatNormalizationStatus,
    NatOperandOperator,
    NatOperandRole,
    NatPortMode,
    NatTranslationSide,
    NatTranslationTrigger,
)

_SERVICE_ROLES = {
    NatOperandRole.SERVICE,
    NatOperandRole.PROTOCOL,
    NatOperandRole.SRC_PORT,
    NatOperandRole.DST_PORT,
}


def can_combine_bidirectional(
    forward: CanonicalNatRuleDetailDTO, reverse: CanonicalNatRuleDetailDTO
) -> bool:
    """Only a linked, mirrored static pair with unrestricted service fits CSP bidir."""
    if (
        forward.rule.rule_set_id != reverse.rule.rule_set_id
        or reverse.rule.reverse_of_rule_id != forward.rule.id
    ):
        return False
    if any(
        row.role in _SERVICE_ROLES
        for detail in (forward, reverse)
        for row in detail.operands
    ):
        return False
    return _mirrors_static_rule(forward, reverse)


def _mirrors_static_rule(
    forward: CanonicalNatRuleDetailDTO, reverse: CanonicalNatRuleDetailDTO
) -> bool:
    for detail in (forward, reverse):
        rule = detail.rule
        if (
            rule.action != NatAction.TRANSLATE
            or rule.normalization_status != NatNormalizationStatus.RESOLVED
            or rule.dns_rewrite
            or len({row.clause_no for row in detail.operands}) > 1
            or any(row.operator != NatOperandOperator.IN for row in detail.operands)
        ):
            return False
    if len(forward.translations) != 1 or len(reverse.translations) != 1:
        return False
    snat, dnat = forward.translations[0], reverse.translations[0]
    if (
        snat.side != NatTranslationSide.SOURCE
        or dnat.side != NatTranslationSide.DESTINATION
    ):
        return False
    if not all(
        row.address_mode == NatAddressMode.STATIC
        and row.address_source == NatAddressSource.OBJECT
        and row.port_mode == NatPortMode.PRESERVE
        and row.trigger == NatTranslationTrigger.ALWAYS
        and row.target_object_id is not None
        for row in (snat, dnat)
    ):
        return False
    if (
        snat.original_address_object_id != dnat.target_object_id
        or dnat.original_address_object_id != snat.target_object_id
        or forward.rule.enabled != reverse.rule.enabled
    ):
        return False
    return (
        _object_ids(forward, NatOperandRole.SRC_OBJECT) == {dnat.target_object_id}
        and _object_ids(reverse, NatOperandRole.DST_OBJECT) == {snat.target_object_id}
        and _object_ids(forward, NatOperandRole.DST_OBJECT)
        == _object_ids(reverse, NatOperandRole.SRC_OBJECT)
        and _endpoint_ids(forward, ingress=True)
        == _endpoint_ids(reverse, ingress=False)
        and _endpoint_ids(forward, ingress=False)
        == _endpoint_ids(reverse, ingress=True)
    )


def _object_ids(
    detail: CanonicalNatRuleDetailDTO, role: NatOperandRole
) -> set[UUID | None]:
    return {
        row.target_object_id
        for row in detail.operands
        if row.role == role and row.operator == NatOperandOperator.IN
    }


def _endpoint_ids(detail: CanonicalNatRuleDetailDTO, *, ingress: bool) -> set[UUID]:
    roles = (
        (NatOperandRole.INGRESS_INTERFACE, NatOperandRole.INGRESS_ZONE)
        if ingress
        else (NatOperandRole.ROUTED_EGRESS_INTERFACE, NatOperandRole.ROUTED_EGRESS_ZONE)
    )
    values = {
        value
        for row in detail.operands
        if row.role in roles and row.operator == NatOperandOperator.IN
        if (value := row.target_interface_id or row.target_zone_id) is not None
    }
    if not ingress and detail.rule.egress_override_interface_id is not None:
        values.add(detail.rule.egress_override_interface_id)
    return values
