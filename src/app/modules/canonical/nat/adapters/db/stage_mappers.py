from app.modules.canonical.nat.adapters.db.stage_models import (
    CanonicalNatRuleSetModel,
    CanonicalNatRuleSetScopeModel,
    CanonicalNatStageModel,
)
from app.modules.canonical.nat.domain import enums
from app.modules.canonical.nat.domain.stage import (
    CanonicalNatRuleSet,
    CanonicalNatRuleSetScope,
    CanonicalNatStage,
)


def stage_to_model(entity: CanonicalNatStage) -> CanonicalNatStageModel:
    return CanonicalNatStageModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        stage_key=entity.stage_key,
        position=entity.position,
        evaluation_point=entity.evaluation_point.value,
        packet_basis=entity.packet_basis.value,
        egress_basis=entity.egress_basis.value,
        set_selection=entity.set_selection.value,
        on_match=entity.on_match.value,
        rule_evaluation=entity.rule_evaluation.value,
    )


def stage_to_entity(model: CanonicalNatStageModel) -> CanonicalNatStage:
    return CanonicalNatStage(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        stage_key=model.stage_key,
        position=model.position,
        evaluation_point=enums.NatEvaluationPoint(model.evaluation_point),
        packet_basis=enums.NatPacketBasis(model.packet_basis),
        egress_basis=enums.NatEgressBasis(model.egress_basis),
        set_selection=enums.NatSetSelection(model.set_selection),
        on_match=enums.NatOnMatch(model.on_match),
        rule_evaluation=enums.NatRuleEvaluation(model.rule_evaluation),
    )


def rule_set_to_model(entity: CanonicalNatRuleSet) -> CanonicalNatRuleSetModel:
    return CanonicalNatRuleSetModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        stage_id=entity.stage_id,
        set_key=entity.set_key,
        selection_rank=entity.selection_rank,
    )


def rule_set_to_entity(model: CanonicalNatRuleSetModel) -> CanonicalNatRuleSet:
    return CanonicalNatRuleSet(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        stage_id=model.stage_id,
        set_key=model.set_key,
        selection_rank=model.selection_rank,
    )


def rule_set_scope_to_model(
    entity: CanonicalNatRuleSetScope,
) -> CanonicalNatRuleSetScopeModel:
    return CanonicalNatRuleSetScopeModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        rule_set_id=entity.rule_set_id,
        side=entity.side.value,
        interface_id=entity.interface_id,
        zone_id=entity.zone_id,
        routing_domain_key=entity.routing_domain_key,
    )


def rule_set_scope_to_entity(
    model: CanonicalNatRuleSetScopeModel,
) -> CanonicalNatRuleSetScope:
    return CanonicalNatRuleSetScope(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        rule_set_id=model.rule_set_id,
        side=enums.NatScopeSide(model.side),
        interface_id=model.interface_id,
        zone_id=model.zone_id,
        routing_domain_key=model.routing_domain_key,
    )
