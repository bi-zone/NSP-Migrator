"""Vocabulary persisted by Canonical NAT."""

from enum import StrEnum


class NatEvaluationPoint(StrEnum):
    COMBINED = "combined"
    BEFORE_ROUTE = "before_route"
    AFTER_ROUTE_BEFORE_POLICY = "after_route_before_policy"
    AFTER_POLICY = "after_policy"


class NatPacketBasis(StrEnum):
    ORIGINAL = "original"
    STAGE_INPUT = "stage_input"


class NatEgressBasis(StrEnum):
    ORIGINAL_ROUTE = "original_route"
    CURRENT_ROUTE = "current_route"
    UNAVAILABLE = "unavailable"


class NatSetSelection(StrEnum):
    SINGLE = "single"
    FIRST_MATCHING_SCOPE = "first_matching_scope"


class NatOnMatch(StrEnum):
    NEXT_STAGE = "next_stage"
    NEXT_EVALUATION_POINT = "next_evaluation_point"
    FINISH_NAT = "finish_nat"


class NatScopeSide(StrEnum):
    INGRESS = "ingress"
    EGRESS = "egress"


class NatNormalizationStatus(StrEnum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"


class NatMatchMode(StrEnum):
    ALL = "all"
    OPERANDS = "operands"


class NatAction(StrEnum):
    TRANSLATE = "translate"
    NO_TRANSLATION = "no_translation"


class NatEgressMode(StrEnum):
    ROUTED = "routed"
    OVERRIDE = "override"


class NatProxyArpMode(StrEnum):
    ENABLED = "enabled"
    DISABLED = "disabled"


class NatOperandRole(StrEnum):
    SRC_OBJECT = "src_object"
    DST_OBJECT = "dst_object"
    SERVICE = "service"
    INGRESS_ZONE = "ingress_zone"
    ROUTED_EGRESS_ZONE = "routed_egress_zone"
    INGRESS_INTERFACE = "ingress_interface"
    ROUTED_EGRESS_INTERFACE = "routed_egress_interface"
    SRC_INTERFACE_ADDRESS = "src_interface_address"
    DST_INTERFACE_ADDRESS = "dst_interface_address"
    PROTOCOL = "protocol"
    IP_VERSION = "ip_version"
    SRC_PORT = "src_port"
    DST_PORT = "dst_port"


class NatOperandOperator(StrEnum):
    IN = "in"
    NOT_IN = "not_in"


class NatTranslationSide(StrEnum):
    SOURCE = "source"
    DESTINATION = "destination"


class NatTranslationTrigger(StrEnum):
    ALWAYS = "always"
    POOL_EXHAUSTED = "pool_exhausted"


class NatAddressMode(StrEnum):
    PRESERVE = "preserve"
    STATIC = "static"
    DYNAMIC = "dynamic"


class NatAddressSource(StrEnum):
    NONE = "none"
    OBJECT = "object"
    POOL = "pool"
    INTERFACE = "interface"
    INGRESS_INTERFACE = "ingress_interface"
    ROUTED_EGRESS_INTERFACE = "routed_egress_interface"


class NatPortMode(StrEnum):
    PRESERVE = "preserve"
    FIXED = "fixed"
    OFFSET = "offset"
    ALLOCATE = "allocate"


class NatRuleEvaluation(StrEnum):
    FIRST_MATCH = "first_match"
    INDEPENDENT_SIDES = "independent_sides"


class NatStaticMapping(StrEnum):
    REAL_TO_MAPPED = "real_to_mapped"
    MAPPED_TO_REAL = "mapped_to_real"
    EMBED_IPV4 = "embed_ipv4"
    EXTRACT_IPV4 = "extract_ipv4"


class NatPatBlockAssignment(StrEnum):
    SEQUENTIAL = "sequential"
    INVERSE = "inverse"
    BLOCK_TO_NET = "block-to-net"
