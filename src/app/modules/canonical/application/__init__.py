"""Public input types for building a canonical snapshot with NAT."""

from app.modules.canonical.domain.enums import (
    NatCoverageStatus,
)
from app.modules.canonical.domain.interface import (
    CanonicalInterface,
)
from app.modules.canonical.nat.application.graph import (
    CanonicalNatGraph,
)
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatAddressMode,
    NatAddressSource,
    NatEgressBasis,
    NatEgressMode,
    NatEvaluationPoint,
    NatMatchMode,
    NatNormalizationStatus,
    NatOnMatch,
    NatOperandOperator,
    NatOperandRole,
    NatPacketBasis,
    NatPortMode,
    NatProxyArpMode,
    NatScopeSide,
    NatSetSelection,
    NatTranslationSide,
    NatTranslationTrigger,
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

__all__ = [
    "CanonicalInterface",
    "CanonicalNatGraph",
    "CanonicalNatRule",
    "CanonicalNatRuleOperand",
    "CanonicalNatRuleSet",
    "CanonicalNatRuleSetScope",
    "CanonicalNatStage",
    "CanonicalNatTranslation",
    "NatAction",
    "NatAddressMode",
    "NatAddressSource",
    "NatCoverageStatus",
    "NatEgressBasis",
    "NatEgressMode",
    "NatEvaluationPoint",
    "NatMatchMode",
    "NatNormalizationStatus",
    "NatOnMatch",
    "NatOperandOperator",
    "NatOperandRole",
    "NatPacketBasis",
    "NatPortMode",
    "NatProxyArpMode",
    "NatScopeSide",
    "NatSetSelection",
    "NatTranslationSide",
    "NatTranslationTrigger",
]
