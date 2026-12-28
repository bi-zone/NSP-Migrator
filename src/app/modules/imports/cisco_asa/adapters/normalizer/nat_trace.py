"""Write source evidence for ASA NAT rules after successful materialization."""

from collections.abc import Iterable
from uuid import UUID

from app.modules.canonical.nat.domain.enums import (
    NatNormalizationStatus,
    NatOperandRole,
    NatPortMode,
    NatTranslationSide,
    NatTranslationTrigger,
)
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.imports.cisco_asa.adapters.normalizer.nat_addresses import (
    NatAddressCatalog,
)
from app.modules.imports.cisco_asa.domain.parsed_config import ParsedConfig
from app.modules.imports.cisco_asa.domain.parsed_nat import AsaNatRule, AsaNatSource
from app.modules.trace.domain.enums import TraceCanonicalKind
from app.modules.trace.domain.record import TraceRawToCanonicalRecord

_RULE = TraceCanonicalKind.NAT_RULE
_OPERAND = TraceCanonicalKind.NAT_RULE_OPERAND
_TRANSLATION = TraceCanonicalKind.NAT_TRANSLATION
_PAT_FLAGS = ("round-robin", "extended", "flat", "include-reserve", "block-allocation")


class NatTraceWriter:
    def __init__(self, parsed: ParsedConfig, catalog: NatAddressCatalog) -> None:
        self.parsed = parsed
        self.catalog = catalog
        self.state = catalog.state
        self.interfaces = {item.name: item.nat_sources for item in parsed.interfaces}
        self.definitions = {
            record.canonical_id: record
            for record in self.state.trace_records
            if record.canonical_kind == TraceCanonicalKind.OBJECT
            and record.canonical_role == "header"
        }

    def _emit(
        self,
        kind: TraceCanonicalKind,
        identity: UUID,
        role: str,
        source: AsaNatSource,
        *,
        note: str | None = None,
        end: int | None = None,
    ) -> None:
        self.state.emit_trace(
            line_start=source.line,
            line_end=end if end is not None else source.line,
            source_fragment=source.text,
            canonical_kind=kind,
            canonical_id=identity,
            canonical_role=role,
            note=note,
        )

    def _parts(
        self,
        command: AsaNatRule,
        kind: TraceCanonicalKind,
        identity: UUID,
        fields: Iterable[str],
        *,
        note: str | None = None,
    ) -> None:
        for field in fields:
            source = command.fragments.get(field)
            if source is not None:
                self._emit(kind, identity, field, source, note=note)

    def _operand(
        self,
        command: AsaNatRule,
        row: CanonicalNatRuleOperand,
        reverse: bool,
        ip_fields: tuple[str, ...],
    ) -> None:
        source, destination = (
            ("real_destination", "mapped_source")
            if reverse
            else ("real_source", "mapped_destination")
        )
        fields: tuple[str, ...]
        match row.role:
            case NatOperandRole.INGRESS_INTERFACE:
                fields = ("egress" if reverse else "ingress",)
            case NatOperandRole.ROUTED_EGRESS_INTERFACE:
                fields = ("ingress" if reverse else "egress",)
            case NatOperandRole.SRC_OBJECT | NatOperandRole.SRC_INTERFACE_ADDRESS:
                fields = (source,)
            case NatOperandRole.DST_OBJECT | NatOperandRole.DST_INTERFACE_ADDRESS:
                fields = (destination,)
            case NatOperandRole.IP_VERSION:
                self._parts(
                    command,
                    _OPERAND,
                    row.id,
                    ip_fields,
                    note="IP version inferred from the effective address or interface.",
                )
                return
            case NatOperandRole.PROTOCOL:
                service_field = (
                    "service_after"
                    if reverse
                    and command.service
                    and command.service[-1].lower() != "any"
                    else "service_before"
                )
                fields = ("protocol" if command.owner else service_field,)
            case _:
                fields = ("service_after" if reverse else "service_before",)
        self._parts(command, _OPERAND, row.id, fields)

    def _translation(
        self,
        command: AsaNatRule,
        row: CanonicalNatTranslation,
        target: str,
        reverse: bool,
    ) -> None:
        if row.side == NatTranslationSide.SOURCE:
            original = "real_destination" if reverse else "real_source"
        else:
            original = "mapped_source" if reverse else "mapped_destination"
        self._parts(command, _TRANSLATION, row.id, (original,))
        self._parts(
            command,
            _TRANSLATION,
            row.id,
            (target,),
            note="Used when an earlier translation target is exhausted."
            if row.trigger == NatTranslationTrigger.POOL_EXHAUSTED
            else None,
        )
        if row.port_mode in (NatPortMode.FIXED, NatPortMode.OFFSET):
            self._parts(
                command,
                _TRANSLATION,
                row.id,
                ("protocol", "service_before", "service_after"),
            )
        if row.port_mode == NatPortMode.ALLOCATE:
            self._parts(
                command,
                _TRANSLATION,
                row.id,
                ("source_mode",),
                note="PAT allocates a source port from the selected target.",
            )
        if target == "pat_pool":
            self._parts(command, _TRANSLATION, row.id, (*_PAT_FLAGS, "deterministic"))
        if row.pat_block_allocation and command.deterministic_pat_size is None:
            for setting, value in (
                ("size", row.pat_block_size),
                ("maximum-per-host", row.pat_max_blocks_per_host),
            ):
                source = self.parsed.nat_settings.get(setting)
                if source is not None:
                    self._emit(
                        _TRANSLATION, row.id, "pat_setting", source, note=setting
                    )
                else:
                    self._parts(
                        command,
                        _TRANSLATION,
                        row.id,
                        ("block-allocation",),
                        note=f"ASA default {setting}: {value}.",
                    )

    def _object_definitions(
        self, object_ids: Iterable[UUID]
    ) -> Iterable[TraceRawToCanonicalRecord]:
        pending = list(object_ids)
        seen: set[UUID] = set()
        while pending:
            identity = pending.pop()
            if identity in seen:
                continue
            seen.add(identity)
            pending.extend(self.catalog.members.get(identity, ()))
            definition = self.definitions.get(identity)
            if definition and definition.source_fragment:
                yield definition

    def _definitions_for_rule(
        self, command: AsaNatRule, rule: CanonicalNatRule
    ) -> None:
        keys = [
            f"addr:{ref.value}"
            for ref in (
                command.source,
                command.mapped_source,
                command.destination,
                command.mapped_destination,
                command.pat_pool,
            )
            if ref is not None and ref.interface_family is None and ref.value != "any"
        ]
        if command.owner is None:
            keys.extend(
                f"service:{name}" for name in command.service if name.lower() != "any"
            )
        objects = self.state.objects_by_key
        aliases = self.parsed.nat_aliases
        inline_target = command.fragments.get("mapped_source")
        alias_names = {inline_target.text} if command.owner and inline_target else set()
        for record in self._object_definitions(
            objects[key].object_id for key in keys if key in objects
        ):
            assert record.source_fragment is not None
            obj = self.state.objects_by_id[record.canonical_id]
            self._emit(
                _RULE,
                rule.id,
                "definition",
                AsaNatSource(record.source_line_start, record.source_fragment),
                note=obj.name or obj.object_key,
                end=record.source_line_end,
            )
            for line in record.source_fragment.splitlines()[1:]:
                alias_names.update(_alias_candidates(line))
        for name in sorted(alias_names & aliases.keys()):
            self._emit(
                _RULE,
                rule.id,
                "definition",
                aliases[name],
                note=f"Address alias {name}",
            )
        for interface_name in dict.fromkeys((command.ingress, command.egress)):
            if interface_name is None:
                continue
            for part in self.interfaces.get(interface_name, ()):
                self._emit(
                    _RULE,
                    rule.id,
                    "definition",
                    part,
                    note=f"Interface {interface_name}",
                )

    def write(
        self,
        command: AsaNatRule,
        rule: CanonicalNatRule,
        operands: list[CanonicalNatRuleOperand],
        translations: list[tuple[CanonicalNatTranslation, str]],
    ) -> None:
        reverse = rule.reverse_of_rule_id is not None
        self._emit(
            _RULE,
            rule.id,
            "reverse" if reverse else "forward",
            AsaNatSource(command.line, command.text),
            note=f"ASA NAT section {command.section}",
        )
        egress = "ingress" if reverse else "egress"
        for field, part in command.fragments.items():
            note = None
            if field == egress and rule.egress_override_interface_id is not None:
                note = "NAT overrides the outgoing interface."
            if (
                field == "source_mode"
                and rule.proxy_arp_mode
                and "no-proxy-arp" not in command.options
            ):
                note = f"ASA static NAT default: proxy ARP {rule.proxy_arp_mode.value}."
            self._emit(_RULE, rule.id, field, part, note=note)
        if rule.normalization_status == NatNormalizationStatus.RESOLVED:
            for setting, note in (
                ("transparent", "Transparent mode influences interface selection."),
                ("asa_version", "ASA version influences static NAT defaults."),
            ):
                source = self.parsed.nat_settings.get(setting)
                if source is not None and (
                    setting == "transparent" or command.mode == "static"
                ):
                    self._emit(_RULE, rule.id, "definition", source, note=note)
        self._definitions_for_rule(command, rule)
        ip_fields = _ip_fields(operands, translations, reverse)
        for operand in operands:
            self._operand(command, operand, reverse, ip_fields)
        for translation, target in translations:
            self._translation(command, translation, target, reverse)


def _ip_fields(
    operands: list[CanonicalNatRuleOperand],
    translations: list[tuple[CanonicalNatTranslation, str]],
    reverse: bool,
) -> tuple[str, ...]:
    source = "real_destination" if reverse else "real_source"
    destination = "mapped_source" if reverse else "mapped_destination"
    fields = {
        NatOperandRole.SRC_OBJECT: source,
        NatOperandRole.SRC_INTERFACE_ADDRESS: source,
        NatOperandRole.DST_OBJECT: destination,
        NatOperandRole.DST_INTERFACE_ADDRESS: destination,
    }
    address_fields = tuple(fields[row.role] for row in operands if row.role in fields)
    return address_fields or tuple(
        target
        for row, target in translations
        if row.trigger == NatTranslationTrigger.ALWAYS
    )


def _alias_candidates(line: str) -> list[str]:
    match line.split():
        case [command, address, *_] if command.lower() in {"host", "subnet"}:
            return [address.split("/", 1)[0]]
        case [command, start, end, *_] if command.lower() == "range":
            return [start, end]
        case [command, kind, address] if (
            command.lower() == "network-object" and kind.lower() == "host"
        ):
            return [address]
        case [command, address, *_] if (
            command.lower() == "network-object" and address.lower() != "object"
        ):
            return [address.split("/", 1)[0]]
        case _:
            return []
