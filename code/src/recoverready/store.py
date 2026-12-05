"""Persistent run, idempotency, and exercise records."""

from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
import json
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS catalogs(version TEXT PRIMARY KEY, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, catalog_version TEXT NOT NULL REFERENCES catalogs(version),
    request_json TEXT NOT NULL, result_json TEXT NOT NULL, decisions_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exercises(
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), workload_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('RUNNING','PASSED','FAILED')),
    started_at TEXT NOT NULL, finished_at TEXT, evidence_json TEXT
);
CREATE TABLE IF NOT EXISTS request_keys(
    kind TEXT NOT NULL, key TEXT NOT NULL, digest TEXT NOT NULL, resource_id TEXT NOT NULL,
    PRIMARY KEY(kind,key)
);
CREATE TABLE IF NOT EXISTS backup_records(
    fixture TEXT NOT NULL, version INTEGER NOT NULL, snapshot_id TEXT NOT NULL,
    policy TEXT NOT NULL, logical_time TEXT NOT NULL, manifest_digest TEXT NOT NULL,
    PRIMARY KEY(fixture,version,snapshot_id)
);
CREATE TABLE IF NOT EXISTS scheduled_backups(
    policy_id TEXT NOT NULL, window INTEGER NOT NULL, retain_until INTEGER NOT NULL,
    proof_json TEXT NOT NULL, PRIMARY KEY(policy_id,window)
);
PRAGMA user_version=2;
"""


class KeyConflict(ValueError):
    pass


class ExerciseBusy(ValueError):
    pass


def stable_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest_payload(value) -> str:
    return sha256(stable_json(value).encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: Path):
        self.path = path

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    def initialize(self, version: str, now: str | None = None):
        with closing(self.connect()) as connection:
            schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if schema_version not in (0, 1, 2):
                raise ValueError("the state schema version is unsupported")
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA)
        with self.transaction() as connection:
            connection.execute("INSERT OR IGNORE INTO catalogs VALUES (?,?)", (version, version))
            if now is not None:
                interrupted = {"status": "FAILED", "error": "EXERCISE_INTERRUPTED", "finished_at": now}
                connection.execute(
                    """UPDATE exercises SET status='FAILED', finished_at=?, evidence_json=?
                       WHERE status='RUNNING'""",
                    (now, stable_json(interrupted)),
                )

    def register_catalogs(self, versions):
        with self.transaction() as connection:
            connection.executemany("INSERT OR IGNORE INTO catalogs VALUES (?,?)",
                                   [(version, version) for version in versions])

    @staticmethod
    def key_id(connection, kind, key, digest):
        if key is None:
            return None
        item = connection.execute(
            "SELECT digest, resource_id FROM request_keys WHERE kind=? AND key=?", (kind, key),
        ).fetchone()
        if item and item["digest"] != digest:
            raise KeyConflict("This idempotency key belongs to a different request.")
        return item["resource_id"] if item else None

    @staticmethod
    def remember(connection, kind, key, digest, resource_id):
        if key is not None:
            connection.execute("INSERT INTO request_keys VALUES (?,?,?,?)", (kind, key, digest, resource_id))

    def existing_key(self, kind, key, digest):
        with closing(self.connect()) as connection:
            return self.key_id(connection, kind, key, digest)

    def add_run(self, computed, request, key, digest):
        run = computed.public
        with self.transaction() as connection:
            existing = self.key_id(connection, "run", key, digest)
            if existing:
                return existing, False
            connection.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)", (
                run["id"], run["catalog_version"], stable_json(request), stable_json(run),
                stable_json(computed.decisions), run["created_at"],
            ))
            self.remember(connection, "run", key, digest, run["id"])
        return run["id"], True

    def run(self, run_id):
        with closing(self.connect()) as connection:
            item = connection.execute(
                "SELECT result_json, decisions_json FROM runs WHERE id=?", (run_id,),
            ).fetchone()
        return (json.loads(item["result_json"]), json.loads(item["decisions_json"])) if item else None

    def admit(self, exercise_id, run_id, workload_id, started, key, digest):
        with self.transaction() as connection:
            existing = self.key_id(connection, "exercise", key, digest)
            if existing:
                return existing, False
            if connection.execute("SELECT 1 FROM exercises WHERE status='RUNNING' LIMIT 1").fetchone():
                raise ExerciseBusy("A controlled exercise is already running.")
            connection.execute(
                """INSERT INTO exercises(id,run_id,workload_id,status,started_at)
                   VALUES (?,?,?,'RUNNING',?)""",
                (exercise_id, run_id, workload_id, started),
            )
            self.remember(connection, "exercise", key, digest, exercise_id)
        return exercise_id, True

    def finish(self, exercise_id, evidence):
        with self.transaction() as connection:
            connection.execute(
                """UPDATE exercises SET status=?,finished_at=?,evidence_json=?
                   WHERE id=? AND status='RUNNING'""",
                (evidence["status"], evidence["finished_at"], stable_json(evidence), exercise_id),
            )

    def exercise(self, exercise_id):
        with closing(self.connect()) as connection:
            item = connection.execute("SELECT * FROM exercises WHERE id=?", (exercise_id,)).fetchone()
        return dict(item) if item else None

    def exercises_for(self, run_id):
        with closing(self.connect()) as connection:
            rows = connection.execute(
                """SELECT id,workload_id,status,started_at,finished_at,evidence_json
                   FROM exercises WHERE run_id=? ORDER BY started_at,id""", (run_id,),
            )
            return [dict(row) for row in rows]

    def record_backup(self, fixture, version, snapshot_id, policy, logical_time, manifest_digest):
        with self.transaction() as connection:
            connection.execute("INSERT OR IGNORE INTO backup_records VALUES (?,?,?,?,?,?)", (
                fixture, version, snapshot_id, policy, logical_time, manifest_digest,
            ))

    def latest_scheduled_window(self, policy_id: str) -> int | None:
        with closing(self.connect()) as connection:
            return connection.execute(
                "SELECT MAX(window) FROM scheduled_backups WHERE policy_id=?", (policy_id,),
            ).fetchone()[0]

    def record_scheduled_backup(self, policy_id: str, window: int, retain_until: int, proof: dict) -> None:
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO scheduled_backups VALUES (?,?,?,?)",
                (policy_id, window, retain_until, stable_json(proof)),
            )
            connection.execute(
                "INSERT OR IGNORE INTO backup_records VALUES (?,?,?,?,?,?)",
                (
                    proof["fixture"], proof["fixture_version"], proof["snapshot_id"],
                    proof["tier"], proof["logical_time"], proof["manifest_sha256"],
                ),
            )

    def scheduled_backups_through(self, timestamp: int) -> list[dict]:
        with closing(self.connect()) as connection:
            rows = connection.execute(
                """SELECT policy_id, retain_until, proof_json FROM scheduled_backups
                   WHERE window<=? ORDER BY window DESC, policy_id LIMIT 100""",
                (timestamp,),
            )
            return [
                {"policy_id": row["policy_id"], "retain_until": row["retain_until"], "proof": json.loads(row["proof_json"])}
                for row in rows
            ]
