from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlmodel import SQLModel

import athena.db.models  # noqa: F401
from athena.db import Database


def test_migrations_create_the_schema(tmp_path: Path) -> None:
    db = Database(tmp_path / "athena.db")
    db.migrate()
    assert {"users", "sessions", "alembic_version"} <= set(inspect(db.engine).get_table_names())


def test_migrate_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "athena.db")
    db.migrate()
    db.migrate()


def test_models_match_migrations(tmp_path: Path) -> None:
    """Fails when a model changes without a matching Alembic migration."""
    db = Database(tmp_path / "athena.db")
    db.migrate()
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), SQLModel.metadata)
    assert diff == [], f"models and migrations differ; add a migration: {diff}"


def test_database_files_are_private_to_their_owner(tmp_path) -> None:
    import stat
    import sys

    import pytest

    from athena.db.engine import Database

    if sys.platform == "win32":
        pytest.skip("POSIX permissions")
    path = tmp_path / "new-data" / "athena.db"
    path.parent.mkdir()
    path.write_bytes(b"")
    path.chmod(0o644)  # a database an earlier version left world-readable
    db = Database(path)
    db.migrate()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for extra in path.parent.glob("athena.db-*"):  # -wal, -shm
        assert stat.S_IMODE(extra.stat().st_mode) & 0o077 == 0, extra.name
    fresh = Database(tmp_path / "made" / "athena.db")
    assert stat.S_IMODE(fresh.engine.url.database and (tmp_path / "made").stat().st_mode) == 0o700


def test_private_chowns_data_dir_to_current_user(tmp_path, monkeypatch) -> None:
    """The data dir a container mounts must be writable by the user Athena runs
    as, so match it to that user — including when the dir already exists."""
    import os
    import sys

    import pytest

    from athena.db.engine import _private

    if sys.platform == "win32":
        pytest.skip("POSIX permissions")

    captured: dict[str, tuple[int, int]] = {}

    def fake_chown(path, uid, gid):
        captured["args"] = (uid, gid)

    monkeypatch.setattr(os, "getuid", lambda: 1000)
    monkeypatch.setattr(os, "getgid", lambda: 1000)
    monkeypatch.setattr(os, "chown", fake_chown)

    path = tmp_path / "existing-data" / "athena.db"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    _private(path)
    assert captured["args"] == (1000, 1000)


def test_private_chowns_data_dir_to_1000_when_running_as_root(tmp_path, monkeypatch) -> None:
    """On Linux the systemd service runs as root; a root-owned data dir can't be
    written by containers that drop to a regular user (UID 1000), so fall back to
    the usual first user, matching what @uid/@gid resolve to."""
    import os
    import sys

    import pytest

    from athena.db.engine import _private

    if sys.platform == "win32":
        pytest.skip("POSIX permissions")

    captured: dict[str, tuple[int, int]] = {}

    def fake_chown(path, uid, gid):
        captured["args"] = (uid, gid)

    monkeypatch.setattr(os, "getuid", lambda: 0)
    monkeypatch.setattr(os, "getgid", lambda: 0)
    monkeypatch.setattr(os, "chown", fake_chown)

    path = tmp_path / "existing-data" / "athena.db"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    _private(path)
    assert captured["args"] == (1000, 1000)


def test_private_without_chown_still_works(tmp_path, monkeypatch) -> None:
    """A missing chown (e.g. Windows) must not break startup."""
    import os
    import sys

    import pytest

    from athena.db.engine import Database, _private

    if sys.platform == "win32":
        pytest.skip("POSIX permissions")

    monkeypatch.setattr(os, "getuid", None)
    monkeypatch.setattr(os, "getgid", None)
    monkeypatch.setattr(os, "chown", None)

    path = tmp_path / "existing-data" / "athena.db"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    _private(path)
    db = Database(path)
    db.migrate()
