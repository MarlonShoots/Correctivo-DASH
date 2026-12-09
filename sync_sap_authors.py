"""Actualiza la caché local de autores SAP desde el directorio corporativo."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import database
from phone_directory import load_directory_user
from sources import extract_sap_author


DATABASE_PATH = Path(__file__).parent / "instance" / "correctivo_hf.sqlite3"
AUTHOR_ID_PATTERN = re.compile(r"^[A-Z]{2,8}\d{3,8}$")
REFRESH_DAYS = 30


def pending_author_ids(database_path: Path) -> list[str]:
    """Devuelve autores sin consulta válida reciente, sin consultar la red."""
    with database.connect(database_path) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS sap_author_directory_cache "
            "(user_id TEXT PRIMARY KEY, name TEXT NOT NULL, "
            "checked_at TEXT NOT NULL DEFAULT (datetime('now')))"
        )
        details = connection.execute("SELECT DISTINCT detail FROM sap_orders").fetchall()
        fresh = {
            row["user_id"] for row in connection.execute(
                "SELECT user_id FROM sap_author_directory_cache "
                "WHERE date(checked_at) > date('now', ?)",
                (f"-{REFRESH_DAYS} days",),
            )
        }
    authors = {extract_sap_author(row["detail"]).upper() for row in details}
    return sorted(user_id for user_id in authors if AUTHOR_ID_PATTERN.fullmatch(user_id) and user_id not in fresh)


def sync_authors(database_path: Path) -> tuple[int, int]:
    """Actualiza solo coincidencias verificadas y conserva datos ante fallos."""
    authors = pending_author_ids(database_path)
    resolved = 0
    for user_id in authors:
        user = load_directory_user(user_id)
        if not user or str(user.get("user_id", "")).upper() != user_id:
            continue
        name = " ".join(str(user.get("name") or "").split())[:100]
        if not name:
            continue
        with database.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO sap_author_directory_cache (user_id, name) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, checked_at=datetime('now')",
                (user_id, name),
            )
        resolved += 1
    return resolved, len(authors) - resolved


def main() -> None:
    """Ejecuta la sincronización de autores sin generar archivos de exportación."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    arguments = parser.parse_args()
    if not arguments.database.is_file():
        parser.error("No se encontró la base de datos del dashboard.")
    resolved, unresolved = sync_authors(arguments.database)
    print(f"Autores actualizados={resolved}, sin resolver={unresolved}", flush=True)
    if unresolved:
        raise SystemExit(1)


if __name__ == "__main__":
    main()