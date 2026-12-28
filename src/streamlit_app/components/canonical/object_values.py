from app.modules.canonical.domain.enums import ObjectKind


def object_kind_label(obj) -> str:
    if obj is None:
        return "unknown"
    kind = getattr(obj, "object_kind", None)
    if kind is None:
        return "unknown"
    return kind.value if isinstance(kind, ObjectKind) else str(kind)


def object_value_summary(obj) -> str:
    """Human-readable leaf payload (cidr/fqdn/ports) for inspector cards."""
    if obj is None:
        return "—"
    if obj.cidr:
        return obj.cidr
    if obj.fqdn:
        return obj.fqdn
    if obj.range_start and obj.range_end:
        return f"{obj.range_start}–{obj.range_end}"
    if obj.protocol:
        port = ""
        if obj.port_from is not None:
            if obj.port_to is not None and obj.port_to != obj.port_from:
                port = f" {obj.port_from}-{obj.port_to}"
            else:
                port = f"/{obj.port_from}"
        return f"{obj.protocol}{port}"
    return object_kind_label(obj)
