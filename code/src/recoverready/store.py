"""Persistent run, idempotency, and exercise records backed by WAL-tuned, thread-safe SQLite."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock, local
import json
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS catalogs(version TEXT PRIMARY KEY, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, catalog_version TEXT NOT NULL REFERENCES catalogs(version),
    request_json TEXT NOT NULL CHECK (json_valid(request_json)),
    result_json TEXT NOT NULL CHECK (json_valid(result_json)),
    decisions_json TEXT NOT NULL CHECK (json_valid(decisions_json)),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exercises(
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), workload_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('RUNNING','PASSED','FAILED')),
    started_at TEXT NOT NULL, finished_at TEXT,
    evidence_json TEXT CHECK (evidence_json IS NULL OR json_valid(evidence_json))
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
    proof_json TEXT NOT NULL CHECK (json_valid(proof_json)), PRIMARY KEY(policy_id,window)
);
CREATE TRIGGER IF NOT EXISTS exercise_finish_needs_evidence BEFORE UPDATE ON exercises
WHEN NEW.status <> 'RUNNING' AND (NEW.finished_at IS NULL OR NEW.evidence_json IS NULL)
BEGIN SELECT RAISE(ABORT, 'a finished exercise needs a finish time and evidence'); END;
CREATE TRIGGER IF NOT EXISTS exercise_insert_needs_evidence BEFORE INSERT ON exercises
WHEN NEW.status <> 'RUNNING' AND (NEW.finished_at IS NULL OR NEW.evidence_json IS NULL)
BEGIN SELECT RAISE(ABORT, 'a finished exercise needs a finish time and evidence'); END;
CREATE TABLE IF NOT EXISTS audit(
    seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL CHECK (kind IN ('run','exercise')),
    ref TEXT NOT NULL, digest TEXT NOT NULL CHECK (length(digest)=64),
    previous TEXT NOT NULL, hash TEXT NOT NULL CHECK (length(hash)=64)
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'the audit chain is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'the audit chain is append-only'); END;
CREATE TRIGGER IF NOT EXISTS runs_json_valid_insert BEFORE INSERT ON runs
WHEN NOT json_valid(NEW.request_json) OR NOT json_valid(NEW.result_json) OR NOT json_valid(NEW.decisions_json)
BEGIN SELECT RAISE(ABORT, 'runs JSON payload must be valid JSON'); END;
CREATE TRIGGER IF NOT EXISTS runs_json_valid_update BEFORE UPDATE ON runs
WHEN NOT json_valid(NEW.request_json) OR NOT json_valid(NEW.result_json) OR NOT json_valid(NEW.decisions_json)
BEGIN SELECT RAISE(ABORT, 'runs JSON payload must be valid JSON'); END;
CREATE TRIGGER IF NOT EXISTS exercises_json_valid_insert BEFORE INSERT ON exercises
WHEN NEW.evidence_json IS NOT NULL AND NOT json_valid(NEW.evidence_json)
BEGIN SELECT RAISE(ABORT, 'exercise evidence must be valid JSON'); END;
CREATE TRIGGER IF NOT EXISTS exercises_json_valid_update BEFORE UPDATE ON exercises
WHEN NEW.evidence_json IS NOT NULL AND NOT json_valid(NEW.evidence_json)
BEGIN SELECT RAISE(ABORT, 'exercise evidence must be valid JSON'); END;
CREATE INDEX IF NOT EXISTS idx_runs_catalog_created ON runs(catalog_version, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_exercises_run_started ON exercises(run_id, started_at, id);
CREATE INDEX IF NOT EXISTS idx_exercises_status_workload ON exercises(status, workload_id, finished_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_running_exercise ON exercises(status) WHERE status='RUNNING';
CREATE INDEX IF NOT EXISTS idx_audit_kind_ref ON audit(kind, ref);
CREATE INDEX IF NOT EXISTS idx_scheduled_backups_window ON scheduled_backups(window DESC, policy_id);
PRAGMA user_version=3;
"""


class KeyConflict(ValueError):
    pass


class ExerciseBusy(ValueError):
    pass


def stable_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest_payload(value) -> str:
    return sha256(stable_json(value).encode("utf-8")).hexdigest()


def chain_hash(previous: str, kind: str, ref: str, digest: str) -> str:
    return sha256("|".join((previous, kind, ref, digest)).encode("utf-8")).hexdigest()


def append_audit(connection, kind: str, ref: str, content: str) -> None:
    row = connection.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    previous = row["hash"] if row else "0" * 64
    digest = sha256(content.encode("utf-8")).hexdigest()
    connection.execute(
        "INSERT INTO audit(kind,ref,digest,previous,hash) VALUES (?,?,?,?,?)",
        (kind, ref, digest, previous, chain_hash(previous, kind, ref, digest)),
    )


class Store:
    """Thread-safe SQLite store with WAL mode, thread-local pooled connections, B-tree/partial indexes,
    and atomic BEGIN IMMEDIATE write transactions."""

    def __init__(self, path: Path):
        self.path = path
        self._local = local()
        self._connections: set[sqlite3.Connection] = set()
        self._lock = Lock()

    def _open_connection(self) -> sqlite3.Connection:
        # Connections stay strictly thread-local during active queries; check_same_thread=False allows
        # deterministic cleanup of all worker connections from the main thread on Store.close().
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA temp_store=MEMORY")
        connection.execute("PRAGMA cache_size=-32000")
        connection.execute("PRAGMA mmap_size=134217728")
        with self._lock:
            self._connections.add(connection)
        return connection

    def connect(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            try:
                connection.execute("SELECT 1")
                return connection
            except sqlite3.ProgrammingError:
                self._local.connection = None
        connection = self._open_connection()
        self._local.connection = connection
        return connection

    def close(self) -> None:
        with self._lock:
            conns = list(self._connections)
            self._connections.clear()
        for connection in conns:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        self._local.connection = None

    @contextmanager
    def transaction(self):
        connection = self.connect()
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise

    def initialize(self, version: str, now: str | None = None):
        connection = self.connect()
        schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if schema_version not in (0, 1, 2, 3):
            raise ValueError("the state schema version is unsupported")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA)
        with self.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO catalogs VALUES (?,?)", (version, version))
            if now is not None:
                interrupted = {"status": "FAILED", "error": "EXERCISE_INTERRUPTED", "finished_at": now}
                conn.execute(
                    """UPDATE exercises SET status='FAILED', finished_at=?, evidence_json=?
                       WHERE status='RUNNING'""",
                    (now, stable_json(interrupted)),
                )

    def register_catalogs(self, versions):
        with self.transaction() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO catalogs VALUES (?,?)",
                [(version, version) for version in versions],
            )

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
        return self.key_id(self.connect(), kind, key, digest)

    def add_run(self, computed, request, key, digest):
        run = computed.public
        req_json = stable_json(request)
        run_json = stable_json(run)
        dec_json = stable_json(computed.decisions)
        with self.transaction() as connection:
            existing = self.key_id(connection, "run", key, digest)
            if existing:
                return existing, False
            connection.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?)",
                (run["id"], run["catalog_version"], req_json, run_json, dec_json, run["created_at"]),
            )
            self.remember(connection, "run", key, digest, run["id"])
            append_audit(connection, "run", run["id"], run_json + "\0" + dec_json)
        return run["id"], True

    def run(self, run_id):
        item = self.connect().execute(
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
            try:
                connection.execute(
                    """INSERT INTO exercises(id,run_id,workload_id,status,started_at)
                       VALUES (?,?,?,'RUNNING',?)""",
                    (exercise_id, run_id, workload_id, started),
                )
            except sqlite3.IntegrityError as exc:
                if "idx_one_running_exercise" in str(exc) or "UNIQUE constraint failed: exercises.status" in str(exc):
                    raise ExerciseBusy("A controlled exercise is already running.") from exc
                raise
            self.remember(connection, "exercise", key, digest, exercise_id)
        return exercise_id, True

    def finish(self, exercise_id, evidence):
        ev_json = stable_json(evidence)
        with self.transaction() as connection:
            changed = connection.execute(
                """UPDATE exercises SET status=?,finished_at=?,evidence_json=?
                   WHERE id=? AND status='RUNNING'""",
                (evidence["status"], evidence["finished_at"], ev_json, exercise_id),
            ).rowcount
            if changed:
                append_audit(connection, "exercise", exercise_id, ev_json)

    def verify_audit(self) -> dict:
        """Recompute the chain in a single LEFT JOIN query and compare each entry against both result and
        decision/evidence payloads (backward compatible with legacy v1/v2 result-only run digests)."""
        connection = self.connect()
        previous, problems, count = "0" * 64, [], 0
        query = """
            SELECT a.seq, a.kind, a.ref, a.digest, a.previous, a.hash,
                   r.result_json AS run_result, r.decisions_json AS run_decisions,
                   e.evidence_json AS exercise_evidence
            FROM audit a
            LEFT JOIN runs r ON a.kind='run' AND a.ref=r.id
            LEFT JOIN exercises e ON a.kind='exercise' AND a.ref=e.id
            ORDER BY a.seq
        """
        for row in connection.execute(query):
            count += 1
            if row["previous"] != previous or row["hash"] != chain_hash(
                    row["previous"], row["kind"], row["ref"], row["digest"]):
                problems.append({"seq": row["seq"], "problem": "chain broken"})
            if row["kind"] == "run":
                if row["run_result"] is None or row["run_decisions"] is None:
                    problems.append({"seq": row["seq"], "problem": "record changed or missing"})
                else:
                    # Entries written before decisions were covered hold the digest of result_json alone;
                    # new v3 rows commit to result_json + "\0" + decisions_json so decision-only edits fail.
                    valid_digests = {
                        sha256(row["run_result"].encode("utf-8")).hexdigest(),
                        sha256((row["run_result"] + "\0" + row["run_decisions"]).encode("utf-8")).hexdigest(),
                    }
                    if row["digest"] not in valid_digests:
                        problems.append({"seq": row["seq"], "problem": "record changed or missing"})
            else:
                content = row["exercise_evidence"]
                if content is None or sha256(content.encode("utf-8")).hexdigest() != row["digest"]:
                    problems.append({"seq": row["seq"], "problem": "record changed or missing"})
            previous = row["hash"]
        return {"entries": count, "intact": not problems, "problems": problems[:20], "head": previous}

    def passed_rehearsals(self) -> dict[str, str]:
        return dict(self.connect().execute(
            "SELECT workload_id, MAX(finished_at) FROM exercises WHERE status='PASSED' GROUP BY workload_id",
        ).fetchall())

    def exercise(self, exercise_id):
        item = self.connect().execute("SELECT * FROM exercises WHERE id=?", (exercise_id,)).fetchone()
        return dict(item) if item else None

    def exercises_for(self, run_id):
        rows = self.connect().execute(
            """SELECT id,workload_id,status,started_at,finished_at,evidence_json
               FROM exercises WHERE run_id=? ORDER BY started_at,id""", (run_id,),
        )
        return [dict(row) for row in rows]

    def record_backup(self, fixture, version, snapshot_id, policy, logical_time, manifest_digest):
        with self.transaction() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO backup_records VALUES (?,?,?,?,?,?)",
                (fixture, version, snapshot_id, policy, logical_time, manifest_digest),
            )

    def latest_scheduled_window(self, policy_id: str) -> int | None:
        return self.connect().execute(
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
        rows = self.connect().execute(
            """SELECT policy_id, retain_until, proof_json FROM scheduled_backups
               WHERE window<=? ORDER BY window DESC, policy_id LIMIT 100""",
            (timestamp,),
        )
        return [
            {"policy_id": row["policy_id"], "retain_until": row["retain_until"], "proof": json.loads(row["proof_json"])}
            for row in rows
        ]

    def stats(self) -> dict:
        connection = self.connect()
        journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
        runs = connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        exercises = connection.execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
        indexes = connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'",
        ).fetchone()[0]
        return {
            "engine": "sqlite3",
            "journal_mode": journal,
            "schema_version": connection.execute("PRAGMA user_version").fetchone()[0],
            "secondary_indexes": indexes,
            "runs": runs,
            "exercises": exercises,
        }
