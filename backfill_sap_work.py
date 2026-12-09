"""Completa Work SAP histórico desde RFC sin sobrescribir valores existentes."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta

import database
from rfc_snapshot_compare import load_rfc_orders
from sap_rfc import load_rfc_environment
from sync_sources import DATABASE_PATH


def pending_work_dates(start_date: date, end_date: date) -> list[date]:
    """Devuelve los días con órdenes locales cuyo Work aún no fue confirmado."""
    pending_dates = set()
    with database.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            """
            SELECT occurred_at
            FROM sap_orders
                        WHERE work <= 0 AND source_kind IN ('rfc', 'web')
            """
        ).fetchall()
    for row in rows:
        try:
            occurred_at = datetime.strptime(row["occurred_at"], "%d/%m/%Y %H:%M")
        except (TypeError, ValueError):
            continue
        selected_date = occurred_at.date()
        if start_date <= selected_date <= end_date:
            pending_dates.add(selected_date)
    return sorted(pending_dates)


def main() -> None:
    """Consulta sólo días con Work pendiente y actualiza la caché local de forma idempotente."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", required=True, type=date.fromisoformat)
    parser.add_argument("--to-date", required=True, type=date.fromisoformat)
    arguments = parser.parse_args()
    if arguments.from_date > arguments.to_date:
        raise SystemExit("--from-date no puede ser mayor que --to-date.")

    try:
        import pyrfc  # noqa: F401
    except ImportError as error:
        raise SystemExit("El intérprete actual no tiene pyrfc; use .venv-rfc.") from error

    database.initialize(DATABASE_PATH)
    load_rfc_environment()
    incomplete = False
    for selected_date in pending_work_dates(arguments.from_date, arguments.to_date):
        orders, source = load_rfc_orders(
            selected_date,
            include_work=True,
            include_related_details=True,
            include_confirmations=True,
        )
        if source["status"] not in {"ok", "partial"}:
            print(f"{selected_date}: RFC no disponible ({source['detail']})")
            incomplete = True
            continue
        if source["status"] == "partial":
            print(f"{selected_date}: lectura parcial ({source['detail']})")
            incomplete = True
        updated = database.enrich_sap_work(DATABASE_PATH, orders)
        print(f"{selected_date}: órdenes RFC={len(orders)}, Work confirmado={updated}")
    if incomplete:
        raise SystemExit("No se pudo confirmar todo el Work SAP solicitado.")


if __name__ == "__main__":
    main()