import pytest

from recoverready.exercises import validate_payload
from recoverready.fixtures import (
    FixtureError, build_fixtures, cleanup_fixtures, materialize, prepare_state, read_sealed, under, verify_seal,
)


def test_fixture_is_repeatable_and_contains_exact_bytes(tmp_path):
    a = prepare_state(tmp_path / "one")
    b = prepare_state(tmp_path / "two")
    first = build_fixtures(a, "tiny")
    assert first == build_fixtures(b, "tiny")
    assert first["fixtures"]["linux"]["1"]["bytes"] == 4 * 1024**2
    assert first["fixtures"]["linux"]["1"]["manifest_sha256"] != first["fixtures"]["linux"]["2"]["manifest_sha256"]
    assert cleanup_fixtures(a, "tiny")
    assert not cleanup_fixtures(a, "tiny")


def test_path_escape_and_modified_payload_are_rejected(tmp_path):
    state = prepare_state(tmp_path / "owned")
    with pytest.raises(FixtureError):
        under(state, tmp_path / "unowned")
    build_fixtures(state, "tiny")
    source = read_sealed(state, "tiny", 10, "linux", 1)
    assert verify_seal(source)
    recovered = state / "result"
    materialize(source.payload, recovered)
    path = recovered / source.oracle["marker"]
    contents = path.read_bytes()
    path.write_bytes(bytes([contents[0] ^ 1]) + contents[1:])
    failed = [item for item in validate_payload("linux", recovered, source.oracle) if not item["passed"]]
    assert len(failed) == 1 and failed[0]["name"].endswith("SHA-256")
    assert verify_seal(source)


def test_database_business_oracle_is_independent(tmp_path):
    state = prepare_state(tmp_path)
    build_fixtures(state, "tiny")
    sealed = read_sealed(state, "tiny", 10, "database", 1)
    assert all(check["passed"] for check in validate_payload("database", sealed.payload, sealed.oracle))
    erroneous_oracle = {**sealed.oracle, "total_cents": 1}
    failed = [check for check in validate_payload("database", sealed.payload, erroneous_oracle) if not check["passed"]]
    assert [check["name"] for check in failed] == ["total_cents"]
