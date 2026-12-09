"""Reconcilia exportes SAP locales y REDTAG histórico con SQLite."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import database
from redtag_source import load_closed_redtags, load_redtag_assignment_cards
from sources import _parse_sap_export, load_sap_operational_day, sap_shift_for_timestamp


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
REDTAG_DETAIL_URL = "http://10.107.194.72/ingenieria/redtag/static/phpscripts/mysql/dash_totals.php"
REDTAG_ASSIGNMENT_URL = "http://10.107.194.72/ingenieria/redtag/static/phpscripts/mysql/tabla_dash.php"
SAP_REPORT_URL = "http://cl01sv34a:8050/reporte/{date}"


def reconcile_sap_exports(start_date: date, end_date: date) -> tuple[int, int]:
    """Importa exportes SAP disponibles y completa Work SAP que esté en cero."""
    imported_orders = 0
    enriched_orders = 0
    for workbook_path in sorted((ROOT / "sap_exports").glob("semaforo_*.xlsx")):
        try:
            orders = _parse_sap_export(workbook_path, "")
        except (OSError, ValueError):
            continue
        orders = [
            order for order in orders
            if start_date <= date.fromisoformat(order["occurred_at"][6:10] + "-" + order["occurred_at"][3:5] + "-" + order["occurred_at"][:2]) <= end_date
        ]
        if not orders:
            continue
        database.save_sap_orders(DATABASE_PATH, orders, source_kind="sap-export")
        imported_orders += len(orders)
        enriched_orders += database.enrich_sap_work(DATABASE_PATH, orders)
    return imported_orders, enriched_orders


def reconcile_sap_live(start_date: date, end_date: date) -> None:
    """Respalda Semáforo por día operativo y reporta las órdenes TBM por turno."""
    days = []
    current_day = start_date
    while current_day <= end_date:
        days.append(current_day)
        current_day += timedelta(days=1)
    _reconcile_sap_live_days(days)


def reconcile_sap_live_empty_shifts(start_date: date, end_date: date) -> None:
    """Revalida sólo días operativos con al menos un turno TBM sin órdenes."""
    candidates = []
    current_day = start_date
    while current_day <= end_date:
        shift_counts = {"Noche": 0, "Mañana": 0, "Tarde": 0}
        for order in database.list_sap_orders(DATABASE_PATH, current_day.isoformat()):
            if order["area"] == "TBM":
                shift = sap_shift_for_timestamp(
                    date.fromisoformat(
                        order["occurred_at"][6:10] + "-" + order["occurred_at"][3:5] + "-" + order["occurred_at"][:2]
                    ).isoformat() + "T" + order["occurred_at"][11:]
                )
                if shift:
                    shift_counts[shift] += 1
        if any(count == 0 for count in shift_counts.values()):
            candidates.append(current_day)
        current_day += timedelta(days=1)
    print(f"SAP: {len(candidates)} días candidatos con turno TBM vacío")
    _reconcile_sap_live_days(candidates)


def _reconcile_sap_live_days(days: list[date]) -> None:
    """Consulta y guarda Semáforo secuencialmente para los días indicados."""
    for current_day in days:
        orders, source = load_sap_operational_day(
            current_day.isoformat(), ROOT, SAP_REPORT_URL, force_live=True
        )
        if source["status"] == "ok":
            database.save_sap_orders(DATABASE_PATH, orders, source_kind="web")
            database.enrich_sap_downtime(DATABASE_PATH, orders)
            database.enrich_sap_work(DATABASE_PATH, orders)
            shift_counts = {"Noche": 0, "Mañana": 0, "Tarde": 0}
            for order in database.list_sap_orders(DATABASE_PATH, current_day.isoformat()):
                if order["area"] == "TBM":
                    shift = sap_shift_for_timestamp(
                        date.fromisoformat(
                            order["occurred_at"][6:10] + "-" + order["occurred_at"][3:5] + "-" + order["occurred_at"][:2]
                        ).isoformat() + "T" + order["occurred_at"][11:]
                    )
                    if shift:
                        shift_counts[shift] += 1
            print(f"{current_day}: SAP={len(orders)}, TBM={shift_counts}")
        else:
            print(f"{current_day}: SAP no disponible ({source['detail']})")


def reconcile_redtags(start_date: date, end_date: date) -> None:
    """Recarga cierres y tarjetas REDTAG por mes de forma secuencial."""
    current_month = start_date.replace(day=1)
    while current_month <= end_date:
        month = current_month.strftime("%Y-%m")
        redtags, redtag_source = load_closed_redtags(month, REDTAG_DETAIL_URL)
        if redtag_source["status"] == "ok":
            database.save_closed_redtags(DATABASE_PATH, redtags)
        cards, card_source = load_redtag_assignment_cards(month, REDTAG_ASSIGNMENT_URL)
        if card_source["status"] == "ok":
            database.save_redtag_assignment_cards(DATABASE_PATH, cards)
        print(f"{month}: cierres={len(redtags)} ({redtag_source['status']}), tarjetas={len(cards)} ({card_source['status']})")
        current_month = (current_month.replace(day=28).replace(day=1) + __import__("datetime").timedelta(days=32)).replace(day=1)


def main() -> None:
    """Ejecuta las reconciliaciones solicitadas dentro de un intervalo cerrado."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", type=date.fromisoformat, required=True)
    parser.add_argument("--to-date", type=date.fromisoformat, required=True)
    parser.add_argument("--sap-exports", action="store_true")
    parser.add_argument("--sap-live", action="store_true")
    parser.add_argument("--sap-live-empty-shifts", action="store_true")
    parser.add_argument("--redtags", action="store_true")
    arguments = parser.parse_args()
    if arguments.from_date > arguments.to_date:
        raise SystemExit("--from-date no puede ser mayor que --to-date.")
    if not arguments.sap_exports and not arguments.sap_live and not arguments.sap_live_empty_shifts and not arguments.redtags:
        raise SystemExit("Indique --sap-exports, --sap-live, --redtags o una combinación.")
    database.initialize(DATABASE_PATH)
    if arguments.sap_exports:
        imported, enriched = reconcile_sap_exports(arguments.from_date, arguments.to_date)
        print(f"SAP: exportes={imported}, Work completado={enriched}")
    if arguments.sap_live:
        reconcile_sap_live(arguments.from_date, arguments.to_date)
    if arguments.sap_live_empty_shifts:
        reconcile_sap_live_empty_shifts(arguments.from_date, arguments.to_date)
    if arguments.redtags:
        reconcile_redtags(arguments.from_date, arguments.to_date)


if __name__ == "__main__":
    main()
