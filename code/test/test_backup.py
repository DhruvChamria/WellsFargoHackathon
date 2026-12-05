import subprocess

import pytest

from recoverready.backup import BackupError, Restic
from recoverready.fixtures import prepare_state


def test_backup_timeout_is_sanitized(monkeypatch, tmp_path):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("internal/private/path", 1)
    monkeypatch.setattr(subprocess, "run", timeout)
    adapter = Restic(prepare_state(tmp_path), "restic")
    with pytest.raises(BackupError, match="^RESTIC_CHECK_UNAVAILABLE$"):
        adapter._invoke("check", ["--read-data"])


def test_operations_outside_backup_boundary_are_rejected(tmp_path):
    adapter = Restic(prepare_state(tmp_path), "restic")
    with pytest.raises(BackupError, match="^BACKUP_OPERATION_NOT_APPROVED$"):
        adapter._invoke("restore", [])
