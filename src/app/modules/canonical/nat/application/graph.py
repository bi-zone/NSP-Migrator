"""Normalized NAT data accepted by the canonical snapshot writer."""

from dataclasses import dataclass, field

from app.modules.canonical.domain.enums import NatCoverageStatus
from app.modules.canonical.domain.interface import CanonicalInterface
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


@dataclass(slots=True, kw_only=True)
class CanonicalNatGraph:
    coverage_status: NatCoverageStatus
    interfaces: list[CanonicalInterface] = field(default_factory=list)
    stages: list[CanonicalNatStage] = field(default_factory=list)
    rule_sets: list[CanonicalNatRuleSet] = field(default_factory=list)
    scopes: list[CanonicalNatRuleSetScope] = field(default_factory=list)
    rules: list[CanonicalNatRule] = field(default_factory=list)
    operands: list[CanonicalNatRuleOperand] = field(default_factory=list)
    translations: list[CanonicalNatTranslation] = field(default_factory=list)
