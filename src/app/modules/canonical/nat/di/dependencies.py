from fastapi import Depends, Request

from app.di.dependencies import get_di_container
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rule import (
    GetCanonicalNatRuleUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rules import (
    GetCanonicalNatRulesUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_rule_set_catalog import (
    GetCanonicalNatRuleSetsUseCase,
    GetCanonicalNatRuleSetUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_stage_catalog import (
    GetCanonicalNatStagesUseCase,
    GetCanonicalNatStageUseCase,
)
from app.modules.canonical.nat.di.container import CanonicalNatModuleContainer


def get_nat_container(request: Request) -> CanonicalNatModuleContainer:
    return get_di_container(request).canonical_module().nat()


def get_stages_use_case(
    container: CanonicalNatModuleContainer = Depends(get_nat_container),
) -> GetCanonicalNatStagesUseCase:
    return container.get_stages_use_case()


def get_stage_use_case(
    container: CanonicalNatModuleContainer = Depends(get_nat_container),
) -> GetCanonicalNatStageUseCase:
    return container.get_stage_use_case()


def get_rule_sets_use_case(
    container: CanonicalNatModuleContainer = Depends(get_nat_container),
) -> GetCanonicalNatRuleSetsUseCase:
    return container.get_rule_sets_use_case()


def get_rule_set_use_case(
    container: CanonicalNatModuleContainer = Depends(get_nat_container),
) -> GetCanonicalNatRuleSetUseCase:
    return container.get_rule_set_use_case()


def get_rules_use_case(
    container: CanonicalNatModuleContainer = Depends(get_nat_container),
) -> GetCanonicalNatRulesUseCase:
    return container.get_rules_use_case()


def get_rule_use_case(
    container: CanonicalNatModuleContainer = Depends(get_nat_container),
) -> GetCanonicalNatRuleUseCase:
    return container.get_rule_use_case()
