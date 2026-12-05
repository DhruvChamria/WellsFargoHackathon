from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient

from recoverready.app import create_app
from recoverready.catalog import ARCHIVE
from recoverready.replay_catalogs import POINT_MEMBER, generate_replay_packs, read_rows


def test_replay_pair_varies_exactly_one_field_and_matches_manifests():
    source = ARCHIVE.read_bytes()
    baseline, failed = generate_replay_packs(source)
    assert (baseline, failed) == generate_replay_packs(source)
    assert baseline.archive != generate_replay_packs(source, seed=11)[0].archive
    with ZipFile(BytesIO(baseline.archive)) as left, ZipFile(BytesIO(failed.archive)) as right:
        assert left.namelist() == right.namelist()
        assert len(left.namelist()) == 7
        for pack, archive in ((baseline, left), (failed, right)):
            assert sha256(pack.archive).hexdigest() == pack.info.archive_sha256
            assert pack.manifest["source_archive_sha256"] == sha256(source).hexdigest()
            assert pack.manifest["members_sha256"] == {
                member: sha256(archive.read(member)).hexdigest() for member in archive.namelist()
            }
        assert [name for name in left.namelist() if left.read(name) != right.read(name)] == [POINT_MEMBER]
        left_headers, left_rows = read_rows(left.read(POINT_MEMBER))
        right_headers, right_rows = read_rows(right.read(POINT_MEMBER))
        assert left_headers == right_headers
        assert len(left_rows) == len(right_rows)
        differing = [(a, b) for a, b in zip(left_rows, right_rows, strict=True) if a != b]
        assert len(differing) == 1
        original, modified = differing[0]
        assert original["recovery_point_id"] == "RP00733"
        assert original["integrity_status"] == "VERIFIED"
        assert modified == {**original, "integrity_status": "FAILED"}


def test_replay_decision_and_controls_persist(tmp_path):
    runs = "/api/v1/runs"
    sample = {"scenario_id": "SCN002", "workload_ids": ["WL009"], "chain_assumption": "assumed_complete"}
    with TestClient(create_app(tmp_path)) as client:
        key = {"Idempotency-Key": "catalog-change"}
        organizer = client.post(runs, json=sample, headers=key)
        assert organizer.status_code == 201
        assert client.post(runs, json={**sample, "dataset_id": "organizer"}, headers=key).json() == organizer.json()
        assert client.post(runs, json={**sample, "dataset_id": "replay_baseline"}, headers=key).status_code == 409
        assert client.get("/api/v1/catalog?dataset_id=outside").status_code == 422
        assert client.post(runs, json={**sample, "dataset_id": "outside"}).status_code == 422
        points_url = "/api/v1/catalog/workloads/WL009/points?dataset_id=replay_integrity_failed"
        points = client.get(points_url).json()["items"]
        assert {item["integrity"] for item in points} == {"FAILED", "VERIFIED"}
        left = client.post(runs, json={**sample, "dataset_id": "replay_baseline"}).json()
        right = client.post(runs, json={**sample, "dataset_id": "replay_integrity_failed"}).json()
        fast, fallback = left["workloads"][0], right["workloads"][0]
        assert (fast["point_id"], fast["loss_s"]) == ("RP00733", 420)
        assert (fallback["point_id"], fallback["loss_s"]) == ("RP00735", 1500)
        assert fast["completion_s"] == fallback["completion_s"] == 3020
        rejected = next(row for row in fallback["decisions"] if row["point_id"] == "RP00733")
        assert "INTEGRITY_FAILED" in rejected["reasons"]
        assert left["dataset"]["archive_sha256"] != right["dataset"]["archive_sha256"]
        fixture = client.post(runs, json={"scenario_id": "FX-DELETION", "dataset_id": "replay_baseline"}).json()
        assert client.post("/api/v1/exercises", json={
            "run_id": fixture["id"], "workload_id": "FX-LINUX", "approved": True,
        }).status_code == 409
    with TestClient(create_app(tmp_path)) as client:
        assert client.get(f"{runs}/{right['id']}").json() == right
