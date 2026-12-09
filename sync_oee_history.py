"""Extrae Breakdown APS por día para poblar la caché local de ofensores."""

from __future__ import annotations

import argparse
import os
from datetime import date, timedelta
from pathlib import Path

import database
from oee_source import load_oee_breakdowns


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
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
BREAKDOWN_TARGET_URL = os.getenv(
    "BREAKDOWN_TARGET_URL",
    "http://10.107.194.72/ingenieria/static/phpscripts/mysql/Eng_Dashboard/zfdata_targets.php",
)
DEFAULT_OEE_USER = os.getenv("OEE_USER", "ac14790")


def main() -> None:
    """Consulta APS para el rango solicitado y persiste sus ofensores en SQLite."""
    parser = argparse.ArgumentParser(description="Extrae Breakdown APS diario hacia SQLite.")
    parser.add_argument("--from-date", type=date.fromisoformat, help="Inicio YYYY-MM-DD.")
    parser.add_argument("--to-date", type=date.fromisoformat, help="Fin YYYY-MM-DD.")
    parser.add_argument("--days", type=int, default=7, help="Días recientes si no se indica rango.")
    arguments = parser.parse_args()
    if bool(arguments.from_date) != bool(arguments.to_date):
        raise SystemExit("Debe indicar ambos: --from-date y --to-date.")
    if arguments.days < 1:
        raise SystemExit("--days debe ser mayor que cero.")
    if arguments.from_date and arguments.from_date > arguments.to_date:
        raise SystemExit("--from-date no puede ser mayor que --to-date.")

    end_date = arguments.to_date or date.today()
    start_date = arguments.from_date or end_date - timedelta(days=arguments.days - 1)
    database.initialize(DATABASE_PATH)

    for offset in range((end_date - start_date).days + 1):
        selected_date = start_date + timedelta(days=offset)
        selected_month = selected_date.strftime("%Y-%m")
        breakdown = load_oee_breakdowns(
            selected_date.isoformat(),
            OEE_BREAKDOWN_URL,
            OEE_BREAKDOWN_DETAIL_URL,
            DEFAULT_OEE_USER,
            BREAKDOWN_TARGET_URL,
            selected_month,
            max_workers=1,
        )
        if breakdown["status"] in {"ok", "partial"}:
            database.save_oee_breakdown(
                DATABASE_PATH, selected_date.isoformat(), selected_month, breakdown
            )
        rows = sum(
            len(period["top_reasons"])
            for period in breakdown["daily_by_shift"].values()
        )
        print(f"{selected_date}: APS={breakdown['status']}, ofensores={rows}")


if __name__ == "__main__":
    main()