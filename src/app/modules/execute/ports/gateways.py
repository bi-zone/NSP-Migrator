from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.integrations.sdwan_csp_api.gateways.enums import SdwanRulePriority
from app.integrations.sdwan_csp_api.gateways.models import SdwanFullCatalog
from app.integrations.sdwan_csp_api.interfaces import (
    BulkPolicyCreateResponse,
    SDWANCspHttpJsonValue,
)
from app.integrations.sdwan_csp_api.schemas import NatPolicyResponse
from app.modules.execute.application.dto import (
    CommitInfoDTO,
    PushRuleResultDTO,
    SdwanRuleDTO,
)
from app.modules.execute.domain.entities import ExecutePlanRule
from app.modules.execute.domain.value_objects import SdwanPolicyCatalog


class ExecuteSDWANGatewayPort(ABC):
    @property
    def supports_bulk(self) -> bool:
        return False

    @abstractmethod
    async def get_sdwan_full_catalog(self) -> SdwanFullCatalog: ...

    @abstractmethod
    async def get_sdwan_policy_catalog(
        self,
        sdwan_target_id: str,
        *,
        extra_zone_ids: set[int] | None = None,
        extra_service_ids: set[int] | None = None,
        extra_addr_object_ids: set[int] | None = None,
    ) -> SdwanPolicyCatalog: ...

    @abstractmethod
    async def push_rules(
        self,
        sdwan_target_id: str,
        plan_rules: list[ExecutePlanRule],
        priority: SdwanRulePriority,
        *,
        catalog: SdwanFullCatalog,
    ) -> list[PushRuleResultDTO]: ...

    @abstractmethod
    async def get_nat_policies(
        self, target_id: str
    ) -> tuple[list[str], list[NatPolicyResponse]]: ...

    @abstractmethod
    async def create_nat_policies(
        self, payloads: list[dict[str, SDWANCspHttpJsonValue]]
    ) -> BulkPolicyCreateResponse: ...

    @abstractmethod
    async def get_rules(self, rules_ids: list[int]) -> list[SdwanRuleDTO]: ...

    async def commit_csp_state(self) -> int:
        return (await self.commit_csp_changes()).commit_id

    @abstractmethod
    async def commit_csp_changes(self) -> CommitInfoDTO: ...


class ExecuteSDWANGatewayProviderPort(Protocol):
    @abstractmethod
    def acquire(
        self,
        profile_id: UUID,
        vpc_id: str,
        *,
        scope_created_at: datetime | None = None,
    ) -> AbstractAsyncContextManager[ExecuteSDWANGatewayPort]: ...
