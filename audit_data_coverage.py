"""Audita la cobertura local del dashboard sin llamar a sistemas corporativos."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import database
from sources import sap_shift_for_timestamp


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
REQUIRED_SAP_FIELDS = (
    "sap_order", "notification", "equipment", "description", "detail", "status",
)


def duplicate_groups(database_path: Path) -> dict[str, list[dict[str, object]]]:
    """Devuelve claves de negocio repetidas sin modificar la base local."""
    checks = {
        "sap_order_timestamp": """
            SELECT sap_order AS key_1, occurred_at AS key_2, count(*) AS count
            FROM sap_orders
            GROUP BY sap_order, occurred_at
            HAVING count(*) > 1
            ORDER BY count DESC, sap_order, occurred_at
        """,
        "sap_notification": """
            SELECT {notification_column} AS key_1, count(*) AS count
            FROM sap_orders
            WHERE trim({notification_column}) <> ''
            GROUP BY {notification_column}
            HAVING count(*) > 1
            ORDER BY count DESC, {notification_column}
        """,
        "redtag_closed": """
            SELECT tag_number AS key_1, count(*) AS count
            FROM closed_redtags
            GROUP BY tag_number
            HAVING count(*) > 1
            ORDER BY count DESC, tag_number
        """,
        "redtag_assignment": """
            SELECT tag_number AS key_1, notification AS key_2, count(*) AS count
            FROM redtag_assignment_cards
            GROUP BY tag_number, notification
            HAVING count(*) > 1
            ORDER BY count DESC, tag_number, notification
        """,
        "aps_oee_period": """
            SELECT selected_date AS key_1, selected_month AS key_2,
                   period_key AS key_3, count(*) AS count
            FROM oee_breakdown_cache
            GROUP BY selected_date, selected_month, period_key
            HAVING count(*) > 1
            ORDER BY count DESC, selected_date, selected_month, period_key
        """,
    }
    with database.connect(database_path) as connection:
        sap_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(sap_orders)").fetchall()
        }
        notification_column = (
            "notification_key" if "notification_key" in sap_columns else "notification"
        )
        checks["sap_notification"] = checks["sap_notification"].format(
            notification_column=notification_column
        )
        return {
            name: [dict(row) for row in connection.execute(query).fetchall()]
            for name, query in checks.items()
        }


def _order_date(order: dict) -> str:
    """Obtiene la fecha ISO de una orden almacenada en formato de visualización."""
    return datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M").date().isoformat()


def audit(start_date: date, end_date: date, database_path: Path = DATABASE_PATH) -> dict:
    """Resume datos disponibles, campos ausentes y snapshots APS del intervalo."""
    if start_date > end_date:
        raise ValueError("La fecha inicial no puede ser posterior a la final.")
    with database.connect(database_path) as connection:
        stored_orders = connection.execute("SELECT * FROM sap_orders").fetchall()
    orders = []
    for stored_order in stored_orders:
        order = dict(stored_order)
        try:
            if start_date.isoformat() <= _order_date(order) <= end_date.isoformat():
                orders.append(order)
        except (KeyError, TypeError, ValueError):
            continue
    days = [(start_date + timedelta(days=offset)).isoformat() for offset in range((end_date - start_date).days + 1)]
    orders_by_operational_day = {
        day: {"Noche": 0, "Mañana": 0, "Tarde": 0}
        for day in days
    }
    for order in orders:
        try:
            occurred_at = datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M")
        except (KeyError, TypeError, ValueError):
            continue
        shift = sap_shift_for_timestamp(occurred_at.isoformat())
        operational_day = occurred_at.date()
        if shift == "Noche" and occurred_at.time().hour == 23:
            operational_day += timedelta(days=1)
        operational_day_text = operational_day.isoformat()
        if operational_day_text in orders_by_operational_day and shift:
            orders_by_operational_day[operational_day_text][shift] += 1
    with database.connect(database_path) as connection:
        oee_rows = connection.execute(
            """SELECT selected_date, group_concat(period_key) AS periods, max(updated_at) AS updated_at,
                      group_concat(DISTINCT source_status) AS statuses,
                      sum(CASE WHEN period_error IS NOT NULL THEN 1 ELSE 0 END) AS error_periods
               FROM oee_breakdown_cache WHERE selected_date BETWEEN ? AND ?
               GROUP BY selected_date ORDER BY selected_date""",
            (start_date.isoformat(), end_date.isoformat()),
        ).fetchall()
        redtag_rows = connection.execute(
            """SELECT substr(closed_at, 1, 7) AS month, count(*) AS closures,
                      sum(CASE WHEN machine = '' THEN 1 ELSE 0 END) AS empty_machine,
                      sum(CASE WHEN technician = '' THEN 1 ELSE 0 END) AS empty_technician
               FROM closed_redtags WHERE closed_at BETWEEN ? AND ?
               GROUP BY month ORDER BY month""",
            (start_date.isoformat(), (end_date + timedelta(days=1)).isoformat()),
        ).fetchall()
        assignment_rows = connection.execute(
            """SELECT substr(created_at, 1, 7) AS month, count(*) AS assignments
               FROM redtag_assignment_cards WHERE created_at BETWEEN ? AND ?
               GROUP BY month ORDER BY month""",
            (start_date.isoformat(), (end_date + timedelta(days=1)).isoformat()),
        ).fetchall()
    oee_by_day = {row["selected_date"]: dict(row) for row in oee_rows}
    redtags_by_month = {row["month"]: dict(row) for row in redtag_rows}
    assignments_by_month = {row["month"]: row["assignments"] for row in assignment_rows}
    months = sorted({day[:7] for day in days})
    return {
        "interval": {"start": start_date.isoformat(), "end": end_date.isoformat()},
        "duplicates": duplicate_groups(database_path),
        "sap": {
            "backup": database.sap_backup_status(database_path, start_date, end_date),
            "orders": len(orders),
            "orders_by_day": {day: sum(_order_date(order) == day for order in orders) for day in days},
            "orders_by_source": dict(Counter(order.get("source_kind", "unknown") for order in orders)),
            "empty_required_fields": {
                field: sum(not str(order.get(field, "")).strip() for order in orders)
                for field in REQUIRED_SAP_FIELDS
            },
            "zero_work": sum(float(order.get("work") or 0) == 0 for order in orders),
            "zero_downtime": sum(float(order.get("downtime") or 0) == 0 for order in orders),
            "notified": sum("notificada" in str(order.get("status", "")).lower() for order in orders),
            "orders_by_operational_day_and_shift": orders_by_operational_day,
            "days_without_shift_orders": {
                day: [shift for shift, count in shifts.items() if count == 0]
                for day, shifts in orders_by_operational_day.items()
                if any(count == 0 for count in shifts.values())
            },
        },
        "oee": {day: oee_by_day.get(day, {"selected_date": day, "periods": None}) for day in days},
        "redtag": {
            month: {**redtags_by_month.get(month, {"closures": 0, "empty_machine": 0, "empty_technician": 0}),
                    "assignments": assignments_by_month.get(month, 0)}
            for month in months
        },
    }


def main() -> None:
    """Ejecuta la auditoría para el rango indicado, sin acceder a fuentes externas."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", type=date.fromisoformat, default=date.today().replace(day=1))
    parser.add_argument("--to-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    arguments = parser.parse_args()
    print(json.dumps(
        audit(arguments.from_date, arguments.to_date, arguments.database),
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()