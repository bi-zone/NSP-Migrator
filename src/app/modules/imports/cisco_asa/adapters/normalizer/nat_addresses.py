"""Resolve ASA NAT endpoint expressions against the shared address catalog."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import ip_address, ip_network
from uuid import UUID

from app.modules.canonical.domain import (
    CanonicalObject,
    CanonicalObjectMember,
    ObjectFamily,
    ObjectKind,
)
from app.modules.canonical.domain.interface import CanonicalInterface
from app.modules.imports.cisco_asa.adapters.normalizer.state import _NormalizerState
from app.modules.imports.cisco_asa.domain.parsed_nat import AsaNatAddress


@dataclass(frozen=True, slots=True)
class NatEndpoint:
    object: CanonicalObject | None = None
    interface_id: UUID | None = None
    interface_family: int | None = None


ANY = NatEndpoint()


class NatAddressCatalog:
    def __init__(
        self, state: _NormalizerState, interfaces: dict[str, CanonicalInterface]
    ) -> None:
        self.state = state
        self.interfaces = interfaces
        self.members: dict[UUID, list[UUID]] = defaultdict(list)
        for edge in sorted(state.object_members, key=lambda edge: edge.position):
            self.members[edge.parent_object_id].append(edge.child_object_id)

    def resolve(
        self,
        reference: AsaNatAddress | None,
        interface: str | None,
        *,
        literal_allowed: bool = False,
        fqdn_allowed: bool = False,
    ) -> NatEndpoint:
        if reference is None or reference.value == "any":
            return ANY
        if reference.interface_family is not None:
            if interface is None:
                raise ValueError("interface address requires a concrete NAT interface")
            return NatEndpoint(
                interface_id=self.interfaces[interface].id,
                interface_family=reference.interface_family,
            )
        named = self.state.objects_by_key.get(f"addr:{reference.value}")
        if named is not None:
            obj = self.state.objects_by_id[named.object_id]
            if fqdn_allowed and obj.object_kind == ObjectKind.FQDN and obj.fqdn:
                return NatEndpoint(object=obj)
            leaves = self.leaves(obj)
            if len({address_span(leaf)[0] for leaf in leaves}) != 1:
                raise ValueError(f"mixed IP families in NAT address {obj.name}")
            return NatEndpoint(object=obj)
        if literal_allowed:
            try:
                return NatEndpoint(object=self.literal(reference.value))
            except ValueError:
                pass
        raise ValueError(f"unresolved NAT address {reference.value}")

    def literal(self, value: str) -> CanonicalObject:
        network = ip_network(value, strict=False)
        kind = (
            ObjectKind.SUBNET
            if "/" in value and network.num_addresses != 1
            else ObjectKind.HOST
        )
        token = (
            f"net:{network}"
            if kind == ObjectKind.SUBNET
            else f"host:{network.network_address}"
        )
        return self.state.register(
            CanonicalObject.create(
                canonical_snapshot_id=self.state.canonical_snapshot_id,
                object_key=f"addr:{token}",
                object_family=ObjectFamily.ADDR,
                object_kind=kind,
                name=value,
                ip_version=network.version,
                cidr=str(network),
            )
        )

    def inline_static(
        self, source: NatEndpoint, target: NatEndpoint, reference: AsaNatAddress | None
    ) -> NatEndpoint:
        if (
            source.object is None
            or target.object is None
            or reference is None
            or "/" in reference.value
        ):
            return target
        try:
            start = ip_address(reference.value)
        except ValueError:
            return target
        real = source.object
        if real.ip_version != start.version:
            return target
        if real.object_kind == ObjectKind.SUBNET and real.cidr:
            prefix = ip_network(real.cidr, strict=False).prefixlen
            return NatEndpoint(object=self.literal(f"{start}/{prefix}"))
        if real.object_kind == ObjectKind.RANGE:
            _, low, high = address_span(real)
            end_value = int(start) + high - low
            end = type(start)(end_value)
            return NatEndpoint(
                object=self.state.register(
                    CanonicalObject.create(
                        canonical_snapshot_id=self.state.canonical_snapshot_id,
                        object_key=f"addr:range:{start}-{end}",
                        object_family=ObjectFamily.ADDR,
                        object_kind=ObjectKind.RANGE,
                        name=f"{start}-{end}",
                        ip_version=start.version,
                        range_start=str(start),
                        range_end=str(end),
                    )
                )
            )
        return target

    def leaves(
        self, obj: CanonicalObject, parents: frozenset[UUID] = frozenset()
    ) -> list[CanonicalObject]:
        if obj.object_kind == ObjectKind.ADDR_GROUP:
            children = self.members.get(obj.id)
            if obj.id in parents or not children:
                raise ValueError(f"cyclic or empty NAT address group {obj.name}")
            return [
                leaf
                for child in children
                for leaf in self.leaves(
                    self.state.objects_by_id[child], parents | {obj.id}
                )
            ]
        if obj.object_kind not in {
            ObjectKind.HOST,
            ObjectKind.SUBNET,
            ObjectKind.RANGE,
        }:
            raise ValueError(f"unsupported or unresolved NAT address {obj.name}")
        address_span(obj)
        return [obj]

    def select_pool(
        self, original: CanonicalObject, leaves: list[CanonicalObject], label: str
    ) -> CanonicalObject:
        if len(leaves) == 1:
            return leaves[0]
        if self.leaves(original) == leaves:
            return original
        key_hash = sha256(original.object_key.encode()).hexdigest()
        key = f"addr:nat:{label}:{key_hash}"
        existing = self.state.objects_by_key.get(key)
        if existing:
            return self.state.objects_by_id[existing.object_id]
        group = self.state.register(
            CanonicalObject.create(
                canonical_snapshot_id=self.state.canonical_snapshot_id,
                object_key=key,
                object_family=ObjectFamily.ADDR,
                object_kind=ObjectKind.ADDR_GROUP,
                name=f"{original.name} {label}",
            )
        )
        for position, child in enumerate(leaves, 1):
            self.state.object_members.append(
                CanonicalObjectMember.create(
                    parent_object_id=group.id,
                    child_object_id=child.id,
                    position=position,
                )
            )
            self.members[group.id].append(child.id)
        return group

    def families(self, endpoint: NatEndpoint) -> set[int]:
        if endpoint.interface_family is not None:
            return {endpoint.interface_family}
        if endpoint.object is not None:
            if endpoint.object.object_kind == ObjectKind.FQDN:
                return {endpoint.object.ip_version or 4}
            return {address_span(obj)[0] for obj in self.leaves(endpoint.object)}
        return {4, 6}

    def same(self, left: NatEndpoint, right: NatEndpoint) -> bool:
        if left.object is None or right.object is None:
            return left == right
        if (
            left.object.object_kind == ObjectKind.FQDN
            or right.object.object_kind == ObjectKind.FQDN
        ):
            return (
                left.object.fqdn is not None
                and right.object.fqdn is not None
                and left.object.fqdn.lower() == right.object.fqdn.lower()
                and self.families(left) == self.families(right)
            )
        left_spans = {address_span(obj) for obj in self.leaves(left.object)}
        right_spans = {address_span(obj) for obj in self.leaves(right.object)}
        return left_spans == right_spans


def address_span(obj: CanonicalObject) -> tuple[int, int, int]:
    if obj.cidr:
        network = ip_network(obj.cidr, strict=False)
        return (
            network.version,
            int(network.network_address),
            int(network.broadcast_address),
        )
    if obj.range_start and obj.range_end:
        start, end = ip_address(obj.range_start), ip_address(obj.range_end)
        if start.version == end.version and int(start) <= int(end):
            return start.version, int(start), int(end)
    raise ValueError(f"invalid NAT address definition {obj.name}")
