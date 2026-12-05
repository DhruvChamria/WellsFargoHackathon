"""Deterministic synthetic input and pre-backup validation oracles."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import os
import random
import shutil
import sqlite3
import stat
import tempfile

from .catalog import ROOT
from .store import stable_json

MIB = 1024**2
PRESETS = {
    "tiny": 4 * MIB,
    "small": 10**9,
    "small_5gb": 5 * 10**9,
    "medium": 20 * 10**9,
    "large_50gb": 50 * 10**9,
}
FIXTURES = ("linux", "database", "kubernetes")
STATE_MARKER = ".recoverready-owned"
SEED = 10
REPARSE_POINT = 0x400


@dataclass(frozen=True)
class SealedFixture:
    root: Path
    name: str
    version: int
    oracle: dict
    digest: str

    @property
    def payload(self):
        return self.root / "payload"


class FixtureError(ValueError):
    pass


def reject_link(path: Path):
    if not path.exists() and not path.is_symlink():
        return
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & REPARSE_POINT:
        raise FixtureError("Links and reparse points are not allowed in fixture paths.")


def under(root: Path, path: Path) -> Path:
    if not path.is_absolute() or not root.is_absolute() or ".." in path.parts:
        raise FixtureError("Unsafe fixture path.")
    try:
        relative = path.relative_to(root)
    except ValueError as exc:
        raise FixtureError("Fixture path leaves its owned root.") from exc
    reject_link(root)
    current = root
    for part in relative.parts:
        current /= part
        reject_link(current)
    return path


def prepare_state(path: Path | None = None) -> Path:
    state = (path or Path(os.environ.get("RR_STATE_DIR", ROOT / ".recoverready"))).absolute()
    if ".." in state.parts or state == state.parent:
        raise FixtureError("Use a dedicated application state directory.")
    for candidate in reversed((state, *state.parents)):
        reject_link(candidate)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = state / STATE_MARKER
    reject_link(marker)
    if not marker.exists():
        if any(state.iterdir()):
            raise FixtureError("The state directory is nonempty and lacks an application marker.")
        marker.write_text("RecoverReady state v1\n", encoding="utf-8")
    if marker.read_text(encoding="utf-8").strip() != "RecoverReady state v1":
        raise FixtureError("The state directory has an invalid marker.")
    return state


@contextmanager
def owned_lock(state: Path, name: str):
    path = under(state, state / f".{name}.lock")
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise FixtureError(f"The {name} task already holds its workspace lock.") from exc
    try:
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        path.unlink(missing_ok=True)


def regular_files(root: Path) -> list[Path]:
    reject_link(root)
    if not root.is_dir():
        raise FixtureError("Fixture payload directory is missing.")
    paths = []
    for child in sorted(root.iterdir()):
        reject_link(child)
        if child.is_dir():
            paths.extend(regular_files(child))
        elif stat.S_ISREG(child.lstat().st_mode):
            paths.append(child)
        else:
            raise FixtureError("Fixture contains a special file.")
    return paths


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(root: Path) -> dict:
    files = regular_files(root)
    if len(files) >= 4:
        with ThreadPoolExecutor(max_workers=min(4, len(files))) as pool:
            digests = list(pool.map(file_hash, files))
    else:
        digests = [file_hash(child) for child in files]
    return {
        child.relative_to(root).as_posix(): {"bytes": child.stat().st_size, "sha256": digest}
        for child, digest in zip(files, digests)
    }


def materialize(source: Path, target: Path) -> None:
    files = regular_files(source)
    target.mkdir()
    for file in files:
        relative = file.relative_to(source)
        destination = under(target, target / relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, destination, follow_symlinks=False)


def _group_chunks(group: str, allocation: int) -> int:
    count, index, rem = 0, 0, allocation
    sizes = (4096, 4096, MIB, 128 * MIB) if group == "duplicate" else (4096, MIB, 128 * MIB)
    while rem:
        length = min(sizes[min(index, len(sizes) - 1)], rem)
        count += (length + MIB - 1) // MIB
        rem -= length
        index += 1
    return count


def _write_linux_group(root: Path, group: str, allocation: int, seed: int, version: int, start_chunk: int) -> dict:
    folder = root / group
    folder.mkdir(exist_ok=True)
    duplicate = hashlib.sha256(f"{seed}/duplicate".encode("ascii")).digest()
    sizes = (4096, 4096, MIB, 128 * MIB) if group == "duplicate" else (4096, MIB, 128 * MIB)
    entries = {}
    chunk_index = start_chunk
    index = 0
    while allocation:
        file_limit = sizes[min(index, len(sizes) - 1)]
        length = min(file_limit, allocation)
        name = f"{group}/data-{index:03}.bin"
        key = hashlib.sha256(f"{seed}/{name}".encode("ascii")).digest()
        prng = random.Random(int.from_bytes(key, "big"))
        checksum = hashlib.sha256()
        with (root / name).open("wb") as stream:
            for offset in range(0, length, MIB):
                take = min(MIB, length - offset)
                if group == "random":
                    content = prng.randbytes(take)
                else:
                    pattern = {
                        "repeat": b"recoverready test fixture ",
                        "duplicate": duplicate,
                        "records": b"SYNTHETIC,ACCOUNT,REVIEWED,0\n",
                    }[group]
                    content = (pattern * (take // len(pattern) + 1))[:take]
                if version == 2 and chunk_index % 100 == 0 and group != "duplicate":
                    content = bytes([content[0] ^ 255]) + content[1:]
                chunk_index += 1
                stream.write(content)
                checksum.update(content)
        entries[name] = {"bytes": length, "sha256": checksum.hexdigest()}
        allocation -= length
        index += 1
    return entries


def write_linux(root: Path, byte_budget: int, seed: int, version: int) -> dict:
    control = f"recoverready-logical-version={version}\n".encode("ascii")
    marker = b"recovery validation marker\n"
    (root / "records").mkdir()
    (root / "records" / "control.txt").write_bytes(control)
    marker_name = "incident-marker.txt" if version == 1 else "updated-marker.txt"
    (root / "records" / marker_name).write_bytes(marker)
    remaining = byte_budget - len(control) - len(marker)

    allocations = [
        ("random", remaining * 4 // 10),
        ("repeat", remaining * 3 // 10),
        ("duplicate", remaining * 2 // 10),
    ]
    allocations.append(("records", remaining - sum(length for _, length in allocations)))
    expected = {
        "records/control.txt": {"bytes": len(control), "sha256": hashlib.sha256(control).hexdigest()},
        f"records/{marker_name}": {"bytes": len(marker), "sha256": hashlib.sha256(marker).hexdigest()},
    }
    jobs = []
    offset = 0
    for group, allocation in allocations:
        jobs.append((group, allocation, offset))
        offset += _group_chunks(group, allocation)
    with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as pool:
        futures = [
            pool.submit(_write_linux_group, root, group, allocation, seed, version, start_chunk)
            for group, allocation, start_chunk in jobs
        ]
        for future in futures:
            expected.update(future.result())
    return {"files": expected, "marker": f"records/{marker_name}"}


def write_database(root: Path, version: int) -> dict:
    db = root / "orders.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        connection.execute(
            """CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers,
               amount_cents INTEGER NOT NULL CHECK(amount_cents>=0))"""
        )
        connection.executemany("INSERT INTO customers VALUES (?,?)", [(1, "Fixture A"), (2, "Fixture B")])
        rows = [(1, 1, 1250), (2, 1, 750), (3, 2, 300)]
        if version == 2:
            rows.append((4, 2, 500))
        connection.executemany("INSERT INTO orders VALUES (?,?,?)", rows)
    connection.close()
    return {
        "files": manifest(root), "integrity": "ok", "foreign_key_errors": 0, "customers": 2,
        "orders": 3 if version == 1 else 4, "customer_1_cents": 2000, "total_cents": 2300 if version == 1 else 2800,
    }


def write_kubernetes(root: Path, version: int) -> dict:
    (root / "deployment.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: fixture-inventory\n"
        "spec:\n  replicas: 1\n  selector:\n    matchLabels:\n      app: inventory\n  template:\n"
        "    metadata:\n      labels:\n        app: inventory\n    spec:\n      containers:\n"
        "      - name: inventory\n        image: local-fixture-only\n        volumeMounts:\n"
        "        - name: data\n          mountPath: /data\n      volumes:\n      - name: data\n"
        "        persistentVolumeClaim:\n          claimName: fixture-volume\n",
        encoding="utf-8", newline="\n",
    )
    (root / "volume.yaml").write_text(
        "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata:\n  name: fixture-volume\n"
        "spec:\n  accessModes: [ReadWriteOnce]\n  resources:\n    requests:\n      storage: 1Mi\n",
        encoding="utf-8", newline="\n",
    )
    (root / "volume-marker.txt").write_text(f"synthetic-volume-version={version}\n", encoding="ascii")
    remaining = 4096 - sum(file.stat().st_size for file in root.iterdir())
    (root / "volume-data.bin").write_bytes(bytes([version]) * remaining)
    return {"files": manifest(root), "marker": "volume-marker.txt"}


def fixture_root(state: Path, preset: str, seed: int) -> Path:
    if preset not in PRESETS or not 0 <= seed < 2**32:
        raise FixtureError("Unsupported preset or seed.")
    return under(state, state / "fixtures" / f"{preset}-s{seed}")


def read_sealed(state: Path, preset: str, seed: int, name: str, version: int) -> SealedFixture:
    if name not in FIXTURES or version not in (1, 2):
        raise FixtureError("Unknown fixture or version.")
    root = fixture_root(state, preset, seed)
    folder = under(state, root / name / str(version))
    oracle_path = under(state, folder / "oracle.json")
    raw = oracle_path.read_bytes()
    return SealedFixture(folder, name, version, json.loads(raw), hashlib.sha256(raw).hexdigest())


def verify_seal(fixture: SealedFixture) -> bool:
    return manifest(fixture.payload) == fixture.oracle["files"]


def build_fixtures(state: Path, preset: str, seed: int = SEED) -> dict:
    target = fixture_root(state, preset, seed)
    metadata = target / "fixture.json"
    with owned_lock(state, f"fixtures-{preset}-s{seed}"):
        if target.exists():
            under(state, metadata)
            if not metadata.is_file():
                raise FixtureError("An incomplete fixture directory needs operator review.")
            return json.loads(metadata.read_bytes())
        budget = PRESETS[preset]
        if shutil.disk_usage(state).free < 5 * budget + 1024**3:
            raise FixtureError("Free disk space is too low for the requested preset.")
        target.parent.mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="fixture-build-", dir=target.parent))
        counts = {}
        try:
            for name in FIXTURES:
                counts[name] = {}
                for version in (1, 2):
                    parent = work / name / str(version)
                    payload = parent / "payload"
                    payload.mkdir(parents=True)
                    if name == "linux":
                        oracle = write_linux(payload, budget, seed, version)
                    elif name == "database":
                        oracle = write_database(payload, version)
                    else:
                        oracle = write_kubernetes(payload, version)
                    if manifest(payload) != oracle["files"]:
                        raise FixtureError("The generated bytes do not match the pre-backup oracle.")
                    raw = (stable_json(oracle) + "\n").encode("utf-8")
                    (parent / "oracle.json").write_bytes(raw)
                    counts[name][str(version)] = {
                        "bytes": sum(item["bytes"] for item in oracle["files"].values()),
                        "files": len(oracle["files"]), "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                    }
            result = {
                "generator_version": 1, "preset": preset, "seed": seed, "linux_bytes_per_version": budget,
                "fixtures": counts, "verification": "wrote regular files and independently rehashed all payloads",
            }
            (work / "fixture.json").write_text(stable_json(result) + "\n", encoding="utf-8", newline="\n")
            work.rename(target)
            return result
        finally:
            if work.exists():
                shutil.rmtree(under(state, work))


def cleanup_fixtures(state: Path, preset: str, seed: int = SEED) -> bool:
    target = fixture_root(state, preset, seed)
    with owned_lock(state, f"fixtures-{preset}-s{seed}"):
        if not target.exists():
            return False
        record = json.loads(under(state, target / "fixture.json").read_bytes())
        if record.get("preset") != preset or record.get("seed") != seed or record.get("generator_version") != 1:
            raise FixtureError("Unexpected fixture ownership record.")
        regular_files(target)
        shutil.rmtree(target)
        return True
