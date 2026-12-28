from dependency_injector import providers
from dependency_injector.containers import DeclarativeContainer

from app.modules.canonical.nat.adapters.db.uow import CanonicalNatUoW
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rule import (
    GetCanonicalNatRuleUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rules import (
    GetCanonicalNatRulesUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_nat_mapping_selection import (
    GetNatMappingSelectionUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_rule_set_catalog import (
    GetCanonicalNatRuleSetsUseCase,
    GetCanonicalNatRuleSetUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_selected_nat_rule_ids import (
    GetSelectedNatRuleIdsUseCase,
)
from app.modules.canonical.nat.application.use_cases.get_stage_catalog import (
    GetCanonicalNatStagesUseCase,
    GetCanonicalNatStageUseCase,
)
from app.modules.canonical.nat.application.use_cases.save_canonical_nat import (
    SaveCanonicalNatUseCase,
)


class CanonicalNatModuleContainer(DeclarativeContainer):
    session_factory: providers.Dependency = providers.Dependency()
    uow = providers.Factory(CanonicalNatUoW, session_factory=session_factory)

    get_stages_use_case = providers.Factory(GetCanonicalNatStagesUseCase, uow=uow)
    get_stage_use_case = providers.Factory(GetCanonicalNatStageUseCase, uow=uow)
    get_rule_sets_use_case = providers.Factory(GetCanonicalNatRuleSetsUseCase, uow=uow)
    get_rule_set_use_case = providers.Factory(GetCanonicalNatRuleSetUseCase, uow=uow)
    get_rules_use_case = providers.Factory(GetCanonicalNatRulesUseCase, uow=uow)
    get_selected_rule_ids_use_case = providers.Factory(
        GetSelectedNatRuleIdsUseCase, uow=uow
    )
    get_mapping_selection_use_case = providers.Factory(
        GetNatMappingSelectionUseCase, uow=uow
    )
    get_rule_use_case = providers.Factory(GetCanonicalNatRuleUseCase, uow=uow)
    save_canonical_nat_use_case = providers.Factory(SaveCanonicalNatUseCase, uow=uow)
