from datetime import UTC, datetime
from zipfile import ZipFile

import pytest

from recoverready.catalog import ARCHIVE, CatalogError, instant, load_catalog


def test_organizer_inputs_and_fixture_overlay(catalog):
    assert catalog.organizer_counts == dict(
        workloads=20, policies=20, jobs=1683, points=1499, dependencies=12, targets=4, scenarios=5,
    )
    imported = [item for item in catalog.points.values() if not item.id.startswith("FX-")]
    assert all(item.backup_type == "Incremental" and not item.complete for item in imported)
    assert all(catalog.jobs[item.job_id].workload_id == item.workload_id for item in catalog.points.values())
    assert sum(policy.interval_hours * 60 > catalog.workloads[policy.workload_id].rpo_minutes
               for policy in catalog.policies.values() if policy.id.startswith("POL")) == 20
    assert catalog.scenarios["SCN001"].incident.tzinfo is UTC
    assert catalog.scenarios["FX-RANSOMWARE"].compromise < catalog.scenarios["FX-RANSOMWARE"].incident
    assert len(catalog.version) == 64


def test_schema_drift_fails_closed(tmp_path):
    altered = tmp_path / "bad.zip"
    with ZipFile(ARCHIVE) as source, ZipFile(altered, "w") as destination:
        for name in source.namelist():
            content = source.read(name)
            destination.writestr(name, content.replace(b"workload_id", b"changed_id", 1)
                                 if name == "data/workloads.csv" else content)
    with pytest.raises(CatalogError, match=r"data/workloads\.csv:1"):
        load_catalog(altered)


def test_instants_require_explicit_timezone():
    assert instant("2026-11-25T17:30:00+05:30") == datetime(2026, 11, 25, 12, tzinfo=UTC)
    with pytest.raises(ValueError, match="timezone"):
        instant("2026-11-25T12:00:00")
