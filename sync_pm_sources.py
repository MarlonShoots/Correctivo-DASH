"""Sincroniza avisos preventivos N2/ZM03 desde SAP RFC hacia SQLite."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import database
from pm_source import fetch_pm_checks, fetch_pm_created_orders
from sap_rfc import RFC_TIMEOUT_SECONDS, connection_parameters, load_rfc_environment


DATABASE_PATH = Path(__file__).parent / "instance" / "correctivo_hf.sqlite3"


def refresh_open_orders(connection, pending: list[dict]) -> None:
    """Revisa cada orden, aislando datos inválidos sin omitir las restantes."""
    failures = 0
    for start in range(0, len(pending), 30):
        numbers = [row["sap_order"] for row in pending[start:start + 30]]
        try:
            checks = fetch_pm_checks(connection, numbers)
        except ValueError:
            checks = []
            for number in numbers:
                try:
                    checks.extend(fetch_pm_checks(connection, [number]))
                except ValueError as error:
                    failures += 1
                    print(f"Orden {number} sin verificar: {error}", file=sys.stderr, flush=True)
        database.update_pm_checks(DATABASE_PATH, checks)
        print(f"Estados comprobados: {min(start + 30, len(pending))}/{len(pending)}", flush=True)
    if failures:
        raise RuntimeError(f"No se pudieron verificar {failures} órdenes PM; revise el registro.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sincroniza PM N2/ZM03 desde SAP RFC.")
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--from-date", type=date.fromisoformat)
    parser.add_argument("--to-date", type=date.fromisoformat)
    arguments = parser.parse_args()
    if arguments.date and (arguments.from_date or arguments.to_date):
        parser.error("Use --date o --from-date/--to-date.")
    if bool(arguments.from_date) != bool(arguments.to_date):
        parser.error("Debe indicar ambas fechas del rango.")
    load_rfc_environment()
    database.initialize(DATABASE_PATH)
    last_import = database.pm_sync_date(DATABASE_PATH)
    recovery_start = date.today() - timedelta(days=6)
    if last_import:
        recovery_start = min(date.fromisoformat(last_import), recovery_start)
    start_date = arguments.date or arguments.from_date or recovery_start
    end_date = arguments.date or arguments.to_date or date.today()
    if start_date > end_date:
        parser.error("La fecha inicial no puede ser posterior a la final.")
    from pyrfc import Connection

    connection = Connection(config={"timeout": RFC_TIMEOUT_SECONDS}, **connection_parameters())
    try:
        for offset in range((end_date - start_date).days + 1):
            selected_date = start_date + timedelta(days=offset)
            orders = fetch_pm_created_orders(connection, selected_date)
            checks = fetch_pm_checks(connection, [order["sap_order"] for order in orders])
            statuses = {check["sap_order"]: check["status"] for check in checks}
            for order in orders:
                order["status"] = statuses[order["sap_order"].lstrip("0")]
            database.save_pm_orders(DATABASE_PATH, orders, "rfc")
            database.update_pm_checks(DATABASE_PATH, checks)
            if not (arguments.date or arguments.from_date):
                database.set_pm_sync_date(DATABASE_PATH, selected_date.isoformat())
            print(f"{selected_date.isoformat()}: importadas={len(orders)}", flush=True)

        pending = database.pm_orders_to_check(DATABASE_PATH, (date.today() - timedelta(days=7)).isoformat())
        refresh_open_orders(connection, pending)
    finally:
        connection.close()


if __name__ == "__main__":
    main()