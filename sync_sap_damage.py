"""Sincroniza detalles de avería SAP para el indicador de ofensores."""

from __future__ import annotations

import argparse
from datetime import date, datetime, time as day_time, timedelta
from pathlib import Path
import time

import database
from rfc_export_pm_probe import read_table
from sap_damage import parse_damage_detail, parse_notification_text
from sap_rfc import connection_parameters, load_rfc_environment


DATABASE_PATH = Path(__file__).parent / "instance" / "correctivo_hf.sqlite3"


def pending_notifications(database_path: Path, start_date: str, end_date: str, limit: int, refresh: bool = False) -> list[str]:
    """Selecciona avisos sin detalle y luego detalles antiguos del período."""
    with database.connect(database_path) as connection:
        rows = connection.execute(
                """SELECT DISTINCT COALESCE(NULLIF(orders.notification_key, ''), links.notification_key) AS notification_key, damage.updated_at
               FROM sap_orders AS orders
                    LEFT JOIN sap_damage_order_links AS links ON links.order_id = orders.id AND links.sap_order = orders.sap_order
                    LEFT JOIN sap_damage_details AS damage ON damage.notification_key = COALESCE(NULLIF(orders.notification_key, ''), links.notification_key)
                    WHERE upper(trim(orders.area)) = 'TBM' AND COALESCE(NULLIF(orders.notification_key, ''), links.notification_key, '') <> ''
                 AND substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                     || '-' || substr(orders.occurred_at, 1, 2) BETWEEN ? AND ?
                 AND (? OR damage.updated_at IS NULL OR damage.updated_at < datetime('now', '-6 hours'))
               ORDER BY damage.updated_at IS NOT NULL, damage.updated_at, notification_key
               LIMIT ?""",
            (start_date, end_date, refresh, limit),
        ).fetchall()
    return [row["notification_key"] for row in rows]


def pending_notification_texts(database_path: Path, start_date: str, end_date: str, limit: int) -> list[str]:
    """Selecciona avisos con parada visible en KPI cuyo texto aún no fue consultado."""
    with database.connect(database_path) as connection:
        rows = connection.execute(
            """SELECT DISTINCT damage.notification_key
               FROM sap_orders AS orders
               LEFT JOIN sap_damage_order_links AS links ON links.order_id = orders.id AND links.sap_order = orders.sap_order
               JOIN sap_damage_details AS damage ON damage.notification_key = COALESCE(NULLIF(orders.notification_key, ''), links.notification_key)
               LEFT JOIN sap_notification_texts AS texts ON texts.notification_key = damage.notification_key
               WHERE upper(trim(orders.area)) = 'TBM' AND damage.stop_confirmed = 1
                 AND damage.minutes > 0 AND trim(damage.equipment) <> '' AND texts.notification_key IS NULL
                 AND substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                     || '-' || substr(orders.occurred_at, 1, 2) BETWEEN ? AND ?
               ORDER BY damage.notification_key LIMIT ?""",
            (start_date, end_date, limit),
        ).fetchall()
    return [row["notification_key"] for row in rows]


def backfill_notification_texts(database_path: Path, start_date: date, end_date: date, limit: int, max_seconds: int) -> tuple[int, int, int]:
    """Consulta textos faltantes sin alterar las paradas ni las órdenes originales."""
    from pyrfc import Connection

    database.initialize_sap_damage(database_path)
    notifications = pending_notification_texts(database_path, start_date.isoformat(), end_date.isoformat(), limit)
    load_rfc_environment()
    deadline = time.monotonic() + max_seconds
    saved = failed = 0
    connection = Connection(config={"timeout": 10}, **connection_parameters())
    try:
        for notification in notifications:
            if time.monotonic() >= deadline:
                break
            try:
                response = connection.call("BAPI_ALM_NOTIF_GET_DETAIL", NUMBER=notification.zfill(12))
                detail = parse_damage_detail(notification, response)
                text = parse_notification_text(response)
                if text is None:
                    raise ValueError("SAP no entregó el campo de texto largo.")
                database.save_sap_notification_text(database_path, detail["notification_key"], text)
                saved += 1
            except Exception as error:
                print(f"Error al consultar texto SAP: {type(error).__name__}", flush=True)
                failed += 1
                if failed >= 3:
                    break
            if (saved + failed) % 100 == 0:
                print(f"Textos consultados={saved}, errores={failed}", flush=True)
    finally:
        connection.close()
    return saved, failed, len(notifications) - saved - failed


def backfill_damage_intervals(database_path: Path, start_date: date, end_date: date, limit: int, max_seconds: int) -> tuple[int, int, int]:
    """Recupera fechas de avería aún no consultadas sin modificar otros datos."""
    from pyrfc import Connection

    database.initialize_sap_damage(database_path)
    with database.connect(database_path) as db:
        rows = db.execute(
            """SELECT DISTINCT damage.notification_key
               FROM sap_orders AS orders
               LEFT JOIN sap_damage_order_links AS links ON links.order_id = orders.id AND links.sap_order = orders.sap_order
               JOIN sap_damage_details AS damage ON damage.notification_key = COALESCE(NULLIF(orders.notification_key, ''), links.notification_key)
               WHERE upper(trim(orders.area)) = 'TBM' AND damage.stop_confirmed = 1
                 AND damage.minutes > 0 AND damage.interval_checked = 0
                 AND substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                     || '-' || substr(orders.occurred_at, 1, 2) BETWEEN ? AND ?
               ORDER BY damage.notification_key LIMIT ?""",
            (start_date.isoformat(), end_date.isoformat(), limit),
        ).fetchall()
    load_rfc_environment()
    deadline = time.monotonic() + max_seconds
    saved = failed = 0
    connection = Connection(config={"timeout": 10}, **connection_parameters())
    try:
        for row in rows:
            if time.monotonic() >= deadline:
                break
            try:
                notification = row["notification_key"]
                response = connection.call("BAPI_ALM_NOTIF_GET_DETAIL", NUMBER=notification.zfill(12))
                detail = parse_damage_detail(notification, response)
                with database.connect(database_path) as db:
                    db.execute(
                        """UPDATE sap_damage_details SET malfunction_start = ?, malfunction_end = ?,
                           interval_checked = 1 WHERE notification_key = ?""",
                        (detail["malfunction_start"], detail["malfunction_end"], notification),
                    )
                saved += 1
            except Exception as error:
                print(f"Error al consultar fechas de avería SAP: {type(error).__name__}", flush=True)
                failed += 1
                if failed >= 3:
                    break
    finally:
        connection.close()
    return saved, failed, len(rows) - saved - failed


def resolve_order_notifications(connection, database_path: Path, start_date: str, end_date: str, limit: int, deadline: float) -> int:
    """Vincula órdenes TBM sin aviso cuando AFIH confirma una única relación L504."""
    with database.connect(database_path) as db:
        candidates = db.execute(
            """SELECT orders.id, orders.sap_order FROM sap_orders AS orders
               LEFT JOIN sap_damage_order_links AS links ON links.order_id = orders.id AND links.sap_order = orders.sap_order
               WHERE upper(trim(orders.area)) = 'TBM' AND trim(orders.notification_key) = '' AND links.order_id IS NULL
                 AND substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                     || '-' || substr(orders.occurred_at, 1, 2) BETWEEN ? AND ?
               ORDER BY orders.id LIMIT ?""", (start_date, end_date, limit),
        ).fetchall()
    candidates = [(row["id"], row["sap_order"].strip()) for row in candidates if row["sap_order"].strip().isdigit() and len(row["sap_order"].strip()) <= 12]
    saved = 0
    for offset in range(0, len(candidates), 3):
        if time.monotonic() >= deadline:
            break
        batch = candidates[offset:offset + 3]
        numbers = ",".join(f"'{number.zfill(12)}'" for _, number in batch)
        rows = read_table(connection, "AFIH", ("AUFNR", "QMNUM", "IWERK"), [f"AUFNR IN ({numbers})"], 100)
        for order_id, number in batch:
            matches = {row["QMNUM"].lstrip("0") for row in rows if row.get("AUFNR", "").lstrip("0") == number.lstrip("0") and row.get("IWERK") == "L504" and row.get("QMNUM", "").isdigit() and row["QMNUM"].lstrip("0")}
            if len(matches) != 1:
                continue
            with database.connect(database_path) as db:
                cursor = db.execute(
                    """INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key)
                       SELECT id, sap_order, ? FROM sap_orders WHERE id = ? AND sap_order = ? AND trim(notification_key) = ''
                       ON CONFLICT(order_id) DO NOTHING""", (next(iter(matches)), order_id, number),
                )
                saved += cursor.rowcount
    return saved


def synchronize(database_path: Path, start_date: date, end_date: date, limit: int, max_seconds: int, refresh: bool = False) -> tuple[int, int, int]:
    """Consulta avisos acotados y conserva cada resultado válido sin borrar datos."""
    from pyrfc import Connection

    database.initialize_sap_damage(database_path)
    load_rfc_environment()
    saved = failed = 0
    deadline = time.monotonic() + max_seconds
    connection = Connection(config={"timeout": 10}, **connection_parameters())
    try:
        resolve_order_notifications(connection, database_path, start_date.isoformat(), end_date.isoformat(), limit, deadline)
        notifications = pending_notifications(database_path, start_date.isoformat(), end_date.isoformat(), limit, refresh)
        for notification in notifications:
            if time.monotonic() >= deadline:
                break
            try:
                if not notification.isdigit() or len(notification) > 12:
                    raise ValueError("Número de aviso inválido")
                response = connection.call("BAPI_ALM_NOTIF_GET_DETAIL", NUMBER=notification.zfill(12))
                detail = parse_damage_detail(notification, response)
                database.save_sap_damage_details(database_path, [detail])
                text = parse_notification_text(response)
                if text is not None:
                    database.save_sap_notification_text(database_path, detail["notification_key"], text)
                saved += 1
            except Exception as error:
                print(f"Error al consultar detalle SAP: {type(error).__name__}", flush=True)
                failed += 1
                if failed >= 3:
                    break
    finally:
        connection.close()
    return saved, failed, len(notifications) - saved - failed


def review_notifications(database_path: Path, start_date: date, end_date: date, limit: int) -> list[str]:
    """Selecciona avisos únicos por fecha de aviso o intervalo de avería conocido."""
    window_start = datetime.combine(start_date - timedelta(days=1), day_time(23)).isoformat()
    window_end = datetime.combine(end_date, day_time(23)).isoformat()
    with database.connect(database_path) as db:
        rows = db.execute(
            """SELECT DISTINCT COALESCE(NULLIF(orders.notification_key, ''), links.notification_key) AS notification
               FROM sap_orders AS orders
               LEFT JOIN sap_damage_order_links AS links ON links.order_id = orders.id AND links.sap_order = orders.sap_order
               LEFT JOIN sap_damage_details AS damage ON damage.notification_key = COALESCE(NULLIF(orders.notification_key, ''), links.notification_key)
               WHERE upper(trim(orders.area)) = 'TBM'
                 AND COALESCE(NULLIF(orders.notification_key, ''), links.notification_key, '') <> ''
                 AND ((substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                       || '-' || substr(orders.occurred_at, 1, 2) || 'T' || substr(orders.occurred_at, 12, 5) || ':00' >= ?
                       AND substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                       || '-' || substr(orders.occurred_at, 1, 2) || 'T' || substr(orders.occurred_at, 12, 5) || ':00' < ?)
                      OR (damage.malfunction_start < ? AND damage.malfunction_end > ?))
               ORDER BY notification LIMIT ?""",
            (window_start, window_end, window_end, window_start, limit + 1),
        ).fetchall()
    if len(rows) > limit:
        raise RuntimeError(f"La revisión supera el límite de {limit} avisos; no se inició.")
    return [row["notification"] for row in rows]


def review_damage(database_path: Path, start_date: date, end_date: date, limit: int, max_seconds: int) -> tuple[int, int, int]:
    """Reconsulta todos los avisos locales del período y actualiza cada uno una vez."""
    from pyrfc import Connection

    database.initialize_sap_damage(database_path)
    load_rfc_environment()
    deadline = time.monotonic() + max_seconds
    connection = Connection(config={"timeout": 10}, **connection_parameters())
    saved = failed = 0
    try:
        resolve_order_notifications(
            connection, database_path, (start_date - timedelta(days=1)).isoformat(),
            end_date.isoformat(), limit, deadline,
        )
        notifications = review_notifications(database_path, start_date, end_date, limit)
        for notification in notifications:
            if time.monotonic() >= deadline:
                break
            try:
                if not notification.isdigit() or len(notification) > 12:
                    raise ValueError("Número de aviso inválido")
                response = connection.call("BAPI_ALM_NOTIF_GET_DETAIL", NUMBER=notification.zfill(12))
                detail = parse_damage_detail(notification, response)
                database.save_sap_damage_details(database_path, [detail])
                text = parse_notification_text(response)
                if text is not None:
                    database.save_sap_notification_text(database_path, detail["notification_key"], text)
                saved += 1
            except Exception as error:
                print(f"Error al revisar aviso SAP: {type(error).__name__}", flush=True)
                failed += 1
                if failed >= 3:
                    break
    finally:
        connection.close()
    return saved, failed, len(notifications) - saved - failed


def main() -> None:
    """Valida el período y sincroniza una cantidad limitada de avisos."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", required=True, type=date.fromisoformat)
    parser.add_argument("--to-date", required=True, type=date.fromisoformat)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--max-seconds", type=int, default=240)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--refresh", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--missing-text-only", action="store_true")
    group.add_argument("--missing-intervals-only", action="store_true")
    group.add_argument("--operational-review", action="store_true")
    arguments = parser.parse_args()
    max_limit, max_time = (5000, 3600) if arguments.operational_review else (2000, 600)
    if (arguments.from_date > arguments.to_date or arguments.to_date > date.today()
            or (arguments.to_date - arguments.from_date).days > 31
            or not 1 <= arguments.limit <= max_limit or not 1 <= arguments.max_seconds <= max_time):
        parser.error("Período o límites de sincronización no válidos.")
    if arguments.operational_review:
        saved, failed, pending = review_damage(
            arguments.database, arguments.from_date, arguments.to_date, arguments.limit, arguments.max_seconds,
        )
    elif arguments.missing_intervals_only:
        saved, failed, pending = backfill_damage_intervals(
            arguments.database, arguments.from_date, arguments.to_date, arguments.limit, arguments.max_seconds,
        )
    elif arguments.missing_text_only:
        saved, failed, pending = backfill_notification_texts(
            arguments.database, arguments.from_date, arguments.to_date, arguments.limit, arguments.max_seconds,
        )
    else:
        saved, failed, pending = synchronize(
            arguments.database, arguments.from_date, arguments.to_date, arguments.limit, arguments.max_seconds, arguments.refresh,
        )
    print(f"Detalles guardados={saved}, errores={failed}, pendientes={pending}", flush=True)
    if failed or (arguments.operational_review and pending):
        raise SystemExit(1)


if __name__ == "__main__":
    main()