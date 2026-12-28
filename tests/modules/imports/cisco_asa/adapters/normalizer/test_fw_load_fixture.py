"""Import contract for the firewall load fixture.

The cfg is meant to be uploaded and pushed against a real CSP. This test only
checks that the normalizer keeps all 1000 rules applicable before that run.
"""

from pathlib import Path
from uuid import uuid4

from app.modules.canonical.domain.enums import ObjectFamily, ObjectKind
from app.modules.imports.cisco_asa.adapters.normalizer import CiscoAsaNormalizerAdapter
from app.modules.imports.cisco_asa.adapters.parser import CiscoAsaParserAdapter

FIXTURE = (
    Path(__file__).resolve().parents[6] / "docs/samples/cisco-asa-fw-load-1000.cfg"
)


def test_fw_load_fixture_normalizes_to_one_thousand_applicable_rules():
    parsed = CiscoAsaParserAdapter().parse(FIXTURE.read_text())
    outcome = CiscoAsaNormalizerAdapter().normalize(
        parsed, source_snapshot_id=uuid4()
    )
    canonical = outcome.canonical

    assert canonical.issues == []
    assert [zone.name for zone in canonical.zones] == ["outside", "inside"]
    assert len(canonical.rules) == 1000
    assert all(
        "processing_status=fw_applicable" in (rule.description or "")
        and "auto_apply_eligible=true" in (rule.description or "")
        for rule in canonical.rules
    )
    hosts = [
        obj
        for obj in canonical.objects
        if obj.object_family == ObjectFamily.ADDR and obj.object_kind == ObjectKind.HOST
    ]
    services = [
        obj
        for obj in canonical.objects
        if obj.object_family == ObjectFamily.SERVICE
        and obj.object_kind == ObjectKind.TCP
    ]
    assert len(hosts) == 110
    assert len(services) == 10
