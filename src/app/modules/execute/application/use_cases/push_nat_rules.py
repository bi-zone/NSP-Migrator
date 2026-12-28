import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from ipaddress import IPv4Address
from threading import Lock
from uuid import UUID, uuid4

from app.core.hashers import json_hash
from app.infrastructure.interfaces.cache import RuntimeCacheStorePort
from app.infrastructure.interfaces.http_requester import RawHttpResponse
from app.integrations.sdwan_csp_api.exceptions import (
    SDWANCspBulkUnconfirmedError,
    SDWANCspHttpError,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanAddrObject,
    SdwanFullCatalog,
)
from app.integrations.sdwan_csp_api.interfaces import SDWANCspHttpJsonValue
from app.modules.execute.domain.enums import RuleMatchStatus
from app.modules.execute.domain.exceptions import (
    ExecuteModuleConflictError,
    ExecuteModuleDomainValidationError,
    ExecuteModuleNotFoundError,
)
from app.modules.execute.ports.gateways import (
    ExecuteSDWANGatewayPort,
    ExecuteSDWANGatewayProviderPort,
)
from app.modules.execute.ports.reports_writer import NatReportsWriterPort
from app.modules.execute.services.nat_rules_comparer import NatMatch, NatRulesComparer
from app.modules.mapping.application.nat.address_ranges import (
    EnsureSingleHostRangeUseCase,
)
from app.modules.mapping.application.nat.models import NatRuleProjection
from app.modules.mapping.application.nat.projection import (
    GetNatMappingProjectionUseCase,
)

logger = logging.getLogger(__name__)

_PLAN_NAMESPACE = "execute.nat_plan"


@dataclass(frozen=True, slots=True)
class NatPlanRule:
    position: int
    projection: NatRuleProjection
    match: NatMatch

    @property
    def id(self) -> UUID:
        return self.projection.source.rule.id

    @property
    def mapping_skipped(self) -> bool:
        return (
            not self.projection.ready and self.projection.combined_into_rule_id is None
        )


@dataclass(frozen=True, slots=True)
class NatPushResult:
    rule_id: UUID
    rule_name: str
    response: RawHttpResponse | None = None
    error: str | None = None
    snat_range: SdwanAddrObject | None = None
    sdwan_rule_id: int | None = None
    creation_unconfirmed: bool = False

    @property
    def succeeded(self) -> bool:
        return (
            self.error is None
            and self.response is not None
            and 200 <= self.response.status_code < 300
        )


@dataclass(slots=True)
class NatPushBatch:
    results: list[NatPushResult] = field(default_factory=list)
    skipped_rules: list[str] = field(default_factory=list)
    commit_id: int | None = None
    commit_error: str | None = None
    skipped_conflict_ids: frozenset[UUID] = frozenset()
    report_id: UUID | None = None
    has_mapping_skips: bool = False

    @property
    def can_save_report(self) -> bool:
        # Mapping skips are reportable even when there was nothing to commit.
        return self.commit_id is not None or (
            self.has_mapping_skips
            and self.commit_error is None
            and not any(result.succeeded for result in self.results)
        )


@dataclass(frozen=True, slots=True)
class NatCatalogNames:
    zones: dict[int, str]
    addresses: dict[int, str]
    services: dict[int, str]


@dataclass(slots=True)
class NatExecutePlan:
    id: UUID
    scope_id: UUID
    profile_id: UUID
    vpc_id: str
    rules: list[NatPlanRule]
    fingerprint: str
    names: NatCatalogNames
    scope_title: str
    target_id: str
    target_name: str
    placement: str
    catalog: SdwanFullCatalog
    scope_created_at: datetime
    result: NatPushBatch | None = None
    invalidated: bool = False


class PushNatRulesUseCase:
    def __init__(
        self,
        projection: GetNatMappingProjectionUseCase,
        sdwan_gateway_provider: ExecuteSDWANGatewayProviderPort,
        ensure_single_host_range: EnsureSingleHostRangeUseCase,
        cache: RuntimeCacheStorePort,
        reports_writer: NatReportsWriterPort,
    ) -> None:
        self.projection = projection
        self.sdwan_gateway_provider = sdwan_gateway_provider
        self.ensure_single_host_range = ensure_single_host_range
        self._cache = cache
        self._reports_writer = reports_writer
        self._guard = Lock()
        self._writing: set[tuple[UUID, str]] = set()

    async def _snapshot(self, scope_id: UUID) -> NatExecutePlan:
        projection, catalog = await self.projection.load_with_catalog(scope_id)
        scope = projection.scope
        async with self.sdwan_gateway_provider.acquire(
            scope.csp_profile_id, scope.vpc_id, scope_created_at=scope.created_at
        ) as gateway:
            parents, existing = await gateway.get_nat_policies(scope.sdwan_target_id)
        comparer = NatRulesComparer(catalog, parents, existing)
        rules = [
            NatPlanRule(position, rule, self._compare(comparer, rule))
            for position, rule in enumerate(projection.rules, 1)
        ]
        # json_hash sorts lists, so attach positions to ordered inputs.
        fingerprint = json_hash(
            {
                "catalog": catalog.get_fingerprint(),
                "profile": scope.csp_profile_id,
                "vpc": scope.vpc_id,
                "target": scope.sdwan_target_id,
                "priority": scope.rules_priority,
                "parents": dict(enumerate(parents)),
                "rules": {
                    str(rule.position): {
                        "id": rule.id,
                        "target": rule.projection.target,
                        "pending_host": rule.projection.pending_snat_host,
                        "combined_into": rule.projection.combined_into_rule_id,
                        "pair_warning": rule.projection.pair_warning,
                        "status": rule.match.status,
                        "policy": rule.match.policy.policy_id
                        if rule.match.policy
                        else None,
                        "reason": rule.match.reason,
                        "conflict": rule.match.conflict,
                    }
                    for rule in rules
                },
                "existing": {
                    str(policy.policy_id): policy.model_dump(exclude={"name"})
                    for policy in existing
                },
            }
        )
        return NatExecutePlan(
            id=uuid4(),
            scope_id=scope_id,
            profile_id=scope.csp_profile_id,
            vpc_id=scope.vpc_id,
            rules=rules,
            fingerprint=fingerprint,
            scope_title=scope.title,
            target_id=scope.sdwan_target_id,
            target_name=scope.sdwan_target_name,
            placement=scope.rules_priority.value,
            catalog=catalog,
            scope_created_at=scope.created_at,
            names=NatCatalogNames(
                zones={item.id: item.name for item in catalog.zones},
                addresses={item.id: item.name for item in catalog.addr_objs},
                services={item.id: item.name for item in catalog.services},
            ),
        )

    @staticmethod
    def _compare(comparer: NatRulesComparer, rule: NatRuleProjection) -> NatMatch:
        if rule.ready:
            return comparer.compare(rule.target, rule.pending_snat_host)
        reason = " · ".join(dict.fromkeys([*rule.limitations, *rule.needs_mapping]))
        return NatMatch(RuleMatchStatus.MATCH_ERROR, reason=reason)

    async def prepare(self, scope_id: UUID) -> NatExecutePlan:
        plan = await self._snapshot(scope_id)
        self._save(plan)
        return plan

    def get_plan(self, plan_id: UUID) -> NatExecutePlan | None:
        plan: NatExecutePlan | None = self._cache.get(_PLAN_NAMESPACE, plan_id)
        return plan

    def _save(self, plan: NatExecutePlan) -> None:
        self._cache.set(_PLAN_NAMESPACE, plan.id, plan)

    def _require_plan(self, plan_id: UUID) -> NatExecutePlan:
        plan = self.get_plan(plan_id)
        if plan is None:
            raise ExecuteModuleNotFoundError(
                "NAT execute plan expired. Prepare a new plan."
            )
        return plan

    @contextmanager
    def _write_to_vpc(self, plan: NatExecutePlan) -> Iterator[None]:
        key = (plan.profile_id, plan.vpc_id)
        with self._guard:
            if key in self._writing:
                raise ExecuteModuleConflictError(
                    "A NAT execution is already running in this VPC."
                )
            self._writing.add(key)
        try:
            yield
        finally:
            with self._guard:
                self._writing.remove(key)

    async def execute(
        self, plan_id: UUID, conflict_push: Mapping[UUID, bool]
    ) -> NatPushBatch:
        plan = self._require_plan(plan_id)
        with self._write_to_vpc(plan):
            if plan.invalidated:
                raise ExecuteModuleConflictError("Prepare a new NAT execute plan.")
            if plan.result is not None:
                raise ExecuteModuleConflictError(
                    "NAT plan already pushed. Prepare a new plan."
                )
            conflicts = {rule.id for rule in plan.rules if rule.match.conflict}
            if conflict_push.keys() != conflicts:
                raise ExecuteModuleDomainValidationError(
                    "Choose Skip or Push for every NAT conflict."
                )
            ready = [
                rule
                for rule in plan.rules
                if rule.match.status == RuleMatchStatus.NEW
                or conflict_push.get(rule.id)
            ]
            has_mapping_skips = any(rule.mapping_skipped for rule in plan.rules)
            if not ready and not has_mapping_skips:
                raise ExecuteModuleDomainValidationError(
                    "No NAT rules selected for Push."
                )
            current = await self._snapshot(plan.scope_id)
            if current.fingerprint != plan.fingerprint:
                plan.invalidated = True
                self._save(plan)
                raise ExecuteModuleConflictError(
                    "Mapping or CSP policies changed. Prepare a new NAT execute plan."
                )
            batch = NatPushBatch(
                has_mapping_skips=has_mapping_skips,
                skipped_conflict_ids=frozenset(
                    rule_id for rule_id, push in conflict_push.items() if not push
                ),
                skipped_rules=[
                    rule.projection.target["name"]
                    for rule in plan.rules
                    if rule.match.status == RuleMatchStatus.MATCH_ERROR
                    and not conflict_push.get(rule.id)
                    and rule.projection.combined_into_rule_id is None
                ],
            )
            plan.catalog = current.catalog
            if not ready:
                plan.result = batch
                self._save(plan)
                await self._save_report(plan, batch)
                return batch
            try:
                async with self.sdwan_gateway_provider.acquire(
                    plan.profile_id, plan.vpc_id, scope_created_at=plan.scope_created_at
                ) as gateway:
                    plan.result = batch
                    self._save(plan)
                    batch.results = await self._post_policies(gateway, plan, ready)
                    self._save(plan)
                    if any(result.succeeded for result in batch.results):
                        await self._commit(gateway, plan)
            finally:
                await self._save_report(plan, batch)
            return batch

    async def _post_policies(
        self,
        gateway: ExecuteSDWANGatewayPort,
        plan: NatExecutePlan,
        ready: list[NatPlanRule],
    ) -> list[NatPushResult]:
        ranges: dict[IPv4Address, SdwanAddrObject] = {}
        results: dict[UUID, NatPushResult] = {}
        payloads: list[dict[str, SDWANCspHttpJsonValue]] = []
        submitted: list[UUID] = []
        for rule in ready:
            result, payload = await self._prepare_policy(plan, rule.projection, ranges)
            results[rule.id] = result
            if payload is not None:
                payloads.append(payload)
                submitted.append(rule.id)

        if payloads:
            try:
                created = await gateway.create_nat_policies(payloads)
            except SDWANCspHttpError as error:
                unconfirmed = isinstance(error, SDWANCspBulkUnconfirmedError)
                response = error.response if unconfirmed else None
                for rule_id in submitted:
                    results[rule_id] = replace(
                        results[rule_id],
                        error=str(error) or type(error).__name__,
                        response=response,
                        creation_unconfirmed=unconfirmed,
                    )
            else:
                for rule_id, policy_id in zip(submitted, created.ids, strict=True):
                    results[rule_id] = replace(
                        results[rule_id], response=created.raw, sdwan_rule_id=policy_id
                    )
        return [results[rule.id] for rule in ready]

    async def _prepare_policy(
        self,
        plan: NatExecutePlan,
        rule: NatRuleProjection,
        ranges: dict[IPv4Address, SdwanAddrObject],
    ) -> tuple[NatPushResult, dict[str, SDWANCspHttpJsonValue] | None]:
        rule_id = rule.source.rule.id
        name = rule.target["name"]
        payload = rule.target
        address = None
        if (host := rule.pending_snat_host) is not None:
            try:
                address = ranges.get(host)
                if address is None:
                    address = await self.ensure_single_host_range.execute(
                        profile_id=plan.profile_id, vpc_id=plan.vpc_id, host=host
                    )
                    ranges[host] = address
            except (SDWANCspHttpError, ValueError) as error:
                return (
                    NatPushResult(
                        rule_id, name, error=f"SNAT range {host}–{host}: {error}"
                    ),
                    None,
                )
            payload = {
                **payload,
                "snat": {
                    **payload["snat"],
                    "translated_address": {
                        "id": address.id,
                        "type": address.type.value,
                    },
                },
            }
        return NatPushResult(rule_id, name, snat_range=address), payload

    async def _commit(
        self, gateway: ExecuteSDWANGatewayPort, plan: NatExecutePlan
    ) -> None:
        assert plan.result is not None
        try:
            plan.result.commit_id = await gateway.commit_csp_state()
            plan.result.commit_error = None
        except Exception as error:
            plan.result.commit_error = str(error) or type(error).__name__
        finally:
            self._save(plan)

    async def retry_commit(self, plan_id: UUID) -> NatPushBatch:
        plan = self._require_plan(plan_id)
        with self._write_to_vpc(plan):
            if plan.result is None or plan.result.commit_error is None:
                raise ExecuteModuleDomainValidationError(
                    "This NAT plan has no failed Commit."
                )
            try:
                async with self.sdwan_gateway_provider.acquire(
                    plan.profile_id, plan.vpc_id, scope_created_at=plan.scope_created_at
                ) as gateway:
                    await self._commit(gateway, plan)
            finally:
                await self._save_report(plan, plan.result)
            return plan.result

    async def _save_report(self, plan: NatExecutePlan, batch: NatPushBatch) -> None:
        if not batch.can_save_report or batch.report_id is not None:
            return
        try:
            await self._reports_writer.save_report(plan, batch)
        except Exception:
            logger.exception("Failed to save NAT report for plan %s", plan.id)
        else:
            batch.report_id = plan.id
            self._save(plan)

    async def retry_save_report(self, plan_id: UUID) -> NatPushBatch:
        plan = self._require_plan(plan_id)
        with self._write_to_vpc(plan):
            if plan.result is None or not plan.result.can_save_report:
                raise ExecuteModuleDomainValidationError(
                    "This NAT plan is not ready for a report."
                )
            await self._save_report(plan, plan.result)
            return plan.result
