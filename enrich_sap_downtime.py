"""Completa las órdenes Semáforo con el Downtime del reporte SAP histórico."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

import database
from sources import parse_sap_report


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
SAP_REPORT_URL = "http://cl01sv34a:8050/reporte/{date}"


def dates_between(start: date, end: date):
    """Genera fechas inclusivas para consultar el reporte histórico."""
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def load_web_report(day: date) -> list[dict]:
    """Consulta el reporte web directamente, sin priorizar exportes locales."""
    request = Request(SAP_REPORT_URL.format(date=day.isoformat()), headers={"User-Agent": "Correctivo-HF/1.0"})
    with urlopen(request, timeout=15) as response:
        return parse_sap_report(response.read().decode("utf-8", errors="replace"))


def main() -> None:
    """Actualiza Downtime de órdenes existentes para el rango indicado."""
    parser = argparse.ArgumentParser(description="Completa Downtime SAP histórico desde el reporte web.")
    parser.add_argument("--from-date", required=True, type=date.fromisoformat)
    parser.add_argument("--to-date", required=True, type=date.fromisoformat)
    arguments = parser.parse_args()
    if arguments.from_date > arguments.to_date:
        raise SystemExit("--from-date no puede ser mayor que --to-date.")
    database.initialize(DATABASE_PATH)
    updated = 0
    for day in dates_between(arguments.from_date, arguments.to_date):
        orders = load_web_report(day)
        matched = database.enrich_sap_downtime(DATABASE_PATH, orders)
        updated += matched
        print(f"{day}: reporte={len(orders)}, órdenes actualizadas={matched}")
    print(f"Total actualizado={updated}")


if __name__ == "__main__":
    main()