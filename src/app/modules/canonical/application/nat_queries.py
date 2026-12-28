"""Canonical application contracts for reading NAT rules and their order."""

from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleOperandHydratedDTO,
    CanonicalNatTranslationDTO,
    CanonicalNatTranslationHydratedDTO,
)
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rule import (
    GetCanonicalNatRuleQuery,
    GetCanonicalNatRuleUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rules import (
    GetCanonicalNatRulesQuery,
    GetCanonicalNatRulesUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_rule_set_catalog import (
    GetCanonicalNatRuleSetsQuery,
    GetCanonicalNatRuleSetsUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_stage_catalog import (
    GetCanonicalNatStagesQuery,
    GetCanonicalNatStagesUseCase,
)

__all__ = [
    "CanonicalNatRuleOperandHydratedDTO",
    "CanonicalNatTranslationDTO",
    "CanonicalNatTranslationHydratedDTO",
    "GetCanonicalNatRuleQuery",
    "GetCanonicalNatRuleSetsQuery",
    "GetCanonicalNatRuleSetsUseCase",
    "GetCanonicalNatRuleUseCase",
    "GetCanonicalNatRulesQuery",
    "GetCanonicalNatRulesUseCase",
    "GetCanonicalNatStagesQuery",
    "GetCanonicalNatStagesUseCase",
]
