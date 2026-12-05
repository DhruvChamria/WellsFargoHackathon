-- Design reference for multi-replica PostgreSQL 16+ deployments; not executed by the default offline SQLite container.
-- Enterprise PostgreSQL 16+ parity schema for RecoverReady.
-- Default single-container offline builds use WAL-tuned SQLite (code/src/recoverready/store.py).
-- Deploy this schema when running multi-replica API pods against a managed PostgreSQL instance.

CREATE TABLE IF NOT EXISTS catalogs (
    version TEXT PRIMARY KEY,
    digest  TEXT NOT NULL CHECK (length(digest) = 64)
);

CREATE TABLE IF NOT EXISTS runs (
    id              TEXT PRIMARY KEY,
    catalog_version TEXT NOT NULL REFERENCES catalogs(version),
    request_json    JSONB NOT NULL,
    result_json     JSONB NOT NULL,
    decisions_json  JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_catalog_created
    ON runs (catalog_version, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_result_gin
    ON runs USING GIN (result_json jsonb_path_ops);

CREATE TABLE IF NOT EXISTS exercises (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES runs(id),
    workload_id   TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('RUNNING', 'PASSED', 'FAILED')),
    started_at    TIMESTAMPTZ NOT NULL,
    finished_at   TIMESTAMPTZ,
    evidence_json JSONB,
    CONSTRAINT exercise_finish_needs_evidence CHECK (
        status = 'RUNNING' OR (finished_at IS NOT NULL AND evidence_json IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_exercises_run_started
    ON exercises (run_id, started_at, id);
CREATE INDEX IF NOT EXISTS idx_exercises_status_workload
    ON exercises (status, workload_id, finished_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_running_exercise
    ON exercises (status) WHERE status = 'RUNNING';

CREATE TABLE IF NOT EXISTS request_keys (
    kind        TEXT NOT NULL,
    key         TEXT NOT NULL,
    digest      TEXT NOT NULL CHECK (length(digest) = 64),
    resource_id TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);

CREATE TABLE IF NOT EXISTS backup_records (
    fixture         TEXT NOT NULL,
    version         INTEGER NOT NULL,
    snapshot_id     TEXT NOT NULL,
    policy          TEXT NOT NULL,
    logical_time    TIMESTAMPTZ NOT NULL,
    manifest_digest TEXT NOT NULL CHECK (length(manifest_digest) = 64),
    PRIMARY KEY (fixture, version, snapshot_id)
);

CREATE TABLE IF NOT EXISTS scheduled_backups (
    policy_id    TEXT NOT NULL,
    window_ts    BIGINT NOT NULL,
    retain_until BIGINT NOT NULL,
    proof_json   JSONB NOT NULL,
    PRIMARY KEY (policy_id, window_ts)
);

CREATE INDEX IF NOT EXISTS idx_scheduled_backups_window
    ON scheduled_backups (window_ts DESC, policy_id);

CREATE TABLE IF NOT EXISTS audit (
    seq      BIGSERIAL PRIMARY KEY,
    kind     TEXT NOT NULL CHECK (kind IN ('run', 'exercise')),
    ref      TEXT NOT NULL,
    digest   TEXT NOT NULL CHECK (length(digest) = 64),
    previous TEXT NOT NULL CHECK (length(previous) = 64),
    hash     TEXT NOT NULL CHECK (length(hash) = 64)
);

CREATE INDEX IF NOT EXISTS idx_audit_kind_ref
    ON audit (kind, ref);

-- Serialize audit-chain appends across replicas using pg_advisory_xact_lock(hashtext('recoverready_audit')).
CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'the audit chain is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_no_update ON audit;
CREATE TRIGGER audit_no_update
    BEFORE UPDATE ON audit FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();

DROP TRIGGER IF EXISTS audit_no_delete ON audit;
CREATE TRIGGER audit_no_delete
    BEFORE DELETE ON audit FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();
