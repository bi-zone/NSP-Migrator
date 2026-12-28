from app.modules.canonical.application.dto import (
    CanonicalInterfaceSummaryDTO,
    CanonicalObjectSummaryDTO,
    CanonicalZoneSummaryDTO,
)
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleDTO,
    CanonicalNatRuleListItemDTO,
    CanonicalNatRuleOperandDTO,
    CanonicalNatRuleOperandHydratedDTO,
    CanonicalNatRuleSetDTO,
    CanonicalNatRuleSetScopeDTO,
    CanonicalNatStageDTO,
    CanonicalNatTranslationDTO,
    CanonicalNatTranslationHydratedDTO,
)
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.canonical.nat.domain.stage import (
    CanonicalNatRuleSet,
    CanonicalNatRuleSetScope,
    CanonicalNatStage,
)


def stage_to_dto(entity: CanonicalNatStage) -> CanonicalNatStageDTO:
    return CanonicalNatStageDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        stage_key=entity.stage_key,
        position=entity.position,
        evaluation_point=entity.evaluation_point,
        packet_basis=entity.packet_basis,
        egress_basis=entity.egress_basis,
        set_selection=entity.set_selection,
        on_match=entity.on_match,
        rule_evaluation=entity.rule_evaluation,
    )


def rule_set_to_dto(entity: CanonicalNatRuleSet) -> CanonicalNatRuleSetDTO:
    return CanonicalNatRuleSetDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        stage_id=entity.stage_id,
        set_key=entity.set_key,
        selection_rank=entity.selection_rank,
    )


def scope_to_dto(entity: CanonicalNatRuleSetScope) -> CanonicalNatRuleSetScopeDTO:
    return CanonicalNatRuleSetScopeDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_set_id=entity.rule_set_id,
        side=entity.side,
        interface_id=entity.interface_id,
        zone_id=entity.zone_id,
        routing_domain_key=entity.routing_domain_key,
    )


def rule_to_dto(entity: CanonicalNatRule) -> CanonicalNatRuleDTO:
    return CanonicalNatRuleDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_set_id=entity.rule_set_id,
        rule_key=entity.rule_key,
        position=entity.position,
        name=entity.name,
        normalization_status=entity.normalization_status,
        match_mode=entity.match_mode,
        action=entity.action,
        egress_mode=entity.egress_mode,
        description=entity.description,
        enabled=entity.enabled,
        egress_override_interface_id=entity.egress_override_interface_id,
        proxy_arp_mode=entity.proxy_arp_mode,
        reverse_of_rule_id=entity.reverse_of_rule_id,
        match_side=entity.match_side,
        dns_rewrite=entity.dns_rewrite,
    )


def operand_to_dto(entity: CanonicalNatRuleOperand) -> CanonicalNatRuleOperandDTO:
    return CanonicalNatRuleOperandDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_id=entity.rule_id,
        clause_no=entity.clause_no,
        role=entity.role,
        position=entity.position,
        operator=entity.operator,
        target_object_id=entity.target_object_id,
        target_zone_id=entity.target_zone_id,
        target_interface_id=entity.target_interface_id,
        protocol_number=entity.protocol_number,
        ip_version=entity.ip_version,
        port_from=entity.port_from,
        port_to=entity.port_to,
        interface_ip_version=entity.interface_ip_version,
    )


def translation_to_dto(entity: CanonicalNatTranslation) -> CanonicalNatTranslationDTO:
    return CanonicalNatTranslationDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_id=entity.rule_id,
        side=entity.side,
        position=entity.position,
        trigger=entity.trigger,
        address_mode=entity.address_mode,
        address_source=entity.address_source,
        port_mode=entity.port_mode,
        target_object_id=entity.target_object_id,
        target_interface_id=entity.target_interface_id,
        original_address_object_id=entity.original_address_object_id,
        fixed_port=entity.fixed_port,
        port_offset=entity.port_offset,
        allocate_port_from=entity.allocate_port_from,
        allocate_port_to=entity.allocate_port_to,
        interface_ip_version=entity.interface_ip_version,
        static_mapping=entity.static_mapping,
        pat_round_robin=entity.pat_round_robin,
        pat_extended=entity.pat_extended,
        pat_flat=entity.pat_flat,
        pat_include_reserve=entity.pat_include_reserve,
        pat_block_allocation=entity.pat_block_allocation,
        pat_block_assignment=entity.pat_block_assignment,
        pat_block_size=entity.pat_block_size,
        pat_max_blocks_per_host=entity.pat_max_blocks_per_host,
    )


def rule_list_item_to_dto(
    entity: CanonicalNatRule,
    *,
    operands: list[CanonicalNatRuleOperandDTO],
    translations: list[CanonicalNatTranslationDTO],
) -> CanonicalNatRuleListItemDTO:
    return CanonicalNatRuleListItemDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_set_id=entity.rule_set_id,
        rule_key=entity.rule_key,
        position=entity.position,
        name=entity.name,
        normalization_status=entity.normalization_status,
        match_mode=entity.match_mode,
        action=entity.action,
        egress_mode=entity.egress_mode,
        description=entity.description,
        enabled=entity.enabled,
        egress_override_interface_id=entity.egress_override_interface_id,
        proxy_arp_mode=entity.proxy_arp_mode,
        reverse_of_rule_id=entity.reverse_of_rule_id,
        match_side=entity.match_side,
        dns_rewrite=entity.dns_rewrite,
        operands=operands,
        translations=translations,
    )


def operand_to_hydrated_dto(
    entity: CanonicalNatRuleOperand,
    *,
    target_object: CanonicalObjectSummaryDTO | None,
    target_zone: CanonicalZoneSummaryDTO | None,
    target_interface: CanonicalInterfaceSummaryDTO | None,
) -> CanonicalNatRuleOperandHydratedDTO:
    return CanonicalNatRuleOperandHydratedDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_id=entity.rule_id,
        clause_no=entity.clause_no,
        role=entity.role,
        position=entity.position,
        operator=entity.operator,
        target_object_id=entity.target_object_id,
        target_zone_id=entity.target_zone_id,
        target_interface_id=entity.target_interface_id,
        protocol_number=entity.protocol_number,
        ip_version=entity.ip_version,
        port_from=entity.port_from,
        port_to=entity.port_to,
        interface_ip_version=entity.interface_ip_version,
        target_object=target_object,
        target_zone=target_zone,
        target_interface=target_interface,
    )


def translation_to_hydrated_dto(
    entity: CanonicalNatTranslation,
    *,
    target_object: CanonicalObjectSummaryDTO | None,
    target_interface: CanonicalInterfaceSummaryDTO | None,
    original_address_object: CanonicalObjectSummaryDTO | None,
) -> CanonicalNatTranslationHydratedDTO:
    return CanonicalNatTranslationHydratedDTO(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_id=entity.rule_id,
        side=entity.side,
        position=entity.position,
        trigger=entity.trigger,
        address_mode=entity.address_mode,
        address_source=entity.address_source,
        port_mode=entity.port_mode,
        target_object_id=entity.target_object_id,
        target_interface_id=entity.target_interface_id,
        original_address_object_id=entity.original_address_object_id,
        fixed_port=entity.fixed_port,
        port_offset=entity.port_offset,
        allocate_port_from=entity.allocate_port_from,
        allocate_port_to=entity.allocate_port_to,
        interface_ip_version=entity.interface_ip_version,
        static_mapping=entity.static_mapping,
        pat_round_robin=entity.pat_round_robin,
        pat_extended=entity.pat_extended,
        pat_flat=entity.pat_flat,
        pat_include_reserve=entity.pat_include_reserve,
        pat_block_allocation=entity.pat_block_allocation,
        pat_block_assignment=entity.pat_block_assignment,
        pat_block_size=entity.pat_block_size,
        pat_max_blocks_per_host=entity.pat_max_blocks_per_host,
        target_object=target_object,
        target_interface=target_interface,
        original_address_object=original_address_object,
    )
