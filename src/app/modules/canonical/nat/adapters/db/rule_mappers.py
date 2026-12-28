from app.modules.canonical.nat.adapters.db.rule_models import (
    CanonicalNatRuleModel,
    CanonicalNatRuleOperandModel,
    CanonicalNatTranslationModel,
)
from app.modules.canonical.nat.domain import enums
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)


def rule_to_model(entity: CanonicalNatRule) -> CanonicalNatRuleModel:
    return CanonicalNatRuleModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_set_id=entity.rule_set_id,
        rule_key=entity.rule_key,
        position=entity.position,
        name=entity.name,
        normalization_status=entity.normalization_status.value,
        match_mode=entity.match_mode.value,
        action=entity.action.value,
        egress_mode=entity.egress_mode.value,
        description=entity.description,
        enabled=entity.enabled,
        egress_override_interface_id=entity.egress_override_interface_id,
        proxy_arp_mode=entity.proxy_arp_mode.value
        if entity.proxy_arp_mode is not None
        else None,
        reverse_of_rule_id=entity.reverse_of_rule_id,
        match_side=entity.match_side.value if entity.match_side is not None else None,
        dns_rewrite=entity.dns_rewrite,
    )


def rule_to_entity(model: CanonicalNatRuleModel) -> CanonicalNatRule:
    return CanonicalNatRule(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        rule_set_id=model.rule_set_id,
        rule_key=model.rule_key,
        position=model.position,
        name=model.name,
        normalization_status=enums.NatNormalizationStatus(model.normalization_status),
        match_mode=enums.NatMatchMode(model.match_mode),
        action=enums.NatAction(model.action),
        egress_mode=enums.NatEgressMode(model.egress_mode),
        description=model.description,
        enabled=model.enabled,
        egress_override_interface_id=model.egress_override_interface_id,
        proxy_arp_mode=enums.NatProxyArpMode(model.proxy_arp_mode)
        if model.proxy_arp_mode is not None
        else None,
        reverse_of_rule_id=model.reverse_of_rule_id,
        match_side=enums.NatTranslationSide(model.match_side)
        if model.match_side is not None
        else None,
        dns_rewrite=model.dns_rewrite,
    )


def rule_operand_to_model(
    entity: CanonicalNatRuleOperand,
) -> CanonicalNatRuleOperandModel:
    return CanonicalNatRuleOperandModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_id=entity.rule_id,
        clause_no=entity.clause_no,
        role=entity.role.value,
        position=entity.position,
        operator=entity.operator.value,
        target_object_id=entity.target_object_id,
        target_zone_id=entity.target_zone_id,
        target_interface_id=entity.target_interface_id,
        protocol_number=entity.protocol_number,
        ip_version=entity.ip_version,
        port_from=entity.port_from,
        port_to=entity.port_to,
        interface_ip_version=entity.interface_ip_version,
    )


def rule_operand_to_entity(
    model: CanonicalNatRuleOperandModel,
) -> CanonicalNatRuleOperand:
    return CanonicalNatRuleOperand(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        rule_id=model.rule_id,
        clause_no=model.clause_no,
        role=enums.NatOperandRole(model.role),
        position=model.position,
        operator=enums.NatOperandOperator(model.operator),
        target_object_id=model.target_object_id,
        target_zone_id=model.target_zone_id,
        target_interface_id=model.target_interface_id,
        protocol_number=model.protocol_number,
        ip_version=model.ip_version,
        port_from=model.port_from,
        port_to=model.port_to,
        interface_ip_version=model.interface_ip_version,
    )


def translation_to_model(
    entity: CanonicalNatTranslation,
) -> CanonicalNatTranslationModel:
    return CanonicalNatTranslationModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_id=entity.rule_id,
        side=entity.side.value,
        position=entity.position,
        trigger=entity.trigger.value,
        address_mode=entity.address_mode.value,
        address_source=entity.address_source.value,
        port_mode=entity.port_mode.value,
        target_object_id=entity.target_object_id,
        target_interface_id=entity.target_interface_id,
        original_address_object_id=entity.original_address_object_id,
        fixed_port=entity.fixed_port,
        port_offset=entity.port_offset,
        allocate_port_from=entity.allocate_port_from,
        allocate_port_to=entity.allocate_port_to,
        interface_ip_version=entity.interface_ip_version,
        static_mapping=entity.static_mapping.value
        if entity.static_mapping is not None
        else None,
        pat_round_robin=entity.pat_round_robin,
        pat_extended=entity.pat_extended,
        pat_flat=entity.pat_flat,
        pat_include_reserve=entity.pat_include_reserve,
        pat_block_allocation=entity.pat_block_allocation,
        pat_block_assignment=entity.pat_block_assignment.value
        if entity.pat_block_assignment is not None
        else None,
        pat_block_size=entity.pat_block_size,
        pat_max_blocks_per_host=entity.pat_max_blocks_per_host,
    )


def translation_to_entity(
    model: CanonicalNatTranslationModel,
) -> CanonicalNatTranslation:
    return CanonicalNatTranslation(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        rule_id=model.rule_id,
        side=enums.NatTranslationSide(model.side),
        position=model.position,
        trigger=enums.NatTranslationTrigger(model.trigger),
        address_mode=enums.NatAddressMode(model.address_mode),
        address_source=enums.NatAddressSource(model.address_source),
        port_mode=enums.NatPortMode(model.port_mode),
        target_object_id=model.target_object_id,
        target_interface_id=model.target_interface_id,
        original_address_object_id=model.original_address_object_id,
        fixed_port=model.fixed_port,
        port_offset=model.port_offset,
        allocate_port_from=model.allocate_port_from,
        allocate_port_to=model.allocate_port_to,
        interface_ip_version=model.interface_ip_version,
        static_mapping=enums.NatStaticMapping(model.static_mapping)
        if model.static_mapping is not None
        else None,
        pat_round_robin=model.pat_round_robin,
        pat_extended=model.pat_extended,
        pat_flat=model.pat_flat,
        pat_include_reserve=model.pat_include_reserve,
        pat_block_allocation=model.pat_block_allocation,
        pat_block_assignment=enums.NatPatBlockAssignment(model.pat_block_assignment)
        if model.pat_block_assignment is not None
        else None,
        pat_block_size=model.pat_block_size,
        pat_max_blocks_per_host=model.pat_max_blocks_per_host,
    )
