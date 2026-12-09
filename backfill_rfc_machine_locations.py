"""Completa equipos HF en avisos RFC históricos sin crear órdenes nuevas."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import database
from rfc_snapshot_compare import load_rfc_orders
from sap_rfc import load_rfc_environment


DATABASE_PATH = Path(__file__).parent / "instance" / "correctivo_hf.sqlite3"


def notification_key(value: object) -> str:
    """Devuelve la clave canónica de un aviso SAP."""
    return str(value or "").strip().lstrip("0") or "0"


def area_build_notification_keys(sync_date: date) -> set[str]:
    """Obtiene únicamente avisos existentes que requieren ubicación técnica."""
    with database.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            """
            SELECT notification
            FROM sap_orders
            WHERE equipment = 'AREA-BUILD'
              AND occurred_at LIKE ?
            """,
                        (f"{sync_date:%d/%m/%Y} %",),
        ).fetchall()
    return {notification_key(row["notification"]) for row in rows if row["notification"]}


def backfill_date(sync_date: date) -> tuple[int, int]:
    """Actualiza las ubicaciones RFC de los avisos existentes de una fecha."""
    existing_keys = area_build_notification_keys(sync_date)
    if not existing_keys:
        return 0, 0
    orders, source = load_rfc_orders(
        sync_date,
        include_work=False,
        include_related_details=True,
        include_confirmations=True,
    )
    if source["status"] != "ok":
        raise RuntimeError(f"RFC no disponible para {sync_date}: {source['detail']}")
    matching_orders = [
        order for order in orders if notification_key(order.get("notification")) in existing_keys
    ]
    database.save_sap_orders(DATABASE_PATH, matching_orders, source_kind="rfc")
    resolved_count = sum(order["equipment"] != "AREA-BUILD" for order in matching_orders)
    return len(matching_orders), resolved_count


def parse_arguments() -> argparse.Namespace:
    """Valida un rango explícito para impedir recargas accidentales."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", required=True, type=date.fromisoformat)
    parser.add_argument("--to-date", required=True, type=date.fromisoformat)
    arguments = parser.parse_args()
    if arguments.from_date > arguments.to_date:
        parser.error("--from-date no puede ser mayor que --to-date.")
    return arguments


def main() -> None:
    """Completa ubicaciones HF para los avisos Correctivo existentes en el rango."""
    arguments = parse_arguments()
    load_rfc_environment()
    span = (arguments.to_date - arguments.from_date).days
    for offset in range(span + 1):
        sync_date = arguments.from_date + timedelta(days=offset)
        matched_count, resolved_count = backfill_date(sync_date)
        print(f"{sync_date}: coincidencias={matched_count}, ubicaciones HF={resolved_count}")


if __name__ == "__main__":
    main()