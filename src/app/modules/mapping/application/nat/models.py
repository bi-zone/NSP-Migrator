from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from typing import Any, Literal, TypedDict
from uuid import UUID

from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.mapping.domain.entities import MappingEntityResult
from app.modules.mapping.domain.enums import MappingEntityType
from app.modules.mapping.domain.nat_scope import NatMappingScope
from app.modules.mapping.services.mapping_rules.sdwan_full_catalog_index import (
    SdwanEntityDTO,
)


class NatAddressRef(TypedDict):
    id: int
    type: str


@dataclass(frozen=True, slots=True)
class NatConditions:
    src_zones: list[int]
    dst_zones: list[int]
    src_addresses: list[NatAddressRef]
    dst_addresses: list[NatAddressRef]
    service_ids: list[int]

    def as_payload(self) -> dict[str, Any]:
        return {
            "endpoint": {
                "endpoint_type": "zone",
                "src_zone": {"kind": "custom", "zones": self.src_zones},
                "dst_zone": {"kind": "custom", "zones": self.dst_zones},
            },
            "src_address": self.src_addresses,
            "dst_address": self.dst_addresses,
            "service": self.service_ids,
        }


NatRewriteMode = Literal[
    "no_translation", "static", "dynamic", "in_iface", "out_iface", "unsupported"
]


@dataclass(frozen=True, slots=True)
class NatRewrite:
    mode: NatRewriteMode
    address: NatAddressRef | None = None
    ports: tuple[int, int] | None = None

    def as_payload(self, *, include_empty_ports: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {"mode": self.mode}
        if self.address is not None:
            payload["translated_address"] = self.address
        if self.ports is not None:
            payload["translated_port"] = {"from": self.ports[0], "to": self.ports[1]}
        elif include_empty_ports:
            payload["translated_port"] = None
        return payload


@dataclass(frozen=True, slots=True)
class NatOperandMapping:
    role: str
    entity_type: MappingEntityType
    canonical_name: str
    result: MappingEntityResult | None
    target_details: SdwanEntityDTO | None
    field: str
    canonical_group_name: str | None = None
    canonical_value: str | None = None


@dataclass(frozen=True, slots=True)
class NatSingleHostRange:
    host: IPv4Address
    needs_creation: bool


@dataclass(slots=True)
class NatRuleProjection:
    source: CanonicalNatRuleDetailDTO
    target: dict[str, Any]
    needs_mapping: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    mappings: list[NatOperandMapping] = field(default_factory=list)
    field_issues: dict[str, Literal["mapping", "limited"]] = field(default_factory=dict)
    snat_host_range: NatSingleHostRange | None = None
    combined_into_rule_id: UUID | None = None
    pair_warning: str | None = None
    snat_note: str | None = None
    after_dnat: dict[str, Any] | None = None
    can_edit_snat_ports: bool = False
    snat_ports: tuple[int, int] | None = None

    @property
    def pending_snat_host(self) -> IPv4Address | None:
        if self.snat_host_range is not None and self.snat_host_range.needs_creation:
            return self.snat_host_range.host
        return None

    @property
    def payload(self) -> dict[str, Any] | None:
        return self.target if self.ready and self.pending_snat_host is None else None

    @contextmanager
    def track_field(self, name: str) -> Iterator[None]:
        needs_mapping = len(self.needs_mapping)
        limitations = len(self.limitations)
        yield
        if len(self.limitations) > limitations:
            self.field_issues[name] = "limited"
        elif len(self.needs_mapping) > needs_mapping and name not in self.field_issues:
            self.field_issues[name] = "mapping"

    @property
    def ready(self) -> bool:
        return (
            self.combined_into_rule_id is None
            and not self.needs_mapping
            and not self.limitations
        )


@dataclass(frozen=True, slots=True)
class NatMappingProjection:
    scope: NatMappingScope
    rules: list[NatRuleProjection]
