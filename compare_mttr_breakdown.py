"""Compara MTTR mensual TBM local con la tabla corporativa de Breakdown."""

from __future__ import annotations

import argparse
import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import database
import reliability


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
BREAKDOWN_URL = "http://cl01sv34a:8050/tabla_mensual_breakdown/{date}/"
MATERIAL_DELTA_MINUTES = 10.0


class _TableRowsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.current_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.current_row = []
        elif tag in {"td", "th"}:
            self.current_cell = []

    def handle_data(self, data: str) -> None:
        if self.current_cell is not None:
            self.current_cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self.current_cell is not None:
            self.current_row.append(" ".join(self.current_cell).strip())
            self.current_cell = None
        elif tag == "tr" and self.current_row:
            self.rows.append(self.current_row)


def _decimal(value: str) -> float:
    return float(value.strip().replace(".", "").replace(",", "."))


def fetch_breakdown_tbm(end_date: date) -> dict[str, float]:
    """Obtiene minutos, fallas y MTTR de la fila TBM corporativa."""
    request = Request(BREAKDOWN_URL.format(date=end_date.isoformat()), headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(request, timeout=15) as response:
            content = response.read().decode("utf-8", errors="replace")
    except (HTTPError, URLError, TimeoutError) as error:
        raise RuntimeError(f"Breakdown no disponible: {error}") from error
    parser = _TableRowsParser()
    parser.feed(content)
    for row in parser.rows:
        if row and row[0].strip().upper() == "TBM" and len(row) >= 12:
            return {"downtime_minutes": _decimal(row[5]), "events": _decimal(row[8]), "mttr_minutes": _decimal(row[11])}
    raise RuntimeError("La tabla corporativa no contiene una fila TBM válida.")


def _month_end(value: date) -> date:
    return (value.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _month_ranges(start: date, end: date) -> list[tuple[date, date]]:
    current = start.replace(day=1)
    ranges = []
    while current <= end:
        ranges.append((current, min(_month_end(current), end)))
        current = _month_end(current) + timedelta(days=1)
    return ranges


def local_tbm_events(database_path: Path, start: date, end: date) -> list[dict]:
    """Aplica la población de MTTR del dashboard, limitada al área TBM."""
    orders, _ = reliability.load_period_orders(database_path, start.isoformat(), end.isoformat())
    return [order for order in orders if order["downtime"] > 0]


def summarize(events: list[dict]) -> dict[str, float]:
    minutes = sum(event["downtime"] for event in events)
    return {
        "downtime_minutes": round(minutes, 2),
        "events": len(events),
        "unique_orders": len({event["sap_order"] for event in events}),
        "mttr_minutes": round(minutes / len(events), 2) if events else 0.0,
    }


def local_diagnostics(events: list[dict]) -> dict[str, list[dict]]:
    """Agrupa eventos TBM por día y semana para investigar una discrepancia."""
    groups: dict[str, list[dict]] = {}
    for event in events:
        day = event["occurred_date"]
        week = event["occurred_at"].date() - timedelta(days=event["occurred_at"].weekday())
        groups.setdefault(f"day:{day}", []).append(event)
        groups.setdefault(f"week:{week.isoformat()}", []).append(event)
    return {
        key: [{"period": key.split(":", maxsplit=1)[1], **summarize(value)}]
        for key, value in sorted(groups.items())
    }


def local_month_coverage(database_path: Path, month: str) -> dict[str, object]:
    """Describe cobertura y posibles duplicados TBM del mes discrepante."""
    with database.connect(database_path) as connection:
        rows = connection.execute(
            """SELECT sap_order, occurred_at, status, downtime, source_kind,
                      traffic_light_color, notification_key
               FROM sap_orders
               WHERE upper(trim(area)) = 'TBM' AND substr(occurred_at, 4, 7) = ?""",
            (month,),
        ).fetchall()
    orders = [dict(row) for row in rows]
    closed_with_downtime = [
        order for order in orders
        if reliability.is_closed(order["status"], order["traffic_light_color"])
        and float(order["downtime"] or 0) > 0
    ]
    order_timestamp_counts: dict[tuple[str, str], int] = {}
    notification_counts: dict[str, int] = {}
    source_counts: dict[str, int] = {}
    for order in orders:
        source = str(order["source_kind"] or "unknown")
        source_counts[source] = source_counts.get(source, 0) + 1
        order_key = (str(order["sap_order"]), str(order["occurred_at"]))
        order_timestamp_counts[order_key] = order_timestamp_counts.get(order_key, 0) + 1
        notification = str(order["notification_key"] or "").strip()
        if notification:
            notification_counts[notification] = notification_counts.get(notification, 0) + 1
    return {
        "total_rows": len(orders),
        "unique_orders": len({str(order["sap_order"]) for order in orders}),
        "with_downtime": sum(float(order["downtime"] or 0) > 0 for order in orders),
        "closed_with_downtime": len(closed_with_downtime),
        "by_source": source_counts,
        "duplicate_order_timestamps": sum(count > 1 for count in order_timestamp_counts.values()),
        "duplicate_notifications": sum(count > 1 for count in notification_counts.values()),
    }


def compare(database_path: Path, start: date, end: date) -> list[dict]:
    """Compara cada mes disponible; no modifica SQLite ni sistemas externos."""
    comparisons = []
    for month_start, month_end in _month_ranges(start, end):
        events = local_tbm_events(database_path, month_start, month_end)
        local = summarize(events)
        result = {"month": month_start.strftime("%Y-%m"), "local": local}
        try:
            external = fetch_breakdown_tbm(month_end)
        except RuntimeError as error:
            result["external_error"] = str(error)
        else:
            result["external"] = external
            result["mttr_delta_minutes"] = round(local["mttr_minutes"] - external["mttr_minutes"], 2)
            if abs(result["mttr_delta_minutes"]) >= MATERIAL_DELTA_MINUTES:
                result["local_diagnostics"] = local_diagnostics(events)
                result["local_coverage"] = local_month_coverage(
                    database_path, month_start.strftime("%Y-%m")
                )
        comparisons.append(result)
    return comparisons


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument("--to-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    arguments = parser.parse_args()
    for result in compare(arguments.database, arguments.from_date, arguments.to_date):
        local = result["local"]
        external = result.get("external")
        if external is None:
            print(f"{result['month']}: externo no disponible ({result['external_error']})")
            continue
        print(
            f"{result['month']}: local MTTR={local['mttr_minutes']:.2f} min "
            f"({local['events']} eventos, {local['downtime_minutes']:.0f} min); "
            f"externo TBM MTTR={external['mttr_minutes']:.2f} min "
            f"({external['events']:.0f} fallas, {external['downtime_minutes']:.0f} min); "
            f"delta={result['mttr_delta_minutes']:+.2f} min"
        )
        if "local_diagnostics" in result:
            print(f"  Cobertura local: {result['local_coverage']}")
            print(f"  Diagnóstico local: {result['local_diagnostics']}")


if __name__ == "__main__":
    main()