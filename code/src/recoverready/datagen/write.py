"""Serialize a Dataset into an organiser-shaped zip file, deterministically."""

import csv
import io
import json
import zipfile

BASE_TABLES = {
    "workloads": "workloads", "backup_policies": "policies", "backup_history": "jobs",
    "recovery_points": "points", "dependencies": "dependencies", "recovery_targets": "targets",
}

EXTENSION_ORDER = ("copies", "incidents", "components", "hosts", "chains", "residency", "transactions", "deadlines")


def csv_bytes(rows: list[dict], columns: list[str]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, "") for key in columns})
    return buffer.getvalue().encode("utf-8")


def zip_entries(dataset) -> dict[str, bytes]:
    """Path -> bytes, in a fixed, deterministic order (ZIP_STORED, no timestamps)."""
    entries: dict[str, bytes] = {}
    for csv_name, attr in BASE_TABLES.items():
        rows = getattr(dataset, attr)
        columns = sorted(rows[0].keys()) if rows else []
        entries[f"data/{csv_name}.csv"] = csv_bytes(rows, columns)
    entries["data/scenarios.json"] = (
        json.dumps(dataset.scenarios, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    ).encode("utf-8")
    for name in EXTENSION_ORDER:
        rows = dataset.extensions.get(name, [])
        columns = sorted(rows[0].keys()) if rows else []
        entries[f"data/extensions/{name}.csv"] = csv_bytes(rows, columns)
    return entries


def write_zip(dataset, path) -> None:
    entries = zip_entries(dataset)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):  # fixed order: byte-identical output for the same seed
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, entries[name])
