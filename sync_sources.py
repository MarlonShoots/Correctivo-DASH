"""Sincroniza SAP y REDTAG corporativos hacia la caché SQLite local."""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import database
from oee_source import load_oee_breakdowns
from phone_directory import load_directory_user
from redtag_source import (
    DEFAULT_REDTAG_ASSIGNMENT_URL,
    DEFAULT_REDTAG_DETAIL_URL,
    load_closed_redtags,
    load_redtag_assignment_cards,
)
from rfc_snapshot_compare import load_rfc_orders, load_unmatched_sap_data
from sap_rfc import load_rfc_environment
from sources import load_sap_operational_day, operational_day_orders


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
SAP_REPORT_URL = "http://cl01sv34a:8050/reporte/{date}"
REDTAG_DETAIL_URL = os.getenv("REDTAG_DETAIL_URL", DEFAULT_REDTAG_DETAIL_URL)
REDTAG_ASSIGNMENT_URL = os.getenv("REDTAG_ASSIGNMENT_URL", DEFAULT_REDTAG_ASSIGNMENT_URL)
DIRECTORY_LOOKUP_LIMIT = max(1, int(os.getenv("REDTAG_DIRECTORY_LOOKUP_LIMIT", "25")))
OEE_BREAKDOWN_URL = (
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
    "DowntimeSummaryByReportGroup/DowntimeSummaryByReportGroup.EditGrid/EditGrid/DataSource/loadDataId"
)
OEE_BREAKDOWN_DETAIL_URL = (
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
    "DowntimeReasonAndMachineCrosstab/Downtime_Reason_and_Machine_Crosstab.Crosstab/CrossTab/DataSource/DS1"
)
BREAKDOWN_TARGET_URL = "http://10.107.194.72/ingenieria/static/phpscripts/mysql/Eng_Dashboard/zfdata_targets.php"
DEFAULT_OEE_USER = "ac14790"
DEFAULT_SAP_BACKUP_LOOKBACK_DAYS = 7
REQUIRED_OEE_PERIODS = frozenset({"Noche", "Mañana", "Tarde", "all", "monthly"})


def oee_pending_dates(start_date: date, end_date: date) -> set[date]:
    """Devuelve días sin snapshot APS completo y libre de errores."""
    with database.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            """
            SELECT selected_date, period_key, period_error
            FROM oee_breakdown_cache
            WHERE selected_date BETWEEN ? AND ?
            """,
            (start_date.isoformat(), end_date.isoformat()),
        ).fetchall()
    periods_by_date: dict[str, set[str]] = {}
    dates_with_errors: set[str] = set()
    for row in rows:
        periods_by_date.setdefault(row["selected_date"], set()).add(row["period_key"])
        if row["period_error"] is not None:
            dates_with_errors.add(row["selected_date"])
    return {
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
        if periods_by_date.get((selected_date := start_date + timedelta(days=offset)).isoformat(), set())
        != REQUIRED_OEE_PERIODS
        or selected_date.isoformat() in dates_with_errors
    }


def needs_post_close_sync(selected_date: date) -> bool:
    """Indica si SAP o APS carecen de una captura posterior al cierre del día."""
    day = selected_date.isoformat()
    with database.connect(DATABASE_PATH) as connection:
        sap = connection.execute(
            """SELECT status = 'ok' AND datetime(synced_at, 'localtime') >= datetime(?, '+1 day')
               FROM sap_backup_runs WHERE selected_date = ?""",
            (day, day),
        ).fetchone()
        aps = connection.execute(
            """SELECT count(DISTINCT period_key) FROM oee_breakdown_cache
               WHERE selected_date = ? AND selected_month = ?
                 AND period_key IN ('Noche', 'Mañana', 'Tarde', 'all')
                 AND period_error IS NULL
                 AND datetime(updated_at, 'localtime') >= datetime(?, '+1 day')""",
            (day, day[:7], day),
        ).fetchone()
    return not sap or not sap[0] or aps[0] != 4


def sync_day(sync_date: date, current_shift_only: bool = False) -> tuple[int, int, str]:
    """Obtiene y conserva SAP, REDTAG y OEE/APS para un día operativo."""
    database.initialize(DATABASE_PATH)
    date_text = sync_date.isoformat()
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    sap_orders, sap_source = load_rfc_operational_day(sync_date, current_shift_only)
    # Semáforo respalda los tres turnos aun cuando RFC no responde.
    live_orders, live_source = load_sap_operational_day(
        date_text, ROOT, SAP_REPORT_URL, force_live=True
    )
    order_id = lambda order: str(order.get("sap_order") or "").strip().lstrip("0")
    rfc_ids = {order_id(order) for order in sap_orders}
    live_ids = {order_id(order) for order in live_orders}
    web_only = [order for order in live_orders if order_id(order) not in rfc_ids]
    rfc_only = [order for order in sap_orders if order_id(order) not in live_ids]
    work, details, missing = load_unmatched_sap_data(web_only, rfc_only)
    for order in web_only:
        number = str(order.get("sap_order") or "").strip().zfill(12)
        if number in work:
            order["work"], order["work_reported"] = work[number], True
    details_by_notice = {detail["notification_key"]: detail for detail in details}
    for order in rfc_only:
        detail = details_by_notice.get(str(order.get("notification") or "").strip().lstrip("0"))
        if detail and detail["stop_confirmed"]:
            order["downtime"] = detail["minutes"]
    if details:
        database.save_sap_damage_details(DATABASE_PATH, details)
    if sap_source["status"] in {"ok", "partial"}:
        database.save_sap_orders(DATABASE_PATH, sap_orders, source_kind=sap_source["kind"])
    if live_source["status"] == "ok":
        database.save_sap_orders(DATABASE_PATH, live_orders, source_kind="web")
        database.enrich_sap_downtime(DATABASE_PATH, live_orders)
        database.enrich_sap_work(DATABASE_PATH, live_orders)
    elif sap_source["status"] == "ok":
        sap_source = {
            **sap_source,
            "status": "partial",
            "detail": f"{sap_source['detail']} Semáforo no disponible; paradas pendientes.",
        }
    if missing and sap_source["status"] == "ok":
        sap_source = {
            **sap_source,
            "status": "partial",
            "detail": f"{sap_source['detail']} {missing} órdenes o avisos sin completar.",
        }
    if sap_source["status"] != "ok":
        print(f"{date_text}: respaldo SAP incompleto ({sap_source['detail']})", flush=True)
    database.record_sap_backup_run(DATABASE_PATH, date_text, {**sap_source, "started_at": started_at}, len(sap_orders))
    if current_shift_only:
        # El reporte vigente requiere SAP inmediato; REDTAG y APS permanecen en caché.
        return len(sap_orders), 0, "cached"

    redtags, redtag_source = load_closed_redtags(date_text[:7], REDTAG_DETAIL_URL)
    if redtag_source["status"] == "ok":
        database.save_closed_redtags(DATABASE_PATH, redtags)
    else:
        print(f"{date_text}: cierres REDTAG no actualizados ({redtag_source.get('detail', 'fuente no disponible')})", flush=True)
    assignment_cards, assignment_source = load_redtag_assignment_cards(date_text[:7], REDTAG_ASSIGNMENT_URL)
    if assignment_source["status"] == "ok":
        database.save_redtag_assignment_cards(DATABASE_PATH, assignment_cards, replace_snapshot=True)
        directory_users = [
            user for user_id in database.list_unresolved_redtag_assignees(DATABASE_PATH, DIRECTORY_LOOKUP_LIMIT)
            if (user := load_directory_user(user_id))
        ]
        database.save_redtag_directory_users(DATABASE_PATH, directory_users)
    else:
        print(f"{date_text}: asignaciones REDTAG no actualizadas ({assignment_source.get('detail', 'fuente no disponible')})", flush=True)

    oee_breakdown = load_oee_breakdowns(
        date_text,
        OEE_BREAKDOWN_URL,
        OEE_BREAKDOWN_DETAIL_URL,
        DEFAULT_OEE_USER,
        BREAKDOWN_TARGET_URL,
        date_text[:7],
    )
    if oee_breakdown["status"] in {"ok", "partial"}:
        database.save_oee_breakdown(DATABASE_PATH, date_text, date_text[:7], oee_breakdown)

    return (
        len(sap_orders),
        len(redtags) if redtag_source["status"] == "ok" else 0,
        oee_breakdown["status"],
    )


def load_rfc_operational_day(
    sync_date: date,
    current_shift_only: bool = False,
    lookback_days: int = 1,
) -> tuple[list[dict], dict]:
    """Carga RFC en la ventana operativa: 23:00 previo hasta 23:00 del día."""
    report_dates = tuple(sync_date - timedelta(days=offset) for offset in range(lookback_days, -1, -1))
    results = [
        load_rfc_orders(
            report_date,
            include_work=True,
            include_related_details=True,
            include_confirmations=True,
        )
        for report_date in report_dates
    ]
    orders = operational_day_orders(
        [order for report_orders, _ in results for order in report_orders],
        sync_date.isoformat(),
        lookback_days=lookback_days,
    )
    available_sources = [source for _, source in results if source["status"] in {"ok", "partial"}]
    if available_sources:
        source = available_sources[-1].copy()
        complete = all(source["status"] == "ok" for _, source in results)
        source["status"] = "ok" if complete else "partial"
        source["detail"] = (
            f"RFC_READ_TABLE SAP. Día operativo {report_dates[0].isoformat()} 23:00 a "
            f"{sync_date.isoformat()} 23:00."
            + ("" if complete else " Lectura RFC o Work incompletos; se reintentará.")
        )
        return orders, source
    return [], results[-1][1]


def main() -> None:
    """Sincroniza fechas indicadas o recupera respaldos SAP pendientes recientes."""
    parser = argparse.ArgumentParser(description="Sincroniza fuentes SAP, REDTAG y OEE/APS a SQLite.")
    parser.add_argument("--date", type=date.fromisoformat, help="Fecha YYYY-MM-DD para sincronizar.")
    parser.add_argument("--from-date", type=date.fromisoformat, help="Inicio de rango histórico YYYY-MM-DD.")
    parser.add_argument("--to-date", type=date.fromisoformat, help="Fin de rango histórico YYYY-MM-DD.")
    parser.add_argument("--current-shift-only", action="store_true", help="Actualiza sólo el turno SAP vigente con llamadas RFC reducidas.")
    arguments = parser.parse_args()
    if arguments.date and (arguments.from_date or arguments.to_date):
        raise SystemExit("Use --date o el par --from-date/--to-date, no ambos a la vez.")
    if bool(arguments.from_date) != bool(arguments.to_date):
        raise SystemExit("Debe indicar ambos: --from-date y --to-date.")
    if arguments.from_date and arguments.from_date > arguments.to_date:
        raise SystemExit("--from-date no puede ser mayor que --to-date.")
    load_rfc_environment()
    if arguments.date:
        days = (arguments.date,)
    elif arguments.from_date and arguments.to_date:
        span = (arguments.to_date - arguments.from_date).days
        days = tuple(arguments.from_date + timedelta(days=offset) for offset in range(span + 1))
    else:
        lookback_days = max(1, int(os.getenv("SAP_BACKUP_LOOKBACK_DAYS", DEFAULT_SAP_BACKUP_LOOKBACK_DAYS)))
        end_date = date.today()
        start_date = end_date - timedelta(days=lookback_days - 1)
        backup_status = database.sap_backup_status(DATABASE_PATH, start_date, end_date)
        pending_days = {date.fromisoformat(day) for day in backup_status["pending_dates"]}
        # Reintenta APS incompleto aunque el respaldo SAP del día haya sido exitoso.
        previous_day = end_date - timedelta(days=1)
        closed_days = {previous_day} if needs_post_close_sync(previous_day) else set()
        days = tuple(sorted({*pending_days, *oee_pending_dates(start_date, end_date), *closed_days, end_date}))
    for sync_date in days:
        sap_count, redtag_count, oee_status = sync_day(sync_date, arguments.current_shift_only)
        print(f"{sync_date}: SAP={sap_count}, REDTAG mes={redtag_count}, OEE={oee_status}")
    if not arguments.date and not arguments.from_date:
        _refresh_previous_month_oee(end_date)
    if days:
        status = database.sap_backup_status(DATABASE_PATH, min(days), max(days))
        pending = set(status["pending_dates"])
        failed_days = [day.isoformat() for day in days if day.isoformat() in pending]
        if failed_days:
            raise SystemExit(f"Respaldo SAP incompleto: {', '.join(failed_days)}")


def _refresh_previous_month_oee(current_date: date) -> None:
    """Consolida el último acumulado APS del mes previo sin reexportar SAP."""
    previous_month_end = current_date.replace(day=1) - timedelta(days=1)
    previous_month = previous_month_end.strftime("%Y-%m")
    if database.has_oee_month_closure(DATABASE_PATH, previous_month):
        return
    oee_breakdown = load_oee_breakdowns(
        previous_month_end.isoformat(),
        OEE_BREAKDOWN_URL,
        OEE_BREAKDOWN_DETAIL_URL,
        DEFAULT_OEE_USER,
        BREAKDOWN_TARGET_URL,
        previous_month,
    )
    if oee_breakdown["status"] != "ok":
        print(f"{previous_month}: cierre OEE pendiente ({oee_breakdown['detail']})")
        return
    database.save_oee_breakdown(
        DATABASE_PATH,
        previous_month_end.isoformat(),
        previous_month,
        oee_breakdown,
    )
    database.mark_oee_month_closure(DATABASE_PATH, previous_month)
    print(f"{previous_month}: acumulado OEE consolidado.")


if __name__ == "__main__":
    main()