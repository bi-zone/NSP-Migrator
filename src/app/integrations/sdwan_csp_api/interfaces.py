from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Protocol, TypeAlias

from app.infrastructure.interfaces.http_requester import RawHttpResponse
from app.integrations.sdwan_csp_api.schemas import (
    AddrObjectResponse,
    ApplyCommitResultResponse,
    CommitDataResponse,
    CommitEntityDto,
    CPEInfoResponse,
    CreateAddrObjectRequest,
    CreatePolicyRequest,
    DeviceObjectResponse,
    LoginResponse,
    NatPolicyResponse,
    NetworkResponse,
    PolicyResponse,
    ServiceCreateRequest,
    ServiceResponse,
    ZoneResponse,
)
from app.modules.settings.csp_profiles.domain.enums import CSPApiVersion

SDWANCspHttpJsonPrimitive: TypeAlias = str | int | float | bool | None
SDWANCspHttpJsonValue: TypeAlias = (
    SDWANCspHttpJsonPrimitive
    | dict[str, "SDWANCspHttpJsonValue"]
    | list["SDWANCspHttpJsonValue"]
)


@dataclass(frozen=True, slots=True)
class BulkPolicyCreateResponse:
    ids: list[int]
    raw: RawHttpResponse


class SDWANHttpMethod(StrEnum):
    GET = "GET"
    POST = "POST"


class ISDWANCspHttpClient(Protocol):
    @property
    def api_version(self) -> CSPApiVersion: ...

    async def login(self) -> LoginResponse: ...

    @property
    def vpc_id(self) -> str: ...

    async def aclose(self) -> None: ...

    async def health_check(self) -> None: ...

    async def authorized_request(
        self,
        *,
        method: SDWANHttpMethod,
        path: str,
        params: dict[str, Any] | None = None,
        json: SDWANCspHttpJsonValue | None = None,
    ) -> SDWANCspHttpJsonValue: ...

    # -- API methods
    async def commit_full_state(
        self,
        commit_name: str,
        commit_description: str,
    ) -> int: ...

    async def commit_entities(
        self,
        commit_name: str,
        commit_description: str,
        entities: list[CommitEntityDto],
    ) -> int: ...

    async def get_commit_info(self, commit_id: int) -> CommitDataResponse:
        """Get commit info and linked diffs"""
        ...

    async def get_commit_diffs_info(self, commit_id: int) -> dict: ...

    async def apply_commit(self, commit_id: int) -> ApplyCommitResultResponse: ...

    async def get_zones(
        self,
        ids: list[int] | None = None,
    ) -> list[ZoneResponse]: ...

    async def get_services(
        self,
        ids: list[int] | None = None,
    ) -> list[ServiceResponse]: ...

    async def get_addr_objects(
        self,
        ids: list[int] | None = None,
        parents_ids: list[int] | None = None,
    ) -> list[AddrObjectResponse]: ...

    async def get_networks(
        self,
        network_ids: list[str] | None = None,
    ) -> list[NetworkResponse]: ...

    async def create_addr_objects(
        self, payloads: list[CreateAddrObjectRequest]
    ) -> list[int]: ...

    async def create_service(
        self, payload: ServiceCreateRequest
    ) -> ServiceResponse: ...

    async def get_cpe_info(self, cpe_id: str) -> CPEInfoResponse: ...

    async def get_device_objects(
        self, dev_obj_id: str | None = None
    ) -> list[DeviceObjectResponse]: ...

    async def get_policies(
        self, dev_obj_id: str | None = None
    ) -> list[PolicyResponse]: ...

    async def create_policy(self, payload: CreatePolicyRequest) -> int: ...

    async def create_policies_bulk(
        self,
        kind: Literal["fw", "nat"],
        payloads: list[dict[str, SDWANCspHttpJsonValue]],
    ) -> BulkPolicyCreateResponse: ...

    async def get_nat_policies(
        self, target_id: str
    ) -> tuple[list[str], list[NatPolicyResponse]]: ...

    async def get_policies_by_ids(
        self,
        ids: list[int],
    ) -> list[PolicyResponse]: ...
