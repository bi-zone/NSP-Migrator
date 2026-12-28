"""Syntax captured from ASA NAT and interface configuration."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True, slots=True)
class AsaNatAddress:
    value: str
    interface_family: int | None = None


@dataclass(frozen=True, slots=True)
class AsaNatSource:
    line: int
    text: str


@dataclass(frozen=True, slots=True)
class AsaNatRule:
    section: int
    line: int
    text: str
    ingress: str | None = None
    egress: str | None = None
    sequence: int | None = None
    owner: str | None = None
    mode: Literal["static", "dynamic"] | None = None
    source: AsaNatAddress | None = None
    mapped_source: AsaNatAddress | None = None
    destination: AsaNatAddress | None = None
    mapped_destination: AsaNatAddress | None = None
    service: tuple[str, ...] = ()
    pat_pool: AsaNatAddress | None = None
    interface_fallback: AsaNatAddress | None = None
    deterministic_pat_size: int | None = None
    deterministic_pat_algorithm: str | None = None
    options: frozenset[str] = frozenset()
    description: str | None = None
    error: str | None = None
    fragments: dict[str, AsaNatSource] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AsaInterface:
    name: str
    hardware_name: str
    addresses: tuple[str, ...]
    bridge_group: int | None = None
    address_errors: tuple[str, ...] = ()
    nat_sources: tuple[AsaNatSource, ...] = ()
