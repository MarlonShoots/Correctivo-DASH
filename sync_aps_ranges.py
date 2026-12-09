"""Actualiza capturas APS de rangos cerrados para KPIs."""

from datetime import date, timedelta
from pathlib import Path
from urllib.error import URLError
from xml.etree import ElementTree

import database
from oee_source import load_oee_breakdown_range
from sync_oee_history import DATABASE_PATH, OEE_BREAKDOWN_URL


def refresh_aps_history(database_path: str | Path, summary_url: str, today: date) -> int:
    """Actualiza el día anterior, su acumulado mensual y los rangos históricos guardados."""
    yesterday = today - timedelta(days=1)
    ranges = set(database.list_aps_breakdown_ranges(database_path, today.isoformat()))
    ranges.add((yesterday.isoformat(), yesterday.isoformat()))
    ranges.add((yesterday.replace(day=1).isoformat(), yesterday.isoformat()))
    failures = []
    for start, end in sorted(ranges):
        try:
            result = load_oee_breakdown_range(summary_url, date.fromisoformat(start), date.fromisoformat(end))
            if result is None:
                raise ValueError("APS no entregó datos Breakdown.")
            database.save_aps_breakdown_range(database_path, start, end, result)
            print(f"{start} a {end}: guardado")
        except (URLError, TimeoutError, ElementTree.ParseError, ValueError) as error:
            print(f"{start} a {end}: APS no disponible ({type(error).__name__})")
            failures.append((start, end))
    if failures:
        raise RuntimeError(f"No se actualizaron {len(failures)} rangos APS; se conservan las capturas anteriores.")
    return len(ranges)


def main() -> None:
    """Prepara la base y actualiza las capturas de APS hasta el día anterior."""
    database.initialize(DATABASE_PATH)
    count = refresh_aps_history(DATABASE_PATH, OEE_BREAKDOWN_URL, date.today())
    print(f"Rangos APS actualizados: {count}")


if __name__ == "__main__":
    main()
