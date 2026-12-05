"""Build a reproducible pair of planner catalogs from the supplied synthetic template."""

import csv
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .catalog import ARCHIVE, SCHEMAS, instant, utc
from .fixtures import owned_lock, under
from .models import DatasetInfo

REPLAY_SEED = 10
BASELINE = "replay_baseline"
FAILED_POINT = "replay_integrity_failed"
REPLAY_LABELS = {
    BASELINE: "Identity replay · baseline",
    FAILED_POINT: "Identity replay · latest point failed integrity",
}
POINT_MEMBER = "data/recovery_points.csv"
JOB_MEMBER = "data/backup_history.csv"
SCENARIO_MEMBER = "data/scenarios.json"
REPLAY_WORKLOAD = "WL009"
REPLAY_POINTS = ("RP00733", "RP00735")


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


@dataclass(frozen=True)
class ReplayPack:
    info: DatasetInfo
    archive: bytes
    manifest: dict


def read_rows(data: bytes) -> tuple[list[str], list[dict[str, str]]]:
    reader = csv.DictReader(StringIO(data.decode("utf-8-sig")))
    return list(reader.fieldnames or ()), list(reader)


def encode_rows(headers: list[str], rows: list[dict[str, str]]) -> bytes:
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def zip_bytes(files: dict[str, bytes]) -> bytes:
    destination = BytesIO()
    with ZipFile(destination, "w") as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=ZIP_STORED)
    return destination.getvalue()


def generate_replay_packs(source: bytes, seed: int = REPLAY_SEED) -> tuple[ReplayPack, ...]:
    with ZipFile(BytesIO(source)) as archive:
        members = {f"data/{name}.csv": archive.read(f"data/{name}.csv") for name in SCHEMAS}
        members[SCENARIO_MEMBER] = archive.read(SCENARIO_MEMBER)
    scenario = next(item for item in json.loads(members[SCENARIO_MEMBER]) if item["scenario_id"] == "SCN002")
    incident = instant(scenario["incident_time"])
    point_headers, all_points = read_rows(members[POINT_MEMBER])
    job_headers, all_jobs = read_rows(members[JOB_MEMBER])
    point_templates = {row["recovery_point_id"]: row for row in all_points}
    job_templates = {row["job_id"]: row for row in all_jobs}
    points = [row for row in all_points if row["workload_id"] != REPLAY_WORKLOAD]
    jobs = [row for row in all_jobs if row["workload_id"] != REPLAY_WORKLOAD]
    rng = Random(seed)
    for point_id, age in zip(REPLAY_POINTS, (rng.randint(3, 7), rng.randint(25, 35)), strict=True):
        point = point_templates[point_id].copy()
        job = job_templates[point["job_id"]].copy()
        if point["workload_id"] != REPLAY_WORKLOAD or job["target_id"] != "TGT003":
            raise ValueError("The replay templates no longer match the synthetic incident.")
        end = incident - timedelta(minutes=age)
        point.update(created_time=utc(end), integrity_status="VERIFIED", malware_scan_status="CLEAN")
        job.update(start_time=utc(end - timedelta(minutes=1)), end_time=utc(end),
                   status="SUCCESS", duration_minutes="1", error_code="")
        points.append(point)
        jobs.append(job)
    members[JOB_MEMBER] = encode_rows(job_headers, jobs)

    packs = []
    for dataset_id, label in REPLAY_LABELS.items():
        variants = [
            {**point, "integrity_status": "FAILED"}
            if dataset_id == FAILED_POINT and point["recovery_point_id"] == REPLAY_POINTS[0] else point
            for point in points
        ]
        files = {**members, POINT_MEMBER: encode_rows(point_headers, variants)}
        archive = zip_bytes(files)
        info = DatasetInfo(id=dataset_id, label=label, archive_sha256=digest(archive), seed=seed)
        manifest = {
            "schema_version": 1,
            "dataset": info.model_dump(),
            "source_archive_sha256": digest(source),
            "members_sha256": {name: digest(data) for name, data in sorted(files.items())},
        }
        packs.append(ReplayPack(info, archive, manifest))
    return tuple(packs)


def export_replay_packs(state: Path, seed: int) -> dict:
    packs = generate_replay_packs(ARCHIVE.read_bytes(), seed)
    with owned_lock(state, "replay-catalogs"):
        root = under(state, state / "replay-catalogs")
        root.mkdir(exist_ok=True)
        destination = under(state, root / f"seed-{seed}")
        destination.mkdir(exist_ok=True)
        for pack in packs:
            for suffix, data in (
                (".zip", pack.archive),
                (".sha256.json", (json.dumps(pack.manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")),
            ):
                path = under(state, destination / (pack.info.id + suffix))
                if path.exists():
                    if path.read_bytes() != data:
                        raise ValueError("Existing replay output differs. Use a fresh owned state directory.")
                    continue
                scratch = None
                try:
                    with NamedTemporaryFile(dir=destination, delete=False) as stream:
                        scratch = Path(stream.name)
                        stream.write(data)
                    scratch.replace(path)
                finally:
                    if scratch is not None:
                        scratch.unlink(missing_ok=True)
    return {"directory": str(destination), "datasets": [pack.info.model_dump() for pack in packs]}
