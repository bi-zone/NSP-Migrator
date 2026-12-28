from dataclasses import dataclass
from uuid import UUID

import streamlit as st

from app.core.errors import AppError
from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpError
from app.integrations.sdwan_csp_api.gateways.enums import SdwanDeviceObjectType
from app.integrations.sdwan_csp_api.gateways.models import SdwanDeviceObject
from app.modules.mapping.application.discover_allowed_vpcs import (
    DiscoverAllowedVpcsQuery,
)
from app.modules.mapping.application.get_sdwan_targets import GetSdwanTargetsQuery
from app.modules.mapping.application.nat.policy import (
    nat_target_has_local_priority,
)
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.settings.csp_profiles.application.list_profiles import (
    ListProfilesQuery,
)
from streamlit_app.services.use_cases import (
    get_csp_profiles,
    get_discover_allowed_vpcs,
    get_sdwan_targets,
    run_async,
)


@dataclass(frozen=True, slots=True)
class MigrationSetup:
    name: str
    csp_profile_id: UUID
    vpc_id: str
    target_id: str
    priority: MappingScopeRulesPriority


@st.cache_data(ttl=60)
def _load_targets(profile_id: UUID, vpc_id: str) -> list[SdwanDeviceObject]:
    return run_async(
        get_sdwan_targets().execute(GetSdwanTargetsQuery(profile_id, vpc_id))
    ).targets


def _choose_profile_and_vpc(key: str) -> tuple[UUID, str] | None:
    profiles = run_async(
        get_csp_profiles().execute(query=ListProfilesQuery(active_only=True))
    ).profiles
    if not profiles:
        st.warning("Create a CSP profile in Settings first.")
        return None

    profile_by_id = {profile.id: profile for profile in profiles}
    profile_id = st.selectbox(
        "CSP profile",
        list(profile_by_id),
        format_func=lambda item: profile_by_id[item].name,
        key=f"{key}_profile",
    )
    if profile_id is None:
        return None
    try:
        vpcs = run_async(
            get_discover_allowed_vpcs().execute(DiscoverAllowedVpcsQuery(profile_id))
        ).vpcs
    except (AppError, SDWANCspHttpError) as error:
        st.error(f"Could not load allowed VPCs: {error}")
        return None
    if not vpcs:
        st.warning("Selected profile has no allowed VPCs.")
        return None

    vpc_by_id = {vpc.vpc_id: vpc for vpc in vpcs}
    vpc_id = st.selectbox(
        "VPC",
        list(vpc_by_id),
        format_func=lambda item: (
            f"{vpc_by_id[item].project_name} ({vpc_by_id[item].customer_name})"
            if vpc_by_id[item].project_name and vpc_by_id[item].customer_name
            else item
        ),
        key=f"{key}_{profile_id}_vpc",
    )
    if vpc_id is None:
        return None
    return profile_id, vpc_id


def render_migration_setup(
    *,
    key: str,
    selected_count: int,
    nat: bool = False,
    initial_name: str = "",
    initial_target_id: str | None = None,
) -> MigrationSetup | None:
    st.markdown("### Migration setup")
    if not selected_count:
        st.info("Select rules in the table to enable migration.")

    destination = _choose_profile_and_vpc(key)
    if destination is None:
        return None
    profile_id, vpc_id = destination
    try:
        targets = _load_targets(profile_id, vpc_id)
    except (AppError, SDWANCspHttpError) as error:
        st.error(f"Could not load Install On targets: {error}")
        return None
    if not targets:
        st.warning("No SD-WAN targets available for Install On.")
        return None

    target_by_id = {target.dev_obj_id: target for target in targets}
    target_ids = list(target_by_id)
    name = st.text_input(
        "Migration name", value=initial_name, key=f"{key}_name"
    ).strip()
    target_id = st.selectbox(
        "Install On",
        target_ids,
        index=target_ids.index(initial_target_id)
        if initial_target_id in target_by_id
        else None,
        format_func=lambda item: (
            f"{target_by_id[item].name} | {target_by_id[item].type.value.upper()} | {item}"
        ),
        key=f"{key}_{profile_id}_{vpc_id}_target",
    )

    target = target_by_id.get(target_id) if target_id is not None else None
    priority = _render_priority(key, target, nat)

    if not st.button(
        "Prepare NAT mapping" if nat else "Generate rules",
        type="primary",
        disabled=not (selected_count and target_id and priority),
        key=f"{key}_submit",
    ):
        return None
    if not name:
        st.error("Migration name is required.")
        return None
    if not target_id or priority is None:
        return None
    return MigrationSetup(name, profile_id, vpc_id, target_id, priority)


def _render_priority(
    key: str, target: SdwanDeviceObject | None, nat: bool
) -> MappingScopeRulesPriority | None:
    group = target is not None and (
        not nat_target_has_local_priority(target.type, is_cluster=target.is_cluster)
        if nat
        else target.type == SdwanDeviceObjectType.GROUP
    )
    if group:
        return st.selectbox(
            "Policies priority placement (for GROUP only)",
            [MappingScopeRulesPriority.PRE, MappingScopeRulesPriority.POST],
            index=1,
            key=f"{key}_priority",
            format_func=lambda item: item.value.upper(),
        )
    if nat:
        st.caption("Policy priority · LOCAL")
    return MappingScopeRulesPriority.LOCAL
