"""Materialize ASA NAT sections, directional matches and translation chains."""

from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from ipaddress import ip_network
from uuid import UUID

from app.modules.canonical.domain import ObjectKind
from app.modules.canonical.domain.enums import NatCoverageStatus
from app.modules.canonical.domain.interface import CanonicalInterface
from app.modules.canonical.nat.application.graph import CanonicalNatGraph
from app.modules.canonical.nat.domain import enums as nat
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.canonical.nat.domain.stage import (
    CanonicalNatRuleSet,
    CanonicalNatStage,
)
from app.modules.imports.cisco_asa.adapters.normalizer.nat_addresses import (
    ANY,
    NatAddressCatalog,
    NatEndpoint,
    address_span,
)
from app.modules.imports.cisco_asa.adapters.normalizer.nat_services import (
    NatService,
    nat_services,
    port_mapping,
)
from app.modules.imports.cisco_asa.adapters.normalizer.nat_trace import NatTraceWriter
from app.modules.imports.cisco_asa.adapters.normalizer.state import _NormalizerState
from app.modules.imports.cisco_asa.domain.parsed_config import ParsedConfig
from app.modules.imports.cisco_asa.domain.parsed_nat import AsaNatRule

_SOURCE = nat.NatTranslationSide.SOURCE
_DESTINATION = nat.NatTranslationSide.DESTINATION


@dataclass(frozen=True, slots=True)
class _Flow:
    ingress: str | None
    egress: str | None
    source: NatEndpoint
    translated_source: NatEndpoint
    destination: NatEndpoint
    translated_destination: NatEndpoint
    input_service: NatService
    output_service: NatService
    reverse: bool = False

    def reversed(self) -> "_Flow":
        return _Flow(
            self.egress,
            self.ingress,
            self.translated_destination,
            self.destination,
            self.translated_source,
            self.source,
            NatService(
                self.output_service.protocols or self.input_service.protocols,
                self.output_service.destination,
                self.output_service.source,
            ),
            NatService(
                self.input_service.protocols,
                self.input_service.destination,
                self.input_service.source,
            ),
            reverse=True,
        )


def _interfaces(
    parsed: ParsedConfig, state: _NormalizerState
) -> dict[str, CanonicalInterface]:
    zones = {zone.name: zone.id for zone in state.zones_by_key.values()}
    catalog = {
        interface.name: CanonicalInterface(
            canonical_snapshot_id=state.canonical_snapshot_id,
            interface_key=interface.name,
            name=interface.name,
            hardware_name=interface.hardware_name,
            addresses=list(interface.addresses),
            zone_id=zones.get(interface.name),
        )
        for interface in parsed.interfaces
    }
    for command in parsed.nat_rules:
        for name in (command.ingress, command.egress):
            if name and name not in catalog:
                catalog[name] = CanonicalInterface(
                    canonical_snapshot_id=state.canonical_snapshot_id,
                    interface_key=name,
                    name=name,
                    zone_id=zones.get(name),
                )
    return catalog


def _prepare(
    command: AsaNatRule, parsed: ParsedConfig, catalog: NatAddressCatalog
) -> _Flow:
    if command.error is not None:
        raise ValueError(command.error)
    if "block-allocation" in command.options:
        incompatible = {"extended", "flat", "include-reserve"} & command.options
        if incompatible or command.interface_fallback:
            raise ValueError("incompatible options on ASA PAT block allocation")
        if command.deterministic_pat_size is None and not (
            32 <= parsed.pat_block_size <= 4096
            and 1 <= parsed.pat_max_blocks_per_host <= 8
        ):
            raise ValueError("invalid ASA PAT block allocation size or host limit")
    for interface in parsed.interfaces:
        if (
            interface.name in (command.ingress, command.egress)
            and interface.address_errors
        ):
            raise ValueError(
                f"invalid NAT interface address: {interface.address_errors[0]}"
            )
    source = catalog.resolve(command.source, command.ingress)
    translated_source = catalog.resolve(
        command.mapped_source, command.egress, literal_allowed=command.owner is not None
    )
    if command.owner is not None and command.mode == "static":
        translated_source = catalog.inline_static(
            source, translated_source, command.mapped_source
        )
    before, after = nat_services(command, parsed.service_objects)
    return _Flow(
        command.ingress,
        command.egress,
        source,
        translated_source,
        catalog.resolve(command.destination, command.ingress, fqdn_allowed=True),
        catalog.resolve(command.mapped_destination, command.egress, fqdn_allowed=True),
        before,
        after,
    )


def _sort_key(
    command: AsaNatRule, catalog: NatAddressCatalog
) -> tuple[int, int, int, int, str, int]:
    if command.section != 2:
        return command.section, 0, 0, 0, "", command.line
    try:
        real = catalog.resolve(command.source, None).object
        spans = [address_span(obj) for obj in catalog.leaves(real)] if real else []
    except ValueError:
        spans = []
    count = sum(hi - lo + 1 for _, lo, hi in spans)
    smallest = min((lo for _, lo, _ in spans), default=0)
    return (
        2,
        0 if command.mode == "static" else 1,
        count,
        smallest,
        command.owner or "",
        command.line,
    )


def _is_embedded_prefix(endpoint: NatEndpoint) -> bool:
    return bool(
        endpoint.object
        and endpoint.object.cidr
        and ip_network(endpoint.object.cidr, strict=False).prefixlen <= 96
    )


def _static_mapping(
    original: NatEndpoint,
    target: NatEndpoint,
    catalog: NatAddressCatalog,
    *,
    mapped_to_real: bool,
    net_to_net: bool,
) -> nat.NatStaticMapping | None:
    if not original.object or not target.object:
        return None
    if not net_to_net:
        families = catalog.families(original), catalog.families(target)
        if families == ({4}, {6}) and _is_embedded_prefix(target):
            return nat.NatStaticMapping.EMBED_IPV4
        if families == ({6}, {4}) and _is_embedded_prefix(original):
            return nat.NatStaticMapping.EXTRACT_IPV4
    return (
        nat.NatStaticMapping.MAPPED_TO_REAL
        if mapped_to_real
        else nat.NatStaticMapping.REAL_TO_MAPPED
    )


def _translation(
    rule: CanonicalNatRule,
    side: nat.NatTranslationSide,
    original: NatEndpoint,
    target: NatEndpoint,
    catalog: NatAddressCatalog,
    *,
    ports: tuple[int | None, int | None] = (None, None),
    dynamic: bool = False,
    pat: bool = False,
    mapped_to_real: bool = False,
    net_to_net: bool = False,
) -> CanonicalNatTranslation | None:
    fixed, offset = ports
    identity = not dynamic and catalog.same(original, target)
    if identity and fixed is None and offset is None:
        return None
    if not identity and target == ANY:
        raise ValueError("NAT translation has no effective target")
    mode = (
        nat.NatAddressMode.PRESERVE
        if identity
        else nat.NatAddressMode.DYNAMIC
        if dynamic
        else nat.NatAddressMode.STATIC
    )
    address_source = nat.NatAddressSource.NONE
    static_mapping = None
    if not identity:
        if target.interface_id:
            address_source = nat.NatAddressSource.INTERFACE
        else:
            address_source = (
                nat.NatAddressSource.POOL
                if dynamic
                and target.object
                and target.object.object_kind != ObjectKind.HOST
                else nat.NatAddressSource.OBJECT
            )
        if mode == nat.NatAddressMode.STATIC:
            static_mapping = _static_mapping(
                original,
                target,
                catalog,
                mapped_to_real=mapped_to_real,
                net_to_net=net_to_net,
            )

    port_mode = nat.NatPortMode.PRESERVE
    if pat:
        port_mode = nat.NatPortMode.ALLOCATE
    elif fixed is not None:
        port_mode = nat.NatPortMode.FIXED
    elif offset is not None:
        port_mode = nat.NatPortMode.OFFSET
    return CanonicalNatTranslation(
        canonical_snapshot_id=rule.canonical_snapshot_id,
        rule_id=rule.id,
        side=side,
        position=1,
        trigger=nat.NatTranslationTrigger.ALWAYS,
        address_mode=mode,
        address_source=address_source,
        port_mode=port_mode,
        target_object_id=target.object.id if target.object and not identity else None,
        target_interface_id=target.interface_id if not identity else None,
        interface_ip_version=target.interface_family if not identity else None,
        original_address_object_id=original.object.id
        if original.object and mode == nat.NatAddressMode.STATIC
        else None,
        fixed_port=fixed,
        port_offset=offset,
        static_mapping=static_mapping,
    )


def _dynamic_targets(
    command: AsaNatRule, flow: _Flow, catalog: NatAddressCatalog
) -> list[tuple[NatEndpoint, bool, str]]:
    targets = []
    target = flow.translated_source
    if target.interface_id:
        targets.append((target, True, "mapped_source"))
    elif target.object:
        leaves = catalog.leaves(target.object)
        ranges = [leaf for leaf in leaves if leaf.object_kind == ObjectKind.RANGE]
        hosts = [leaf for leaf in leaves if leaf.object_kind == ObjectKind.HOST]
        if len(ranges) + len(hosts) != len(leaves):
            raise ValueError("dynamic NAT pool requires addresses and ranges")
        for members, label, pat in (
            (ranges, "dynamic pool", False),
            (hosts, "PAT pool", True),
        ):
            if members:
                pool = catalog.select_pool(target.object, members, label)
                targets.append((NatEndpoint(object=pool), pat, "mapped_source"))
    if command.pat_pool:
        pool_ref = catalog.resolve(command.pat_pool, flow.egress)
        if pool_ref.object is None or any(
            leaf.object_kind == ObjectKind.SUBNET
            for leaf in catalog.leaves(pool_ref.object)
        ):
            raise ValueError(
                "PAT pool requires a network object or group of hosts or ranges"
            )
        targets.append((pool_ref, True, "pat_pool"))
    if command.interface_fallback:
        targets.append(
            (
                catalog.resolve(command.interface_fallback, flow.egress),
                True,
                "interface_fallback",
            )
        )
    return targets


def _dynamic_source(
    rule: CanonicalNatRule,
    command: AsaNatRule,
    flow: _Flow,
    catalog: NatAddressCatalog,
    parsed: ParsedConfig,
) -> list[tuple[CanonicalNatTranslation, str]]:
    targets = _dynamic_targets(command, flow, catalog)
    if not targets:
        raise ValueError("dynamic NAT has no target")
    result = []
    for position, (endpoint, pat, target_field) in enumerate(targets, 1):
        row = _translation(
            rule, _SOURCE, flow.source, endpoint, catalog, dynamic=True, pat=pat
        )
        assert row is not None
        explicit_pool = target_field == "pat_pool"
        block_allocation = explicit_pool and "block-allocation" in command.options
        result.append(
            (
                replace(
                    row,
                    position=position,
                    trigger=nat.NatTranslationTrigger.ALWAYS
                    if position == 1
                    else nat.NatTranslationTrigger.POOL_EXHAUSTED,
                    pat_round_robin=explicit_pool and "round-robin" in command.options,
                    pat_extended=explicit_pool and "extended" in command.options,
                    pat_flat=explicit_pool and "flat" in command.options,
                    pat_include_reserve=explicit_pool
                    and "include-reserve" in command.options,
                    pat_block_allocation=block_allocation,
                    pat_block_assignment=nat.NatPatBlockAssignment(
                        command.deterministic_pat_algorithm
                    )
                    if explicit_pool and command.deterministic_pat_algorithm
                    else None,
                    pat_block_size=(
                        command.deterministic_pat_size or parsed.pat_block_size
                    )
                    if block_allocation
                    else None,
                    pat_max_blocks_per_host=(
                        1
                        if command.deterministic_pat_size
                        else parsed.pat_max_blocks_per_host
                    )
                    if block_allocation
                    else None,
                    allocate_port_from=1024 if block_allocation else None,
                    allocate_port_to=65535 if block_allocation else None,
                ),
                target_field,
            )
        )
    return result


def _match_families(
    flow: _Flow, catalog: NatAddressCatalog, translations: list[CanonicalNatTranslation]
) -> set[int]:
    families = catalog.families(flow.source) & catalog.families(flow.destination)
    if families == {4, 6} and flow.source == flow.destination == ANY:
        for row in translations:
            if row.trigger != nat.NatTranslationTrigger.ALWAYS:
                continue
            if row.interface_ip_version:
                families &= {row.interface_ip_version}
            elif row.target_object_id:
                families &= catalog.families(
                    NatEndpoint(
                        object=catalog.state.objects_by_id[row.target_object_id]
                    )
                )
    if not families:
        raise ValueError("NAT match has incompatible IP families")
    return families


def _port_operands(
    service: NatService,
) -> list[tuple[nat.NatOperandRole, tuple[int, int]]]:
    return [
        (role, bounds)
        for role, ranges in (
            (nat.NatOperandRole.SRC_PORT, service.source),
            (nat.NatOperandRole.DST_PORT, service.destination),
        )
        if ranges != ((0, 65535),)
        for bounds in ranges
    ]


def _operands(
    rule: CanonicalNatRule,
    flow: _Flow,
    catalog: NatAddressCatalog,
    translations: list[CanonicalNatTranslation],
) -> list[CanonicalNatRuleOperand]:
    result: list[CanonicalNatRuleOperand] = []
    positions: Counter[nat.NatOperandRole] = Counter()

    def add(
        role: nat.NatOperandRole,
        *,
        object_id: UUID | None = None,
        interface_id: UUID | None = None,
        interface_family: int | None = None,
        protocol: int | None = None,
        version: int | None = None,
        ports: tuple[int, int] | None = None,
    ) -> None:
        positions[role] += 1
        result.append(
            CanonicalNatRuleOperand(
                canonical_snapshot_id=rule.canonical_snapshot_id,
                rule_id=rule.id,
                clause_no=1,
                role=role,
                position=positions[role],
                operator=nat.NatOperandOperator.IN,
                target_object_id=object_id,
                target_interface_id=interface_id,
                interface_ip_version=interface_family,
                protocol_number=protocol,
                ip_version=version,
                port_from=ports[0] if ports else None,
                port_to=ports[1] if ports else None,
            )
        )

    if flow.ingress:
        add(
            nat.NatOperandRole.INGRESS_INTERFACE,
            interface_id=catalog.interfaces[flow.ingress].id,
        )
    if flow.egress and rule.egress_mode == nat.NatEgressMode.ROUTED:
        add(
            nat.NatOperandRole.ROUTED_EGRESS_INTERFACE,
            interface_id=catalog.interfaces[flow.egress].id,
        )
    for endpoint, object_role, interface_role in (
        (
            flow.source,
            nat.NatOperandRole.SRC_OBJECT,
            nat.NatOperandRole.SRC_INTERFACE_ADDRESS,
        ),
        (
            flow.destination,
            nat.NatOperandRole.DST_OBJECT,
            nat.NatOperandRole.DST_INTERFACE_ADDRESS,
        ),
    ):
        if endpoint.object:
            add(object_role, object_id=endpoint.object.id)
        elif endpoint.interface_id:
            add(
                interface_role,
                interface_id=endpoint.interface_id,
                interface_family=endpoint.interface_family,
            )
    families = _match_families(flow, catalog, translations)
    if len(families) == 1:
        add(nat.NatOperandRole.IP_VERSION, version=next(iter(families)))
    for protocol in flow.input_service.protocols:
        add(nat.NatOperandRole.PROTOCOL, protocol=protocol)
    for role, bounds in _port_operands(flow.input_service):
        add(role, ports=bounds)
    return result


def _rule(
    command: AsaNatRule,
    rule_set: CanonicalNatRuleSet,
    key: str,
    position: int,
    *,
    reverse: CanonicalNatRule | None = None,
) -> CanonicalNatRule:
    match_side = None
    if command.section == 2:
        match_side = _DESTINATION if reverse else _SOURCE
    return CanonicalNatRule(
        canonical_snapshot_id=rule_set.canonical_snapshot_id,
        rule_set_id=rule_set.id,
        rule_key=f"{key}:reverse" if reverse else key,
        position=position,
        name=command.owner or f"ASA NAT section {command.section}, line {command.line}",
        description=command.description,
        enabled="inactive" not in command.options,
        normalization_status=nat.NatNormalizationStatus.RESOLVED,
        match_mode=nat.NatMatchMode.ALL,
        action=nat.NatAction.NO_TRANSLATION,
        egress_mode=nat.NatEgressMode.ROUTED,
        reverse_of_rule_id=reverse.id if reverse else None,
        match_side=match_side,
        dns_rewrite="dns" in command.options,
    )


def _fill(
    rule: CanonicalNatRule,
    command: AsaNatRule,
    flow: _Flow,
    parsed: ParsedConfig,
    catalog: NatAddressCatalog,
) -> tuple[
    CanonicalNatRule,
    list[CanonicalNatRuleOperand],
    list[tuple[CanonicalNatTranslation, str]],
]:
    identity = (
        command.mode == "static"
        and catalog.same(flow.source, flow.translated_source)
        and catalog.same(flow.destination, flow.translated_destination)
        and flow.input_service == flow.output_service
    )
    old_identity = parsed.asa_version is not None and parsed.asa_version < (8, 4, 2)
    bridge = any(
        interface.bridge_group is not None and interface.name == flow.egress
        for interface in parsed.interfaces
    )
    divert = parsed.transparent or bridge or flow.destination != ANY or identity
    if (
        flow.egress
        and divert
        and "route-lookup" not in command.options
        and not (identity and old_identity)
    ):
        rule.egress_mode = nat.NatEgressMode.OVERRIDE
        rule.egress_override_interface_id = catalog.interfaces[flow.egress].id
    if command.mode == "static" and not flow.reverse:
        rule.proxy_arp_mode = (
            nat.NatProxyArpMode.DISABLED
            if "no-proxy-arp" in command.options or (identity and old_identity)
            else nat.NatProxyArpMode.ENABLED
        )
    rows = []
    if command.mode == "dynamic":
        rows.extend(_dynamic_source(rule, command, flow, catalog, parsed))
    else:
        source = _translation(
            rule,
            _SOURCE,
            flow.source,
            flow.translated_source,
            catalog,
            ports=port_mapping(flow.input_service.source, flow.output_service.source),
            net_to_net="net-to-net" in command.options,
        )
        if source:
            rows.append(
                (source, "mapped_destination" if flow.reverse else "mapped_source")
            )
    destination = _translation(
        rule,
        _DESTINATION,
        flow.destination,
        flow.translated_destination,
        catalog,
        ports=port_mapping(
            flow.input_service.destination, flow.output_service.destination
        ),
        mapped_to_real=True,
        net_to_net="net-to-net" in command.options,
    )
    if destination:
        rows.append(
            (destination, "real_source" if flow.reverse else "real_destination")
        )
    operands = _operands(rule, flow, catalog, [row for row, _ in rows])
    if operands:
        rule.match_mode = nat.NatMatchMode.OPERANDS
    if rows:
        rule.action = nat.NatAction.TRANSLATE
    return rule, operands, rows


def _section_sets(
    graph: CanonicalNatGraph, snapshot_id: UUID
) -> dict[int, CanonicalNatRuleSet]:
    sets = {}
    for section in (1, 2, 3):
        stage = CanonicalNatStage(
            canonical_snapshot_id=snapshot_id,
            stage_key=f"asa:{section}",
            position=section,
            evaluation_point=nat.NatEvaluationPoint.COMBINED,
            packet_basis=nat.NatPacketBasis.ORIGINAL,
            egress_basis=nat.NatEgressBasis.CURRENT_ROUTE
            if section == 2
            else nat.NatEgressBasis.ORIGINAL_ROUTE,
            set_selection=nat.NatSetSelection.SINGLE,
            on_match=nat.NatOnMatch.FINISH_NAT,
            rule_evaluation=nat.NatRuleEvaluation.INDEPENDENT_SIDES
            if section == 2
            else nat.NatRuleEvaluation.FIRST_MATCH,
        )
        graph.stages.append(stage)
        rule_set = CanonicalNatRuleSet(
            canonical_snapshot_id=snapshot_id,
            stage_id=stage.id,
            set_key=f"asa:{section}",
            selection_rank=1,
        )
        graph.rule_sets.append(rule_set)
        sets[section] = rule_set
    return sets


def _modern_commands(
    parsed: ParsedConfig, state: _NormalizerState
) -> tuple[NatCoverageStatus, list[AsaNatRule]]:
    legacy = [command for command in parsed.nat_rules if command.section == 0]
    commands = [command for command in parsed.nat_rules if command.section != 0]
    for command in legacy:
        state.emit_issue(
            entity_type="nat_rule",
            issue_code="nat_legacy_syntax",
            message="Legacy ASA NAT syntax",
            source_line_start=command.line,
            source_line_end=command.line,
            source_fragment=command.text,
        )
    legacy_version = bool(parsed.asa_version and parsed.asa_version < (8, 3))
    if legacy_version and not legacy:
        version_source = parsed.nat_settings.get("asa_version")
        state.emit_issue(
            entity_type="nat_rule",
            issue_code="nat_legacy_version",
            message="ASA versions before 8.3 use legacy NAT syntax",
            source_line_start=version_source.line if version_source else None,
            source_fragment=version_source.text if version_source else None,
        )
    if legacy or legacy_version:
        mode = NatCoverageStatus.PARTIAL if commands else NatCoverageStatus.UNSUPPORTED
        return mode, commands
    return NatCoverageStatus.COMPLETE, commands


def materialize_nat(parsed: ParsedConfig, state: _NormalizerState) -> CanonicalNatGraph:
    coverage, commands = _modern_commands(parsed, state)
    graph = CanonicalNatGraph(coverage_status=coverage)
    catalog = NatAddressCatalog(state, _interfaces(parsed, state))
    graph.interfaces.extend(catalog.interfaces.values())
    if graph.coverage_status == NatCoverageStatus.UNSUPPORTED:
        return graph

    trace = NatTraceWriter(parsed, catalog)
    sets = _section_sets(graph, state.canonical_snapshot_id)
    positions: Counter[int] = Counter()
    explicit_positions: Counter[int] = Counter()
    occurrences: Counter[tuple[int, str]] = Counter()
    for command in sorted(commands, key=lambda command: _sort_key(command, catalog)):
        section = command.section
        rule_set = sets[section]
        signature = sha256(
            repr((command.owner, command.text.split())).encode()
        ).hexdigest()
        occurrences[section, signature] += 1
        key = f"asa:nat:{section}:{signature}:{occurrences[section, signature]}"
        positions[section] += 1
        rule = _rule(command, rule_set, key, positions[section])
        try:
            if command.sequence is not None:
                if command.sequence <= explicit_positions[section]:
                    raise ValueError(
                        "explicit NAT line number conflicts with running-config order"
                    )
                explicit_positions[section] = command.sequence
            flow = _prepare(command, parsed, catalog)
            rows = [_fill(rule, command, flow, parsed, catalog)]
            if command.mode == "static" and "unidirectional" not in command.options:
                reverse = _rule(
                    command,
                    rule_set,
                    key,
                    positions[section] + 1,
                    reverse=rule,
                )
                rows.append(_fill(reverse, command, flow.reversed(), parsed, catalog))
                positions[section] += 1
        except ValueError as exc:
            graph.coverage_status = NatCoverageStatus.PARTIAL
            state.emit_issue(
                entity_type="nat_rule",
                entity_key=key,
                issue_code="nat_unresolved",
                message=str(exc),
                source_line_start=command.line,
                source_line_end=command.line,
                source_fragment=command.text,
            )
            rule = _rule(command, rule_set, key, positions[section])
            rule.normalization_status = nat.NatNormalizationStatus.UNRESOLVED
            rule.match_mode = nat.NatMatchMode.OPERANDS
            rows = [(rule, [], [])]
        for item, operands, translations in rows:
            graph.rules.append(item)
            graph.operands.extend(operands)
            graph.translations.extend(row for row, _ in translations)
            trace.write(command, item, operands, translations)
    return graph
