from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rule import (
    GetCanonicalNatRuleQuery,
    GetCanonicalNatRuleUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rules import (
    GetCanonicalNatRulesUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_rule_set_catalog import (
    GetCanonicalNatRuleSetQuery,
    GetCanonicalNatRuleSetsQuery,
    GetCanonicalNatRuleSetsUseCase,
    GetCanonicalNatRuleSetUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_stage_catalog import (
    GetCanonicalNatStageQuery,
    GetCanonicalNatStagesQuery,
    GetCanonicalNatStagesUseCase,
    GetCanonicalNatStageUseCase,
)
from app.modules.canonical.nat.di.dependencies import (
    get_rule_set_use_case,
    get_rule_sets_use_case,
    get_rule_use_case,
    get_rules_use_case,
    get_stage_use_case,
    get_stages_use_case,
)
from app.modules.canonical.nat.http.query_params import SnapshotNatRulesQueryParams
from app.modules.canonical.nat.http.schemas import (
    CanonicalNatRuleDetailResponse,
    CanonicalNatRuleSetDetailResponse,
    CanonicalNatRuleSetResponse,
    CanonicalNatRulesResponse,
    CanonicalNatStageResponse,
)

router = APIRouter(prefix="/snapshots/{snapshot_id}/nat")


@router.get("/stages", summary="List snapshot NAT stages")
async def get_snapshot_nat_stages(
    snapshot_id: UUID,
    use_case: Annotated[GetCanonicalNatStagesUseCase, Depends(get_stages_use_case)],
) -> list[CanonicalNatStageResponse]:
    rows = await use_case.execute(GetCanonicalNatStagesQuery(snapshot_id))
    return [CanonicalNatStageResponse.model_validate(row) for row in rows]


@router.get("/stages/{stage_id}", summary="Get a snapshot NAT stage")
async def get_snapshot_nat_stage(
    snapshot_id: UUID,
    stage_id: UUID,
    use_case: Annotated[GetCanonicalNatStageUseCase, Depends(get_stage_use_case)],
) -> CanonicalNatStageResponse:
    return CanonicalNatStageResponse.model_validate(
        await use_case.execute(GetCanonicalNatStageQuery(snapshot_id, stage_id))
    )


@router.get("/rule-sets", summary="List snapshot NAT rule sets")
async def get_snapshot_nat_rule_sets(
    snapshot_id: UUID,
    use_case: Annotated[
        GetCanonicalNatRuleSetsUseCase, Depends(get_rule_sets_use_case)
    ],
    stage_id: UUID | None = None,
) -> list[CanonicalNatRuleSetResponse]:
    rows = await use_case.execute(GetCanonicalNatRuleSetsQuery(snapshot_id, stage_id))
    return [CanonicalNatRuleSetResponse.model_validate(row) for row in rows]


@router.get(
    "/rule-sets/{rule_set_id}", summary="Get a snapshot NAT rule set and scopes"
)
async def get_snapshot_nat_rule_set(
    snapshot_id: UUID,
    rule_set_id: UUID,
    use_case: Annotated[GetCanonicalNatRuleSetUseCase, Depends(get_rule_set_use_case)],
) -> CanonicalNatRuleSetDetailResponse:
    return CanonicalNatRuleSetDetailResponse.model_validate(
        await use_case.execute(GetCanonicalNatRuleSetQuery(snapshot_id, rule_set_id))
    )


@router.get("/rules", summary="List snapshot NAT rules in evaluation order")
async def get_snapshot_nat_rules(
    snapshot_id: UUID,
    params: Annotated[SnapshotNatRulesQueryParams, Query()],
    use_case: Annotated[GetCanonicalNatRulesUseCase, Depends(get_rules_use_case)],
) -> CanonicalNatRulesResponse:
    result = await use_case.execute(
        params.to_application_query(canonical_snapshot_id=snapshot_id)
    )
    return CanonicalNatRulesResponse.model_validate(result)


@router.get(
    "/rules/{rule_id}", summary="Get a NAT rule with its operands and translations"
)
async def get_snapshot_nat_rule(
    snapshot_id: UUID,
    rule_id: UUID,
    use_case: Annotated[GetCanonicalNatRuleUseCase, Depends(get_rule_use_case)],
) -> CanonicalNatRuleDetailResponse:
    return CanonicalNatRuleDetailResponse.model_validate(
        await use_case.execute(GetCanonicalNatRuleQuery(snapshot_id, rule_id)),
        from_attributes=True,
    )
