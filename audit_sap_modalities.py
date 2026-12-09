"""Contrasta modalidades SAP con una copia de auditoría, sin modificar la base activa."""

from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from sap_damage import parse_damage_detail
from sap_rfc import connection_parameters, load_rfc_environment


def create_audit(source_path: Path, audit_path: Path) -> None:
    """Registra el estado inicial de cada parada confirmada en una base independiente."""
    if source_path.resolve() == audit_path.resolve() or audit_path.exists():
        raise ValueError("La auditoría debe usar un archivo nuevo distinto de la base original.")
    with closing(sqlite3.connect(f"{source_path.resolve().as_uri()}?mode=ro", uri=True)) as source:
        rows = source.execute(
            """SELECT notification_key, equipment, stop_confirmed, minutes, defect_type, updated_at
               FROM sap_damage_details WHERE stop_confirmed = 1 AND minutes > 0
               ORDER BY notification_key"""
        ).fetchall()
    with closing(sqlite3.connect(audit_path)) as audit, audit:
        audit.execute(
            """CREATE TABLE audit (
                notification_key TEXT PRIMARY KEY, equipment TEXT NOT NULL,
                stop_confirmed INTEGER NOT NULL, minutes REAL NOT NULL,
                old_defect TEXT NOT NULL, updated_at TEXT NOT NULL,
                new_defect TEXT, status TEXT NOT NULL DEFAULT 'pending'
            )"""
        )
        audit.executemany(
            "INSERT INTO audit (notification_key, equipment, stop_confirmed, minutes, old_defect, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )


def audit_modalities(audit_path: Path, connection) -> tuple[int, int]:
    """Consulta SAP y guarda resultados verificables sin escribir en la base original."""
    checked = failed = consecutive_errors = 0
    with closing(sqlite3.connect(audit_path)) as audit, audit:
        notifications = audit.execute("SELECT notification_key FROM audit WHERE status = 'pending' ORDER BY notification_key").fetchall()
        for (notification,) in notifications:
            try:
                response = connection.call("BAPI_ALM_NOTIF_GET_DETAIL", NUMBER=notification.zfill(12))
                defect = parse_damage_detail(notification, response)["defect_type"]
                audit.execute("UPDATE audit SET new_defect = ?, status = 'ok' WHERE notification_key = ?", (defect, notification))
                checked += 1
                consecutive_errors = 0
            except Exception as error:
                audit.execute("UPDATE audit SET status = 'error' WHERE notification_key = ?", (notification,))
                print(f"Error RFC: {type(error).__name__}", flush=True)
                failed += 1
                consecutive_errors += 1
            if (checked + failed) % 100 == 0:
                audit.commit()
                print(f"Avisos revisados: {checked + failed}/{len(notifications)}; errores: {failed}", flush=True)
            if consecutive_errors >= 3:
                break
    return checked, failed


def apply_audit(source_path: Path, audit_path: Path) -> tuple[int, int]:
    """Aplica categorías verificadas solo a filas que no cambiaron desde la auditoría."""
    if source_path.resolve() == audit_path.resolve() or not source_path.is_file() or not audit_path.is_file():
        raise ValueError("La auditoría y la base original deben ser archivos distintos existentes.")
    with closing(sqlite3.connect(f"{audit_path.resolve().as_uri()}?mode=ro", uri=True)) as audit:
        if audit.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("La auditoría no pasó la revisión de integridad.")
        if audit.execute("SELECT count(*) FROM audit WHERE status <> 'ok' OR new_defect IS NULL").fetchone()[0]:
            raise ValueError("La auditoría contiene avisos pendientes o con errores.")
        rows = audit.execute(
            """SELECT new_defect, notification_key, equipment, stop_confirmed, minutes, old_defect, updated_at
               FROM audit WHERE old_defect <> new_defect"""
        ).fetchall()
    updated = 0
    with closing(sqlite3.connect(f"{source_path.resolve().as_uri()}?mode=rw", uri=True, timeout=30)) as source, source:
        source.execute("BEGIN IMMEDIATE")
        for row in rows:
            cursor = source.execute(
                """UPDATE sap_damage_details SET defect_type = ?
                   WHERE notification_key = ? AND equipment = ? AND stop_confirmed = ?
                     AND minutes = ? AND defect_type = ? AND updated_at = ?""", row,
            )
            updated += cursor.rowcount
        if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("La base original no pasó la revisión de integridad.")
    return updated, len(rows) - updated


def main() -> None:
    """Ejecuta una auditoría RFC en un archivo nuevo y cierra la conexión."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--audit-file", type=Path, required=True)
    arguments = parser.parse_args()
    create_audit(arguments.database, arguments.audit_file)
    from pyrfc import Connection

    load_rfc_environment()
    connection = Connection(config={"timeout": 10}, **connection_parameters())
    try:
        checked, failed = audit_modalities(arguments.audit_file, connection)
    finally:
        connection.close()
    print(f"Auditoría: revisados={checked}, errores={failed}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()