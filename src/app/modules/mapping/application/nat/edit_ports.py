from dataclasses import dataclass
from uuid import UUID

from app.modules.mapping.application.nat.policy import parse_snat_ports
from app.modules.mapping.application.nat.projection import (
    GetNatMappingProjectionUseCase,
)
from app.modules.mapping.domain.exceptions import MappingModuleDomainValidationError
from app.modules.mapping.ports.nat_scope import NatMappingScopeRepositoryPort


@dataclass(frozen=True, slots=True)
class SetNatRulePatPorts:
    scope_id: UUID
    rule_id: UUID
    value: str


class EditNatRuleMappingUseCase:
    def __init__(
        self,
        repository: NatMappingScopeRepositoryPort,
        projection: GetNatMappingProjectionUseCase,
    ) -> None:
        self.repository = repository
        self.projection = projection

    async def execute(self, command: SetNatRulePatPorts) -> None:
        projection = await self.projection.execute(command.scope_id)
        rule = next(
            (row for row in projection.rules if row.source.rule.id == command.rule_id),
            None,
        )
        if rule is None or not rule.can_edit_snat_ports:
            raise MappingModuleDomainValidationError(
                "This rule does not allow an SNAT translated source port"
            )
        await self.repository.set_snat_pat_ports(
            command.scope_id, command.rule_id, parse_snat_ports(command.value)
        )
