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
