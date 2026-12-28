from ipaddress import ip_interface

from app.modules.canonical.adapters.db.interface_model import (
    CanonicalInterfaceModel,
)
from app.modules.canonical.domain.interface import (
    CanonicalInterface,
)


def interface_to_model(entity: CanonicalInterface) -> CanonicalInterfaceModel:
    return CanonicalInterfaceModel(
        id=entity.id,
        canonical_snapshot_id=entity.canonical_snapshot_id,
        interface_key=entity.interface_key,
        name=entity.name,
        hardware_name=entity.hardware_name,
        addresses=entity.addresses,
        zone_id=entity.zone_id,
    )


def interface_to_entity(model: CanonicalInterfaceModel) -> CanonicalInterface:
    return CanonicalInterface(
        id=model.id,
        canonical_snapshot_id=model.canonical_snapshot_id,
        interface_key=model.interface_key,
        name=model.name,
        hardware_name=model.hardware_name,
        addresses=[ip_interface(address).with_prefixlen for address in model.addresses],
        zone_id=model.zone_id,
    )
