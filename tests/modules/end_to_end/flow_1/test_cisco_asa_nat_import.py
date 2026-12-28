"""Upload ASA source and round-trip NAT and FW through PostgreSQL and HTTP."""

from asyncio import gather
from pathlib import Path
from uuid import UUID

import pytest
from dependency_injector import providers
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.http.router import build_api_router
from app.modules.canonical.nat.domain.enums import NatTranslationSide
from app.modules.imports.application.use_cases.create_import_source import (
    CreateImportSourceCommand,
)
from app.modules.imports.application.use_cases.upload_artifact import (
    UploadArtifactCommand,
)
from app.modules.imports.cisco_asa.application.use_cases.run_cisco_mapping import (
    RunCiscoMappingCommand,
)
from app.modules.imports.cisco_asa.adapters.normalizer import CiscoAsaNormalizerAdapter
from app.modules.trace.application.dto import (
    GetTraceForCanonicalSnapshotQuery,
    GetTraceForEntityQuery,
)
from app.modules.trace.domain.enums import TraceCanonicalKind

_SAMPLE = Path(__file__).resolve().parents[4] / "docs/samples/cisco-asa-nat.cfg"


class _RuleLevelTraceNormalizer(CiscoAsaNormalizerAdapter):
    def normalize(self, *args, **kwargs):
        result = super().normalize(*args, **kwargs)
        result.trace.records = [
            row
            for row in result.trace.records
            if row.canonical_kind
            not in {
                TraceCanonicalKind.NAT_RULE_OPERAND,
                TraceCanonicalKind.NAT_TRANSLATION,
            }
            and (
                row.canonical_kind != TraceCanonicalKind.NAT_RULE
                or row.canonical_role in {"forward", "reverse"}
            )
        ]
        return result


async def _upload(backend_container, sample=_SAMPLE):
    imports = backend_container.imports_module()
    source = await imports.create_import_source_use_case().execute(
        CreateImportSourceCommand(vendor_code="cisco_asa", name="asa-nat")
    )
    upload = await imports.upload_artifact_use_case().execute(
        UploadArtifactCommand(
            source_id=source.source.id,
            file_name=sample.name,
            raw_text=sample.read_text(),
            uploaded_by="asa_nat_test",
            source_format="cisco_asa",
        )
    )
    return RunCiscoMappingCommand(source_snapshot_id=upload.snapshot.id)


@pytest.mark.asyncio
async def test_config_one_nat_round_trip_and_trace(backend_container):
    sample = _SAMPLE.with_name("config_one.cfg")
    command = await _upload(backend_container, sample)
    imported = await backend_container.cisco_asa_module().run_cisco_mapping_use_case().execute(command)
    snapshot_id = imported.canonical_snapshot_id
    trace = await backend_container.trace_module().get_trace_for_canonical_snapshot_use_case().execute(
        GetTraceForCanonicalSnapshotQuery(snapshot_id, canonical_kind=TraceCanonicalKind.NAT_RULE)
    )
    by_line = {row.source_line_start: row for row in trace if row.canonical_role == "forward"}
    assert set(by_line) == set(range(315, 327))
    read_selection = backend_container.canonical_module().nat.get_mapping_selection_use_case()
    selection = await read_selection.execute(
        snapshot_id, tuple(by_line[line].canonical_id for line in range(326, 314, -1))
    )
    assert len(selection.rules) == 12
    assert [row.rule.id for row in selection.rules] == [by_line[line].canonical_id for line in range(315, 327)]
    assert sum(len(row.operands) for row in selection.rules) == 48
    assert sum(len(row.translations) for row in selection.rules) == 24
    for line, actual, expected_destination in (
        (315, selection.rules[0], "OBJ_HOST_open_MP_VM_CORE"),
        (318, selection.rules[3], "OBJ_HOST_178.170.197.91"),
        (319, selection.rules[4], "OBJ_NET_10.125.9.0"),
    ):
        assert by_line[line].source_fragment == sample.read_text().splitlines()[line - 1]
        destination = next(
            row for row in actual.translations if row.side == NatTranslationSide.DESTINATION
        )
        assert destination.target_object.name == expected_destination
        assert not actual.rule.reverse_of_rule_id


@pytest.mark.asyncio
async def test_asa_nat_import_round_trip(backend_container):
    command = await _upload(backend_container)
    module = backend_container.cisco_asa_module()
    first, second = await gather(
        module.run_cisco_mapping_use_case().execute(command),
        module.run_cisco_mapping_use_case().execute(command),
    )
    assert first.canonical_snapshot_id == second.canonical_snapshot_id
    assert min(first.trace_records_written, second.trace_records_written) == 0
    assert max(first.trace_records_written, second.trace_records_written) > 0

    app = FastAPI()
    app.state.di_container = backend_container
    app.include_router(build_api_router())
    prefix = f"/{settings.server.api_version}/{settings.server.api_slug}/canonical/snapshots/{first.canonical_snapshot_id}"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        snapshot = await client.get(prefix)
        assert snapshot.status_code == 200, snapshot.text
        assert snapshot.json()["normalizer_version"] == "0.3"
        assert snapshot.json()["nat_coverage_status"] == "complete"
        assert snapshot.json()["rules_total"] == 1

        stages = await client.get(f"{prefix}/nat/stages")
        assert stages.status_code == 200, stages.text
        assert [stage["rule_evaluation"] for stage in stages.json()] == [
            "first_match",
            "independent_sides",
            "first_match",
        ]

        rules = await client.get(f"{prefix}/nat/rules")
        assert rules.status_code == 200, rules.text
        assert rules.json()["pagination"]["total"] == 15
        jitsi = next(
            rule
            for rule in rules.json()["rules"]
            if rule["description"] == "Interface PAT and port DNAT"
        )
        detail = await client.get(f"{prefix}/nat/rules/{jitsi['id']}")
        assert detail.status_code == 200, detail.text
        assert any(op["interface_ip_version"] == 4 for op in detail.json()["operands"])
        assert any(
            row["interface_ip_version"] == 4 for row in detail.json()["translations"]
        )
        interfaces = await client.get(f"{prefix}/interfaces")
        assert interfaces.status_code == 200, interfaces.text
        assert len(interfaces.json()) == 3
        trace_prefix = f"/{settings.server.api_version}/{settings.server.api_slug}/trace/raw-to-canonical/by-entity"
        translation = next(
            row for row in detail.json()["translations"] if row["fixed_port"] == 10000
        )
        translation_trace = await client.get(
            trace_prefix,
            params={
                "canonical_kind": "nat_translation",
                "canonical_id": translation["id"],
            },
        )
        assert translation_trace.status_code == 200, translation_trace.text
        assert any(
            row["source_fragment"] == "JITSI_REAL"
            and row["canonical_snapshot_id"] == str(first.canonical_snapshot_id)
            for row in translation_trace.json()["items"]
        )

    trace = (
        await backend_container.trace_module()
        .get_trace_for_entity_use_case()
        .execute(
            GetTraceForEntityQuery(
                canonical_kind=TraceCanonicalKind.NAT_RULE,
                canonical_id=UUID(jitsi["id"]),
            )
        )
    )
    header = next(row for row in trace if row.canonical_role == "forward")
    assert header.source_fragment.endswith("description Interface PAT and port DNAT")


@pytest.mark.asyncio
async def test_nat_trace_reprocessing_preserves_old_snapshot(backend_container):
    command = await _upload(backend_container)
    module = backend_container.cisco_asa_module()
    with module.normalizer.override(
        providers.Object(_RuleLevelTraceNormalizer(normalizer_version="0.2"))
    ):
        old = await module.run_cisco_mapping_use_case().execute(command)
    new = await module.run_cisco_mapping_use_case().execute(command)
    repeat = await module.run_cisco_mapping_use_case().execute(command)
    assert old.canonical_snapshot_id != new.canonical_snapshot_id
    assert repeat.canonical_snapshot_id == new.canonical_snapshot_id
    assert repeat.trace_records_written == 0

    use_case = (
        backend_container.trace_module().get_trace_for_canonical_snapshot_use_case()
    )
    old_headers = await use_case.execute(
        GetTraceForCanonicalSnapshotQuery(
            old.canonical_snapshot_id,
            canonical_kind=TraceCanonicalKind.NAT_RULE,
        )
    )
    assert len(old_headers) == 15
    kinds = (TraceCanonicalKind.NAT_RULE_OPERAND, TraceCanonicalKind.NAT_TRANSLATION)
    assert not await use_case.execute(
        GetTraceForCanonicalSnapshotQuery(
            old.canonical_snapshot_id,
            canonical_kinds=kinds,
            limit=None,
        )
    )
    assert await use_case.execute(
        GetTraceForCanonicalSnapshotQuery(
            new.canonical_snapshot_id,
            canonical_kinds=kinds,
            limit=None,
        )
    )


@pytest.mark.asyncio
async def test_asa_nat_import_rolls_back_fw_and_nat_after_trace_failure(
    backend_container, monkeypatch
):
    command = await _upload(backend_container)
    module = backend_container.cisco_asa_module()
    mapping = module.run_cisco_mapping_use_case()

    async def fail_trace(_command):
        raise RuntimeError("injected trace failure")

    monkeypatch.setattr(mapping._save_trace_records, "execute", fail_trace)
    with pytest.raises(RuntimeError, match="injected trace failure"):
        await mapping.execute(command)
    saved = await module.run_cisco_mapping_use_case().execute(command)
    assert saved.trace_records_written > 0
