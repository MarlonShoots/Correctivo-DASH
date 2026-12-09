import sqlite3
from contextlib import closing

import pytest

from prepare_migration import WORKBOOKS, create_migration_copy


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "source"
    (root / "instance").mkdir(parents=True)
    with closing(sqlite3.connect(root / "instance" / "correctivo_hf.sqlite3")) as db:
        db.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        db.execute("INSERT INTO sample VALUES ('test data')")
        db.commit()
    for name in WORKBOOKS:
        (root / name).write_bytes(b"test workbook")
    return root


def test_migration_copies_database_and_local_sources_without_credentials(source, tmp_path):
    (source / "instance" / "session.key").write_text("test key")
    (source / "Datos Sap.txt").write_text("test credentials")
    (source / "sap_exports").mkdir()
    (source / "sap_exports" / "snapshot.xlsx").write_bytes(b"test export")
    (source / "reporte_2026-01-01.html").write_text("test report")
    destination = tmp_path / "migration"

    create_migration_copy(source, destination)

    with closing(sqlite3.connect(destination / "instance" / "correctivo_hf.sqlite3")) as db:
        assert db.execute("SELECT value FROM sample").fetchall() == [("test data",)]
    assert all((destination / name).read_bytes() == b"test workbook" for name in WORKBOOKS)
    assert (destination / "sap_exports" / "snapshot.xlsx").read_bytes() == b"test export"
    assert (destination / "reporte_2026-01-01.html").read_text() == "test report"
    assert not (destination / "instance" / "session.key").exists()
    assert not (destination / "Datos Sap.txt").exists()


def test_migration_refuses_existing_destination_without_changing_it(source, tmp_path):
    destination = tmp_path / "existing"
    destination.mkdir()
    (destination / "keep.txt").write_text("preserve")

    with pytest.raises(FileExistsError):
        create_migration_copy(source, destination)

    assert (destination / "keep.txt").read_text() == "preserve"


def test_migration_refuses_destination_inside_source(source):
    with pytest.raises(ValueError, match="fuera"):
        create_migration_copy(source, source / "migration")


def test_migration_includes_committed_wal_data(source, tmp_path):
    database = source / "instance" / "correctivo_hf.sqlite3"
    destination = tmp_path / "migration"
    with closing(sqlite3.connect(database)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO sample VALUES ('wal data')")
        db.commit()
        create_migration_copy(source, destination)
    with closing(sqlite3.connect(destination / "instance" / database.name)) as backup:
        assert backup.execute("SELECT value FROM sample ORDER BY value").fetchall() == [
            ("test data",),
            ("wal data",),
        ]


def test_migration_fails_before_creating_destination_when_input_is_missing(source, tmp_path):
    (source / WORKBOOKS[0]).unlink()
    destination = tmp_path / "migration"

    with pytest.raises(FileNotFoundError):
        create_migration_copy(source, destination)

    assert not destination.exists()
