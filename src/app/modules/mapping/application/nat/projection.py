from uuid import UUID

from app.integrations.sdwan_csp_api.gateways.models import SdwanFullCatalog
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleDetailDTO,
)
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatMatchMode,
    NatNormalizationStatus,
    NatTranslationSide,
)
from app.modules.mapping.application.nat.bidirectional import (
    can_combine_bidirectional,
)
from app.modules.mapping.application.nat.catalog import NatCatalogResolution
from app.modules.mapping.application.nat.conditions import NatConditionsProjection
from app.modules.mapping.application.nat.models import (
    NatConditions,
    NatMappingProjection,
    NatRewrite,
    NatRuleProjection,
)
from app.modules.mapping.application.nat.policy import (
    validate_target_policy,
)
from app.modules.mapping.application.nat.translations import (
    NatTranslationProjection,
)
from app.modules.mapping.domain.entities import MappingEntityResult
from app.modules.mapping.domain.exceptions import MappingModuleNotFoundError
from app.modules.mapping.domain.nat_scope import NatMappingScope
from app.modules.mapping.ports.gateways import MappingSDWANGatewayProviderPort
from app.modules.mapping.ports.nat_scope import NatMappingScopeRepositoryPort
from app.modules.mapping.ports.repositories import MappingRepositoryPort


class GetNatMappingProjectionUseCase:
    def __init__(
        self,
        nat_repo: NatMappingScopeRepositoryPort,
        mapping_repo: MappingRepositoryPort,
        gateway_provider: MappingSDWANGatewayProviderPort,
    ) -> None:
        self.nat_repo = nat_repo
        self.mapping_repo = mapping_repo
        self.gateway_provider = gateway_provider

    async def execute(self, scope_id: UUID) -> NatMappingProjection:
        projection, _ = await self.load_with_catalog(scope_id)
        return projection

    async def load_with_catalog(
        self, scope_id: UUID
    ) -> tuple[NatMappingProjection, SdwanFullCatalog]:
        scope = await self.nat_repo.get_scope_by_id(scope_id)
        if scope is None:
            raise MappingModuleNotFoundError(f"NAT mapping scope {scope_id} not found")
        async with self.gateway_provider.acquire(
            scope.csp_profile_id, scope.vpc_id, scope_created_at=scope.created_at
        ) as gateway:
            gateway.require_nat_support()
            catalog = await gateway.get_sdwan_full_catalog()
        results = await self.mapping_repo.list_results(
            scope_id=scope_id, with_candidates=True
        )
        return build_nat_mapping_projection(scope, results, catalog), catalog


def build_nat_mapping_projection(
    scope: NatMappingScope,
    results: list[MappingEntityResult],
    catalog: SdwanFullCatalog,
) -> NatMappingProjection:
    builder = _ProjectionBuilder(scope, results, catalog)
    rules = [builder.rule(source) for source in scope.source_rules]
    by_id = {item.source.rule.id: item for item in rules}
    for item in rules:
        rule = item.source.rule
        origin = rule.reverse_of_rule_id or rule.id
        if origin not in builder.split_origins:
            continue
        reverse = builder.reverse_by_origin.get(origin)
        if rule.reverse_of_rule_id is not None:
            direction, other = "Reverse", "Forward"
            partner = by_id.get(origin)
        else:
            direction, other = "Forward", "Reverse"
            partner = by_id.get(reverse.rule.id) if reverse else None
        item.target["name"] = f"{rule.name} ({direction})"
        if item.ready and (partner is None or not partner.ready):
            cause = "не выбрано" if partner is None else "не сопоставлено"
            item.pair_warning = (
                f"Частичная миграция. Готово только направление {direction}. "
                f"Направление {other} {cause} и не будет отправлено."
            )
    return NatMappingProjection(scope, rules)


class _ProjectionBuilder:
    def __init__(
        self,
        scope: NatMappingScope,
        results: list[MappingEntityResult],
        catalog: SdwanFullCatalog,
    ) -> None:
        self.scope = scope
        self.catalog = NatCatalogResolution(scope, results, catalog)
        self.conditions = NatConditionsProjection(self.catalog)
        rules_by_id = {detail.rule.id: detail for detail in scope.source_rules}
        self.reverse_by_origin = {
            detail.rule.reverse_of_rule_id: detail
            for detail in scope.source_rules
            if detail.rule.reverse_of_rule_id is not None
        }

        self.combined_origins = {
            origin
            for origin, reverse in self.reverse_by_origin.items()
            if origin in rules_by_id
            and can_combine_bidirectional(rules_by_id[origin], reverse)
        }
        self.split_origins = (
            scope.reverse_origin_ids | self.reverse_by_origin.keys()
        ) - self.combined_origins

        self.translations = NatTranslationProjection(
            self.catalog, self.split_origins | self.combined_origins
        )

    def rule(self, source: CanonicalNatRuleDetailDTO) -> NatRuleProjection:
        rule = source.rule
        draft = NatRuleProjection(
            source,
            {
                "kind": "nat",
                "name": rule.name,
                "description": rule.description or "",
                "tags": [],
                "activated": rule.enabled,
                "parent": self.scope.sdwan_target_id,
                "priority": self.scope.rules_priority.value,
                "policy_position": {"position": "tail"},
            },
        )
        origin = rule.reverse_of_rule_id or rule.id
        bidirectional = origin in self.combined_origins
        if bidirectional and rule.reverse_of_rule_id is not None:
            draft.combined_into_rule_id = origin
            return draft

        self._rule_limitations(draft)
        conditions = self.conditions.project(draft, bidirectional=bidirectional)
        with draft.track_field("snat"):
            snat = self.translations.project(
                draft, NatTranslationSide.SOURCE, conditions
            )
        with draft.track_field("dnat"):
            dnat = self.translations.project(
                draft, NatTranslationSide.DESTINATION, conditions
            )
        nat_type, snat, dnat = self._policy_type(draft, snat, dnat)
        if bidirectional:
            nat_type = "bidir"
        validate_target_policy(
            self.scope, self.catalog.zones, draft, conditions, nat_type, snat, dnat
        )
        if nat_type == "twice" and dnat is not None:
            self._post_dnat_match(draft, conditions, dnat)
        draft.target.update(conditions.as_payload())
        if nat_type is not None:
            draft.target["nat_type"] = nat_type
        if snat is not None:
            draft.target["snat"] = snat.as_payload()
        if dnat is not None:
            draft.target["dnat"] = dnat.as_payload(
                include_empty_ports=(
                    nat_type == "twice"
                    and dnat.mode == "static"
                    and "dnat" not in draft.field_issues
                )
            )
        return draft

    def _rule_limitations(self, draft: NatRuleProjection) -> None:
        rule = draft.source.rule
        for applies, message in (
            (
                rule.normalization_status != NatNormalizationStatus.RESOLVED,
                "Мигратор не смог полностью разобрать правило ASA. Проверьте исходную строку в Trace.",
            ),
            (
                rule.match_mode == NatMatchMode.OPERANDS and not draft.source.operands,
                "Мигратор не нашёл условия отбора пакетов в правиле Canonical.",
            ),
            (
                rule.dns_rewrite,
                "Мигратор не поддерживает изменение DNS-ответов из правила ASA.",
            ),
            (
                len({row.clause_no for row in draft.source.operands}) > 1,
                "Мигратор не может объединить несколько альтернативных условий в одну политику CSP.",
            ),
        ):
            if applies:
                draft.limitations.append(message)

    @staticmethod
    def _policy_type(
        draft: NatRuleProjection,
        snat: NatRewrite | None,
        dnat: NatRewrite | None,
    ) -> tuple[str | None, NatRewrite | None, NatRewrite | None]:
        if snat is None and dnat is None:
            if draft.source.rule.action != NatAction.NO_TRANSLATION:
                draft.limitations.append(
                    "В Canonical нет данных о требуемой трансляции."
                )
                return None, None, None
            unchanged = NatRewrite("no_translation")
            match draft.source.rule.match_side:
                case NatTranslationSide.SOURCE:
                    return "snat", unchanged, None
                case NatTranslationSide.DESTINATION:
                    return "dnat", None, unchanged
                case _:
                    return "twice", unchanged, unchanged
        if snat is None:
            return "dnat", None, dnat
        if dnat is None:
            return "snat", snat, None
        return "twice", snat, dnat

    @staticmethod
    def _post_dnat_match(
        draft: NatRuleProjection, conditions: NatConditions, dnat: NatRewrite
    ) -> None:
        port = dnat.ports[0] if dnat.ports is not None else None
        draft.after_dnat = {
            "destination_address": (
                conditions.dst_addresses
                if dnat.mode == "no_translation"
                else [dnat.address]
                if dnat.address is not None
                else []
            ),
            "service": conditions.service_ids if port is None else None,
            "destination_port": port,
        }
