"""Shared source snapshot selection for the Canonical FW and NAT pages."""

from dataclasses import dataclass
from uuid import UUID

import streamlit as st

from app.modules.canonical.application.dto import CanonicalSnapshotDTO
from app.modules.canonical.application.use_cases.get_canonical_snapshot import (
    GetCanonicalSnapshotQuery,
)
from app.modules.canonical.application.use_cases.get_latest_snapshot_for_source import (
    GetLatestCanonicalSnapshotForSourceQuery,
)
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.imports.application.dto import SourceSnapshotListItemDTO
from app.modules.imports.application.use_cases.get_source_snapshots import (
    GetSourceSnapshotsQuery,
)
from streamlit_app.services.use_cases import (
    get_canonical_snapshot,
    get_latest_canonical_snapshot_for_source,
    get_source_snapshots,
    run_async,
)
from streamlit_app.session.context import get_context

SNAPSHOT_OPTIONS_LIMIT = 300


@dataclass(frozen=True, slots=True)
class MappedSourceSnapshot:
    source: SourceSnapshotListItemDTO
    canonical: CanonicalSnapshotDTO


@st.cache_data(ttl=30, show_spinner="Loading source snapshots...")
def load_mapped_snapshots() -> list[MappedSourceSnapshot]:
    result = run_async(
        get_source_snapshots().execute(
            GetSourceSnapshotsQuery(limit=SNAPSHOT_OPTIONS_LIMIT)
        )
    )
    snapshots = []
    for source in result.snapshots:
        latest = run_async(
            get_latest_canonical_snapshot_for_source().execute(
                GetLatestCanonicalSnapshotForSourceQuery(source_snapshot_id=source.id)
            )
        )
        if latest.snapshot is not None:
            snapshots.append(MappedSourceSnapshot(source, latest.snapshot))
    return snapshots


def render_source_snapshot_selector(
    snapshots: list[MappedSourceSnapshot],
    *,
    linked_source_id: UUID | None = None,
    linked_snapshot: MappedSourceSnapshot | None = None,
    retained_snapshot: MappedSourceSnapshot | None = None,
    state_prefix: str = "canonical",
    label: str = "Source snapshot",
) -> MappedSourceSnapshot:
    options = {str(snapshot.source.id): snapshot for snapshot in snapshots}
    linked_option = None
    if retained_snapshot is not None:
        _add_snapshot_option(options, retained_snapshot)
    if linked_snapshot is not None:
        linked_option = _add_snapshot_option(options, linked_snapshot)
    option_ids = list(options)
    context = get_context()
    context_id = str(context.snapshot_id or "")
    context_key = f"{state_prefix}_source_context_id"
    selection_key = f"{state_prefix}_selected_source_snapshot"
    widget_key = f"{state_prefix}_source_picker"
    preferred_id = st.session_state.get(selection_key)
    previous_context_id = st.session_state.get(context_key)
    if context_id != previous_context_id and context_id in options:
        preferred_id = context_id
    if str(linked_source_id) in options:
        preferred_id = str(linked_source_id)
    if linked_option is not None:
        preferred_id = linked_option

    if preferred_id not in options:
        preferred_id = context_id if context_id in options else option_ids[0]
    if st.session_state.get(widget_key) != preferred_id:
        st.session_state[widget_key] = preferred_id

    selected_id = st.selectbox(
        label,
        options=option_ids,
        key=widget_key,
        disabled=linked_option is not None,
        on_change=_remember_snapshot,
        args=(widget_key, selection_key),
        format_func=lambda option_id: _format_snapshot_option(
            option_id, options[option_id]
        ),
    )
    st.session_state[selection_key] = selected_id
    selected = options[selected_id]
    context.snapshot_id = selected.source.id
    st.session_state[context_key] = str(selected.source.id)
    return selected


def _add_snapshot_option(
    options: dict[str, MappedSourceSnapshot], snapshot: MappedSourceSnapshot
) -> str:
    option_id = str(snapshot.source.id)
    latest = options.get(option_id)
    if latest and latest.canonical.id != snapshot.canonical.id:
        option_id = str(snapshot.canonical.id)
    options[option_id] = snapshot
    return option_id


def _remember_snapshot(widget_key: str, selection_key: str) -> None:
    st.session_state[selection_key] = st.session_state[widget_key]


def _format_snapshot_option(option_id: str, snapshot: MappedSourceSnapshot) -> str:
    label = _format_source_snapshot_label(snapshot.source)
    if option_id == str(snapshot.canonical.id):
        return f"{label} · canonical {snapshot.canonical.normalizer_version} ({option_id[:8]})"
    return label


def load_linked_snapshot(
    snapshots: list[MappedSourceSnapshot],
    source_id: UUID,
    canonical_id: UUID,
) -> MappedSourceSnapshot | None:
    source = next(
        (item.source for item in snapshots if item.source.id == source_id), None
    )
    for item in snapshots:
        if item.source.id == source_id and item.canonical.id == canonical_id:
            return item
    try:
        canonical = run_async(
            get_canonical_snapshot().execute(
                GetCanonicalSnapshotQuery(canonical_id, include_graph=False)
            )
        ).snapshot
    except CanonicalModuleNotFoundError:
        return None
    if canonical.source_snapshot_id != source_id:
        return None
    if source is None:
        result = run_async(
            get_source_snapshots().execute(
                GetSourceSnapshotsQuery(source_snapshot_id=source_id)
            )
        )
        source = next(iter(result.snapshots), None)
    return MappedSourceSnapshot(source, canonical) if source else None


def _format_source_snapshot_label(snapshot: SourceSnapshotListItemDTO) -> str:
    source_name = snapshot.source_name or "unknown-source"
    file_name = snapshot.file_name or "n/a"
    created_at = snapshot.created_at.strftime("%Y-%m-%d %H:%M:%S")
    short_id = str(snapshot.id).split("-")[0]
    return f"{source_name} | {file_name} | {created_at} | {short_id}"
