from ipaddress import IPv4Address
from uuid import UUID

from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpError
from app.integrations.sdwan_csp_api.gateways.enums import SdwanAddrObjectType
from app.integrations.sdwan_csp_api.gateways.models import SdwanAddrObject
from app.modules.mapping.application.nat.policy import find_single_host_range
from app.modules.mapping.domain.value_objects import CreateAddrObjectPayload
from app.modules.mapping.ports.gateways import MappingSDWANGatewayProviderPort


class EnsureSingleHostRangeUseCase:
    def __init__(self, gateway_provider: MappingSDWANGatewayProviderPort) -> None:
        self.gateway_provider = gateway_provider

    async def execute(
        self, *, profile_id: UUID, vpc_id: str, host: IPv4Address
    ) -> SdwanAddrObject:
        async with self.gateway_provider.acquire(profile_id, vpc_id) as gateway:
            if existing := find_single_host_range(
                await gateway.get_addr_objects(), host
            ):
                return existing
            try:
                created = await gateway.create_addr_object(
                    CreateAddrObjectPayload(
                        SdwanAddrObjectType.IP_RANGE,
                        ip_range_from=str(host),
                        ip_range_to=str(host),
                    )
                )
            except (SDWANCspHttpError, ValueError):
                # After an ambiguous failure, the range may already exist in CSP.
                if existing := find_single_host_range(
                    await gateway.get_addr_objects(), host
                ):
                    return existing
                raise
            if find_single_host_range((created,), host) is None:
                raise ValueError(
                    "CSP returned an address object with unexpected bounds or type"
                )
            return created
