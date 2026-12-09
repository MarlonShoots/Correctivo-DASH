"""Exporta una comparación aislada entre APS en vivo y la caché local."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

from oee_source import _load_period


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
DEFAULT_OUTPUT_DIRECTORY = ROOT / "aps_exports"
OEE_BREAKDOWN_URL = os.getenv(
    "OEE_BREAKDOWN_URL",
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
    "DowntimeSummaryByReportGroup/DowntimeSummaryByReportGroup.EditGrid/EditGrid/DataSource/loadDataId",
)
OEE_BREAKDOWN_DETAIL_URL = os.getenv(
    "OEE_BREAKDOWN_DETAIL_URL",
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
    "DowntimeReasonAndMachineCrosstab/Downtime_Reason_and_Machine_Crosstab.Crosstab/CrossTab/DataSource/DS1",
)
OEE_USER = os.getenv("OEE_USER", "ac14790")
REASONS = {
    "breaker 1 knife failure": "Breaker A",
    "breaker 2 knife failure": "Breaker B",
}


def classify_reason(reason: object) -> str | None:
    """Clasifica exclusivamente las razones APS acordadas para Breaker A/B."""
    normalized = " ".join(str(reason or "").casefold().split())
    return REASONS.get(normalized)


def summarize_reasons(reasons: list[dict]) -> dict[str, dict[str, float | int]]:
    """Suma minutos y eventos por las dos razones APS de cuchillo."""
    summary = {
        breaker: {"minutes": 0.0, "frequency": 0}
        for breaker in sorted(set(REASONS.values()))
    }
    for reason in reasons:
        breaker = classify_reason(reason.get("reason"))
        if breaker is None:
            continue
        summary[breaker]["minutes"] += float(reason.get("minutes") or 0)
        summary[breaker]["frequency"] += int(reason.get("frequency") or 0)
    for values in summary.values():
        values["minutes"] = round(float(values["minutes"]), 2)
    return summary


def day_windows(start_date: date, end_date: date) -> list[tuple[str, date, datetime, datetime]]:
    """Construye ventanas operativas diarias que APS procesa de forma confiable."""
    windows = []
    current_date = start_date
    while current_date <= end_date:
        windows.append((
            current_date.strftime("%Y-%m"),
            current_date,
            datetime.combine(current_date - timedelta(days=1), time(23)),
            datetime.combine(current_date, time(23)),
        ))
        current_date += timedelta(days=1)
    return windows


def load_live_month(start: datetime, end: datetime) -> dict:
    """Consulta APS en vivo sin guardar snapshots en SQLite."""
    return _load_period(
        OEE_BREAKDOWN_URL, OEE_BREAKDOWN_DETAIL_URL, OEE_USER, start, end, True
    )


def load_cached_month(database_path: Path, month: str, start: date, end: date) -> dict[str, dict[str, float | int]]:
    """Lee la caché equivalente en modo solo lectura, sin alterarla."""
    query = """
        SELECT top_reasons_json
        FROM oee_breakdown_cache
        WHERE selected_month = ?
          AND selected_date BETWEEN ? AND ?
          AND period_key IN ('Noche', 'Mañana', 'Tarde')
    """
    reasons = []
    uri = f"file:{database_path.resolve().as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        for (payload,) in connection.execute(query, (month, start.isoformat(), end.isoformat())):
            try:
                values = json.loads(payload or "[]")
            except json.JSONDecodeError:
                continue
            if isinstance(values, list):
                reasons.extend(value for value in values if isinstance(value, dict))
    return summarize_reasons(reasons)


def comparison_rows(start_date: date, end_date: date, database_path: Path) -> list[dict]:
    """Consolida APS vivo diario por mes y lo contrasta sin escribir datos."""
    live_by_month: dict[str, list[dict]] = {}
    errors_by_month: dict[str, list[str]] = {}
    bounds_by_month: dict[str, tuple[date, date]] = {}
    for month, selected_date, window_start, window_end in day_windows(start_date, end_date):
        live = load_live_month(window_start, window_end)
        bounds = bounds_by_month.get(month)
        bounds_by_month[month] = (
            min(bounds[0], selected_date) if bounds else selected_date,
            max(bounds[1], selected_date) if bounds else selected_date,
        )
        if live.get("error"):
            errors_by_month.setdefault(month, []).append(str(live["error"]))
            continue
        live_by_month.setdefault(month, []).extend(live["top_reasons"])

    rows = []
    for month, (month_start, month_end) in sorted(bounds_by_month.items()):
        cache = load_cached_month(database_path, month, month_start, month_end)
        live_summary = summarize_reasons(live_by_month.get(month, []))
        errors = sorted(set(errors_by_month.get(month, [])))
        for breaker in ("Breaker A", "Breaker B"):
            rows.append({
                "month": month,
                "breaker": breaker,
                "live_minutes": live_summary[breaker]["minutes"],
                "live_frequency": live_summary[breaker]["frequency"],
                "cache_minutes": cache[breaker]["minutes"],
                "cache_frequency": cache[breaker]["frequency"],
                "difference_minutes": round(live_summary[breaker]["minutes"] - cache[breaker]["minutes"], 2),
                "difference_frequency": live_summary[breaker]["frequency"] - cache[breaker]["frequency"],
                "aps_error": "; ".join(errors) or None,
                "window_start": datetime.combine(month_start - timedelta(days=1), time(23)).isoformat(),
                "window_end": datetime.combine(month_end, time(23)).isoformat(),
            })
    return rows


def write_exports(rows: list[dict], output_directory: Path, start_date: date, end_date: date) -> tuple[Path, Path]:
    """Guarda JSON y CSV aislados, sin registrar nada en el dashboard."""
    output_directory.mkdir(parents=True, exist_ok=True)
    prefix = f"aps_breaker_live_{start_date:%Y%m%d}_{end_date:%Y%m%d}"
    json_path = output_directory / f"{prefix}.json"
    csv_path = output_directory / f"{prefix}.csv"
    payload = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "APS en vivo; no se escribio en SQLite ni se uso por el dashboard.",
        "range": {"start": start_date.isoformat(), "end": end_date.isoformat()},
        "reason_mapping": REASONS,
        "rows": rows,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]) if rows else ["month", "breaker"])
        writer.writeheader()
        writer.writerows(rows)
    return json_path, csv_path


def main() -> None:
    """Ejecuta la comparación APS en vivo y genera archivos independientes."""
    parser = argparse.ArgumentParser(description="Exporta APS vivo versus caché sin tocar el dashboard.")
    parser.add_argument("--from-date", required=True, type=date.fromisoformat, help="Inicio YYYY-MM-DD.")
    parser.add_argument("--to-date", required=True, type=date.fromisoformat, help="Fin YYYY-MM-DD.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIRECTORY)
    arguments = parser.parse_args()
    if arguments.from_date > arguments.to_date:
        raise SystemExit("--from-date no puede ser posterior a --to-date.")
    rows = comparison_rows(arguments.from_date, arguments.to_date, DATABASE_PATH)
    json_path, csv_path = write_exports(rows, arguments.output_dir, arguments.from_date, arguments.to_date)
    print(f"Exportación APS aislada: {json_path}")
    print(f"CSV APS aislado: {csv_path}")
    for row in rows:
        print(
            f"{row['month']} {row['breaker']}: APS vivo={row['live_minutes']} min / "
            f"{row['live_frequency']} eventos; cache={row['cache_minutes']} min / "
            f"{row['cache_frequency']} eventos; diferencia={row['difference_minutes']} min"
        )


if __name__ == "__main__":
    main()