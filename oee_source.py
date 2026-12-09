"""Cliente y transformaciones para los reportes corporativos de OEE.

Consulta resumen y detalle de Breakdown Maintenance por turno y mes, y entrega
una estructura estable incluso cuando el servicio corporativo no responde.
"""

from __future__ import annotations

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from statistics import mean, median
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from network import fetch

BREAKDOWN_GROUP_UID = "E83EE9F00D3836DAE0436682660A89C3"
BREAKDOWN_GROUP_NAME = "Breakdown Maintenance"
SHIFT_WINDOWS = {
    "Noche": (time(23, 0), time(7, 0)),
    "Mañana": (time(7, 0), time(15, 0)),
    "Tarde": (time(15, 0), time(23, 0)),
}
APS_SHIFT_NUMBERS = {"1": "Mañana", "2": "Tarde", "3": "Noche"}
BUILD_TARGET_ROW = 10
DAYS_TARGET_ROW = 1
APS_DETAIL_TIMEOUT_SECONDS = 20
APS_MACHINE_DETAIL_TIMEOUT_SECONDS = 20
HIPERDRIVE_TIMEOUT_SECONDS = 20
SPEC_CYCLE_TIME_TIMEOUT_SECONDS = 90
SPEC_CYCLE_TIME_MAXIMUM_BYTES = 50 * 1024 * 1024
BREAKDOWN_REASON_DETAIL_URL = (
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
    "DowntimeSummaryByReportGroup/Downtime_Summary_By_Reason.EditGrid/EditGrid/DataSource/loadDataId"
)
SPEC_CYCLE_TIME_URL = (
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
    "MachinePartCycleTime/MachinePartCycleTime.EditGrid/EditGrid/DataSource/loadDataId"
)
EXCLUDED_HYPERDRIVE_MOTORS = frozenset({
    "03431 - SMS 2 HIPERDRIVE CAMERA 1 INSTALLED - CONSTANT",
    "03434 - SMS 5 HIPERDRIVE CAMERA 2 INSTALLED - CONSTANT",
    "03206 - UNLOADER 4 : HD UNLOADER INSTALLED",
    "03210 - UNLOADER 8 : HD 1 _2 UNLOADER INSTALLED",
    "03077 - BREAKERA 19 : SERVER HD MAGNETADJ. INSTALLED - CONSTANT",
    "03116 - BREAKERB 19 : SERVER HD MAGNETADJ. INSTALLED - CONSTANT",
})
HYPERDRIVE_CATALOG = {
    "03334": ("Lado carcasa", "8C", "SW Server Applying Height Adjustment"),
    "03236": ("Lado carcasa", "89", "IL Server Applying Device Hight Adjustment"),
    "03263": ("Lado carcasa", "8A", "Bp1 Server Applying Device Hight Adjustment"),
    "03313": ("Lado carcasa", "8B", "Bp2 Server Applying Device Hight Adjustment"),
    "03395": (
        "Lado carcasa",
        "AA / AB",
        "Bead Setter Gripper OUTBOARD / INBOARD Adjustment",
    ),
    "03344": ("Lado carcasa", "90", "Sidewall Server Active Guiding"),
    "03330": ("Lado carcasa", "83", "Sidewall Server Width Adjustment Material Intake"),
    "03152": ("Lado breaker", "85", "Reel Tread Applying Device High Adjust"),
    "03169": ("Lado breaker", "87", "Jlb/Sol Server Applying Device 1 Hight Adjustment"),
}
HYPERDRIVE_NOT_INSTALLED_MACHINES = {
    "03330": frozenset({"HF101", "HF103", "HF104", "HF105", "HF201", "HF202", "HF203", "HF204", "HF205", "HF305", "HF503"}),
    "03395": frozenset({"HF104", "HF205", "HF505"}),
}
def parse_hyperdrive_status(content: bytes) -> list[dict]:
    """Convierte el crosstab APS de Hiperdrive en filas de motor y máquina."""
    root = ElementTree.fromstring(content)
    rows = []
    for element in root.findall(".//Row"):
        values = {child.tag: (child.text or "").strip() for child in element}
        machine = values.get("MACH_NAME", "")
        motor = values.get("DESCRIPTION", "")
        value = values.get("PARM_VALUE", "")
        if not machine or not motor or motor.upper() in EXCLUDED_HYPERDRIVE_MOTORS:
            continue
        motor = re.sub(r"\s*-?\s*CONSTANT\b", "", motor, flags=re.IGNORECASE).strip()
        identifier = motor.split(" ", 1)[0] if motor[:5].isdigit() else ""
        is_not_installed = machine.upper() in HYPERDRIVE_NOT_INSTALLED_MACHINES.get(identifier, ())
        rows.append({
            "machine": machine,
            "motor": motor,
            "enabled": value == "1" and not is_not_installed,
            "value": "N/A" if is_not_installed else value or "N/A",
        })
    return sorted(rows, key=lambda row: (row["motor"], row["machine"]))


def load_hyperdrive_status(report_url: str) -> dict:
    """Consulta el estado activo de Hiperdrive para todas las máquinas HF."""
    if not report_url:
        return {"status": "unavailable", "detail": "Fuente APS Hiperdrive no configurada.", "rows": []}
    try:
        rows = parse_hyperdrive_status(_fetch(report_url, {}, timeout=HIPERDRIVE_TIMEOUT_SECONDS))
    except (HTTPError, URLError, TimeoutError, ElementTree.ParseError) as error:
        return {"status": "unavailable", "detail": f"APS Hiperdrive no disponible: {error}", "rows": []}
    return {"status": "ok", "detail": f"APS Hiperdrive · {len(rows)} lecturas.", "rows": rows}


def enrich_hyperdrive_status(rows: list[dict]) -> list[dict]:
    """Añade dirección, nombre operativo y lado a filas APS, incluso desde caché."""
    enriched_rows = []
    for row in rows:
        raw_motor = str(row.get("motor", "")).strip()
        if raw_motor.upper() in EXCLUDED_HYPERDRIVE_MOTORS:
            continue
        motor = re.sub(r"\s*-?\s*CONSTANT\b", "", raw_motor, flags=re.IGNORECASE).strip()
        identifier = motor.split(" ", 1)[0] if motor[:5].isdigit() else ""
        side, address, display_name = HYPERDRIVE_CATALOG.get(
            identifier, ("Sin lado asignado", "--", motor)
        )
        is_not_installed = str(row.get("machine", "")).upper() in HYPERDRIVE_NOT_INSTALLED_MACHINES.get(identifier, ())
        enriched_rows.append({
            **row,
            "motor": motor,
            "enabled": False if is_not_installed else row["enabled"],
            "value": "N/A" if is_not_installed else row["value"],
            "side": side,
            "address": address,
            "display_name": display_name,
        })
    return sorted(enriched_rows, key=lambda row: (row["side"], row["address"], row["motor"]))


def parse_breakdown_target(content: bytes, month: int) -> dict:
    """Convierte la meta mensual de Ingeniería al porcentaje de Área Build."""
    payload = json.loads(content.decode("utf-8"))
    month_index = month - 1
    if not isinstance(payload, list) or len(payload) <= BUILD_TARGET_ROW:
        raise ValueError("Respuesta de objetivos incompleta")
    days = float(payload[DAYS_TARGET_ROW][month_index])
    target_hours = float(payload[BUILD_TARGET_ROW][month_index])
    if days <= 0:
        raise ValueError("Divisor mensual de objetivos no válido")
    percent = target_hours * 100 / (days * 24 * 24)
    return {"percent": round(percent, 2), "status": "ok", "detail": "Ingeniería · AREA-BUILD"}


def parse_oee_breakdown(content: bytes, *, require_metrics: bool = False) -> dict | None:
    """Extrae porcentaje, minutos, frecuencia y producción del Breakdown APS."""
    root = ElementTree.fromstring(content)
    candidates = []
    total_product_count = 0
    for element in root.findall(".//Row"):
        values = {child.tag: (child.text or "").strip() for child in element}
        if values.get("GROUPING_ID") == "127":
            total_product_count = int(_to_float(values.get("PRODUCT_COUNT")))
        if not _is_breakdown_row(values):
            continue
        if require_metrics and (not values.get("DOWNTIME_PERCENT") or not (values.get("DOWN_TIME_MINUTES") or values.get("DOWNTIME_MINUTES"))):
            continue
        try:
            candidates.append({
                "percent": round(float(values.get("DOWNTIME_PERCENT", "0")), 2),
                "minutes": round(_to_float(values.get("DOWN_TIME_MINUTES") or values.get("DOWNTIME_MINUTES")), 2),
                "frequency": int(_to_float(values.get("FREQUENCY"))),
                "total_product_count": int(_to_float(
                    values.get("TOTAL_PRODUCT_COUNT") or values.get("PRODUCT_COUNT")
                )),
            })
        except ValueError:
            continue
    if not candidates:
        return None
    # APS puede devolver más de una fila Breakdown; se prioriza la de mayor downtime %.
    result = max(candidates, key=lambda row: row["percent"])
    if total_product_count:
        result["total_product_count"] = total_product_count
    return result


def parse_oee_breakdown_details(content: bytes) -> list[dict]:
    """Extrae motivos por máquina y los ordena de mayor a menor detención."""
    root = ElementTree.fromstring(content)
    rows = []
    for element in root.findall(".//Row"):
        values = {child.tag: (child.text or "").strip() for child in element}
        if values.get("OEE_GROUP") != BREAKDOWN_GROUP_NAME:
            continue
        try:
            rows.append({
                "machine": values.get("MACH_PART_NAME", "Sin máquina"),
                "reason": values.get("DOWNTIME_DESCRIPTION", "Sin descripción"),
                "minutes": round(float(values.get("DOWNTIME_MINUTES", "0")), 2),
                "frequency": int(_to_float(values.get("FREQUENCY"))),
                "crew": values.get("CREW", "").strip(),
                "shift_num": values.get("SHIFT_NUM", "").strip(),
            })
        except ValueError:
            continue
    return sorted(rows, key=lambda row: row["minutes"], reverse=True)


def parse_machine_breakdown_details(content: bytes) -> list[dict]:
    """Extrae métricas APS de Breakdown por subsistema para una única máquina."""
    root = ElementTree.fromstring(content)
    rows = []
    for element in root.findall(".//Row"):
        values = {child.tag: (child.text or "").strip() for child in element}
        reason = values.get("DOWNTIME_DESCRIPTION", "")
        machine = values.get("MACH_PART_NAME", "")
        if not machine or not reason:
            continue
        try:
            rows.append({
                "machine": machine,
                "reason": reason,
                "minutes": round(_to_float(values.get("DOWNTIME_MINUTES")), 2),
                "frequency": int(_to_float(values.get("FREQUENCY"))),
                "breakdown_percent": round(_to_float(values.get("DOWNTIME_PERCENT")), 2),
                "frequency_percent": round(_to_float(values.get("FREQ_CNT_PERCENT")), 2),
                "lost_production": round(_to_float(values.get("LOST_PRODUCTION")), 2),
                "average_spec_cycle_time": values.get("AVG_SPEC_CYCLE_TIME", ""),
            })
        except ValueError:
            continue
    return rows


def parse_breakdown_lost_production(content: bytes) -> float:
    """Suma las unidades perdidas que APS calcula por motivo de Breakdown."""
    total = 0.0
    for element in ElementTree.fromstring(content).findall(".//Row"):
        values = {child.tag: (child.text or "").strip() for child in element}
        total += _to_float(values.get("LOST_PRODUCTION"))
    return round(total, 2)


def load_breakdown_lost_production(start: datetime, end: datetime) -> dict:
    """Consulta unidades perdidas APS para una ventana exacta de turno."""
    parameters = {
        "ARG_MACH_PART_NAME": "", "ARG_MACH_GROUP_GUID": "", "ARG_MACH_TYPE": "HFPLT4",
        "ARG_OEE_GROUP_SET_ID": "1", "ARG_TRANS_START_DATE": start.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_TRANS_END_DATE": end.strftime("%Y/%m/%d %H:%M:%S"), "ARG_LANG": "ENG",
        "ARG_OEE_GROUP_UID": BREAKDOWN_GROUP_UID, "ARG_OEE_GROUP_DESC": BREAKDOWN_GROUP_NAME,
        "AUTOQUERY": "true",
    }
    try:
        units = parse_breakdown_lost_production(_fetch(
            BREAKDOWN_REASON_DETAIL_URL, parameters, timeout=APS_MACHINE_DETAIL_TIMEOUT_SECONDS
        ))
    except (HTTPError, URLError, TimeoutError, ElementTree.ParseError, ValueError) as error:
        return {"status": "unavailable", "detail": f"Lost Production APS no disponible: {error}"}
    return {"status": "ok", "detail": "Lost Production Units APS", "units": units}


def summarize_spec_cycle_times(content: bytes) -> dict:
    """Resume ciclos de spec APS en una tasa de producción ponderada por registros."""
    rows, records = _spec_cycle_time_records(content)
    return _summarize_spec_cycle_time_records(rows, records)


def _spec_cycle_time_records(content: bytes) -> tuple[int, list[tuple[str, str, float]]]:
    """Extrae registros válidos de ciclo sin perder el conteo de filas de APS."""
    rows = ElementTree.fromstring(content).findall(".//Row")
    records = []
    for element in rows:
        values = {child.tag: (child.text or "").strip() for child in element}
        spec_name = values.get("SPEC_NAME", "")
        cycle_seconds = _cycle_time_seconds(values.get("SPEC_CYCLE_TIME", ""))
        if spec_name and cycle_seconds is not None:
            records.append((spec_name, values.get("MACH_PART_NAME", "Sin máquina"), cycle_seconds))
    return len(rows), records


def _summarize_spec_cycle_time_records(rows: int, records: list[tuple[str, str, float]]) -> dict:
    """Calcula cobertura y tasa de producción para registros de ciclo validados."""
    cycles = []
    specs = set()
    machines = set()
    for spec_name, machine, cycle_seconds in records:
        cycles.append(cycle_seconds)
        specs.add(spec_name)
        machines.add(machine)
    tires_per_minute = sum(60 / cycle for cycle in cycles) / len(cycles) if cycles else 0.0
    return {
        "rows": rows,
        "valid_rows": len(cycles),
        "invalid_rows": rows - len(cycles),
        "unique_specs": len(specs),
        "unique_machines": len(machines),
        "tires_per_minute": round(tires_per_minute, 4),
        "effective_cycle_seconds": round(60 / tires_per_minute, 3) if tires_per_minute else None,
        "arithmetic_cycle_seconds": round(mean(cycles), 3) if cycles else None,
        "median_cycle_seconds": round(median(cycles), 3) if cycles else None,
    }


def load_spec_cycle_time_summary(start: datetime, end: datetime) -> dict:
    """Consulta un rango APS por ventanas de 8 horas y consolida su producción."""
    windows = _cycle_time_windows(start, end)
    try:
        with ThreadPoolExecutor(max_workers=min(3, len(windows))) as executor:
            futures = [executor.submit(_load_spec_cycle_time_window, window_start, window_end) for window_start, window_end in windows]
            responses = [future.result() for future in futures]
    except (HTTPError, URLError, TimeoutError, ElementTree.ParseError, ValueError) as error:
        return {"status": "unavailable", "detail": f"Spec Cycle Time APS no disponible: {error}"}
    row_count = 0
    records = []
    for content in responses:
        rows, window_records = _spec_cycle_time_records(content)
        row_count += rows
        records.extend(window_records)
    summary = _summarize_spec_cycle_time_records(row_count, records)
    return {"status": "ok", "detail": "Spec Cycle Time APS", "start": start.isoformat(), "end": end.isoformat(), **summary}


def _load_spec_cycle_time_window(start: datetime, end: datetime) -> bytes:
    """Obtiene una ventana corta, límite que el reporte APS procesa correctamente."""
    parameters = {
        "ARG_MACHINE_GROUP_GUID": "", "ARG_MACH_TYPE": "HFPLT4", "ARG_MACH_PART_NAME": "",
        "ARG_CYCLE_TIME_PERCENT": "50", "ARG_START_DATE": start.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_CYCLE_TIME_PERCENT_BOTTOM": "200000", "ARG_END_DATE": end.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_DATA": "CYCLE_TIME_COUNT", "ARG_ROW": "MACH_CODE_DESC", "ARG_COLUMN": "ROUNDED_CYCLE_TIME",
        "ARG_USER": "", "ARG_LANGUAGE_CD": "en", "ARG_LANG": "ENG",
    }
    return _fetch(
        SPEC_CYCLE_TIME_URL, parameters, timeout=SPEC_CYCLE_TIME_TIMEOUT_SECONDS,
        maximum_bytes=SPEC_CYCLE_TIME_MAXIMUM_BYTES,
    )


def _cycle_time_windows(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Parte un intervalo largo para evitar consultas APS sin resultados."""
    windows = []
    window_start = start
    while window_start < end:
        window_end = min(window_start + timedelta(hours=8), end)
        windows.append((window_start, window_end))
        window_start = window_end
    return windows


def load_oee_breakdowns(
    selected_date: str,
    summary_url: str,
    detail_url: str = "",
    user: str = "",
    target_url: str = "",
    selected_month: str | None = None,
    max_workers: int = 5,
) -> dict:
    """Consulta los tres turnos diarios y el acumulado mensual de APS."""
    if not summary_url:
        return _unavailable("Fuente OEE deshabilitada.")
    day = date.fromisoformat(selected_date)
    periods = {}
    # Noche pertenece al día operativo en que termina: 23:00 del día anterior a 07:00.
    for shift_name, (start_time, end_time) in SHIFT_WINDOWS.items():
        start_day = day - timedelta(days=1) if end_time <= start_time else day
        periods[shift_name] = (
            datetime.combine(start_day, start_time),
            datetime.combine(day, end_time),
            True,
        )
    month_start = date.fromisoformat(f"{selected_month}-01") if selected_month else day.replace(day=1)
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    month_end = next_month - timedelta(days=1)
    periods["monthly"] = (
        datetime.combine(month_start - timedelta(days=1), time(23)),
        datetime.combine(month_end, time(23)),
        False,
    )

    # Las ventanas y el objetivo son independientes; ejecutarlos juntos reduce espera.
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as executor:
        period_futures = {
            name: executor.submit(_load_period, summary_url, detail_url, user, *period)
            for name, period in periods.items()
        }
        target_future = executor.submit(_load_breakdown_target, target_url, day.month)
        results = {name: future.result() for name, future in period_futures.items()}
        target = target_future.result()
    daily_by_shift = _assign_aps_details_to_native_shift(
        {name: results[name] for name in SHIFT_WINDOWS}
    )
    # El detalle masivo no incluye LOST_PRODUCTION; APS lo expone por máquina.
    for shift_name, (start_time, end_time) in SHIFT_WINDOWS.items():
        start_day = day - timedelta(days=1) if end_time <= start_time else day
        daily_by_shift[shift_name] = _enrich_period_machine_details(
            daily_by_shift[shift_name],
            datetime.combine(start_day, start_time),
            datetime.combine(day, end_time),
        )
    daily_by_shift["all"] = _combine_periods(daily_by_shift.values())
    errors = [f"{name}: {result['error']}" for name, result in results.items() if result["error"]]
    return {
        "status": "ok" if not errors else "partial",
        "detail": "Breakdown Maintenance · HFPLT4" if not errors else "; ".join(errors),
        "daily_by_shift": daily_by_shift,
        "monthly": results["monthly"],
        "month": month_start.strftime("%Y-%m"),
        "target": target,
    }


def load_oee_breakdowns_for_configured_shifts(
    selected_date: str, summary_url: str, detail_url: str, user: str, shifts: list[dict]
) -> dict[str, dict]:
    """Consulta APS con las ventanas horarias configuradas para los turnos A–D."""
    if not summary_url:
        return {}
    day = date.fromisoformat(selected_date)
    windows = {}
    for shift in shifts:
        if not shift["enabled"]:
            continue
        start_time = time.fromisoformat(shift["start_time"])
        end_time = time.fromisoformat(shift["end_time"])
        end_day = day + timedelta(days=1) if end_time <= start_time else day
        windows[shift["name"]] = (datetime.combine(day, start_time), datetime.combine(end_day, end_time), True)
    with ThreadPoolExecutor(max_workers=len(windows) or 1) as executor:
        futures = {
            name: executor.submit(_load_period, summary_url, detail_url, user, *window)
            for name, window in windows.items()
        }
        return {name: future.result() for name, future in futures.items()}


def _load_breakdown_target(target_url: str, month: int) -> dict:
    """Consulta la meta corporativa y conserva un estado estable si falla."""
    if not target_url:
        return {"percent": None, "status": "unavailable", "detail": "Objetivo no configurado."}
    try:
        return parse_breakdown_target(_fetch(target_url, {}, timeout=5), month)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, ValueError, IndexError, TypeError) as error:
        return {"percent": None, "status": "unavailable", "detail": f"Objetivo no disponible: {error}"}


def _summary_parameters(start: datetime, end: datetime) -> dict:
    return {
        "ARG_MACH_GROUP_GUID": "", "ARG_MACH_TYPE": "HFPLT4", "ARG_MACH_PART_NAME": "",
        "ARG_TRANS_START_DATE": start.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_TRANS_END_DATE": end.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_OEE_GROUP_SET_ID": "1", "ARG_LANG": "ENG",
    }


def load_oee_breakdown_range(summary_url: str, start_date: date, end_date: date) -> dict | None:
    """Consulta APS por días operativos inclusivos y propaga errores de red o datos inválidos."""
    if start_date > end_date or start_date == date.min:
        raise ValueError("El rango APS no es válido.")
    start = datetime.combine(start_date - timedelta(days=1), time(23))
    end = datetime.combine(end_date, time(23))
    result = parse_oee_breakdown(_fetch(summary_url, _summary_parameters(start, end), timeout=5), require_metrics=True)
    if result is not None and any(not math.isfinite(result[key]) or result[key] < 0 for key in ("percent", "minutes")):
        raise ValueError("APS entregó valores de Breakdown inválidos.")
    return result


def _load_period(
    summary_url: str, detail_url: str, user: str, start: datetime, end: datetime, include_details: bool
) -> dict:
    """Consulta y combina el resumen y detalle OEE de una ventana temporal."""
    try:
        summary = parse_oee_breakdown(_fetch(summary_url, _summary_parameters(start, end), timeout=5))
    except (HTTPError, URLError, TimeoutError, ElementTree.ParseError) as error:
        return {
            "percent": 0.0,
            "minutes": 0.0,
            "frequency": 0,
            "total_product_count": 0,
            "top_reasons": [],
            "error": str(error),
        }
    result = summary or {"percent": 0.0, "minutes": 0.0, "frequency": 0, "total_product_count": 0}
    if not detail_url or not include_details:
        return {**result, "top_reasons": [], "error": None}
    try:
        details = parse_oee_breakdown_details(
            _fetch(detail_url, _detail_parameters(start, end, user), timeout=APS_DETAIL_TIMEOUT_SECONDS)
        )
        return {**result, "top_reasons": details, "error": None}
    except (HTTPError, URLError, TimeoutError, ElementTree.ParseError) as error:
        return {**result, "top_reasons": [], "error": f"Detalle APS no disponible: {error}"}


def _detail_parameters(start: datetime, end: datetime, user: str) -> dict:
    """Construye los parámetros esperados por el crosstab de detalle OEE."""
    return {
        "ARG_ROW": "DOWNTIME_DESCRIPTION;", "ARG_LANGUAGE_CD": "en", "ARG_DATA": "DOWNTIME_MINUTES;",
        "ARG_END_DATE": end.strftime("%Y/%m/%d %H:%M:%S"), "ARG_MACH_TYPE": "",
        "ARG_LANG": "ENG", "ARG_USER": user.lower(),
        "ARG_START_DATE": start.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_OEE_GROUP_UID": BREAKDOWN_GROUP_UID, "ARG_MACHINE_GROUP_GUID": "",
        "ARG_OEE_GROUP_SET_ID": "1", "ARG_COLUMN": "MACH_PART_NAME;",
    }


def _enrich_period_machine_details(period: dict, start: datetime, end: datetime) -> dict:
    """Añade porcentajes APS por máquina y subsistema a una ventana corta."""
    details = period.get("top_reasons", [])
    machines = sorted({str(detail.get("machine", "")).strip() for detail in details if detail.get("machine")})
    if not machines:
        return period
    with ThreadPoolExecutor(max_workers=min(6, len(machines))) as executor:
        futures = {
            machine: executor.submit(_load_machine_breakdown_details, machine, start, end)
            for machine in machines
        }
        metrics = [metric for future in futures.values() for metric in future.result()]
    enriched_by_key = {(detail.get("machine"), detail.get("reason")): detail for detail in details}
    for metric in metrics:
        key = (metric["machine"], metric["reason"])
        enriched_by_key[key] = {**enriched_by_key.get(key, {}), **metric}
    enriched = sorted(enriched_by_key.values(), key=lambda detail: detail["minutes"], reverse=True)
    return {**period, "top_reasons": enriched}


def _load_machine_breakdown_details(machine: str, start: datetime, end: datetime) -> list[dict]:
    """Carga porcentajes por motivo para una máquina sin propagar fallas de APS."""
    parameters = {
        "ARG_MACH_PART_NAME": machine,
        "ARG_MACH_GROUP_GUID": "",
        "ARG_MACH_TYPE": "HFPLT4",
        "ARG_OEE_GROUP_SET_ID": "1",
        "ARG_TRANS_START_DATE": start.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_TRANS_END_DATE": end.strftime("%Y/%m/%d %H:%M:%S"),
        "ARG_LANG": "ENG",
        "ARG_OEE_GROUP_UID": BREAKDOWN_GROUP_UID,
        "ARG_OEE_GROUP_DESC": BREAKDOWN_GROUP_NAME,
        "AUTOQUERY": "true",
    }
    try:
        return parse_machine_breakdown_details(
            _fetch(BREAKDOWN_REASON_DETAIL_URL, parameters, timeout=APS_MACHINE_DETAIL_TIMEOUT_SECONDS)
        )
    except (HTTPError, URLError, TimeoutError, ElementTree.ParseError, ValueError):
        return []


def _fetch(url: str, parameters: dict, timeout: int = 15, maximum_bytes: int | None = None) -> bytes:
    """Ejecuta una solicitud GET al servicio OEE con tiempo máximo definido."""
    request = Request(f"{url}?{urlencode(parameters)}", headers={"User-Agent": "Correctivo-HF/1.0"})
    return fetch(request, timeout=timeout, maximum_bytes=maximum_bytes)


def _cycle_time_seconds(value: str) -> float | None:
    """Convierte segundos numéricos u horas APS HH:MM:SS a segundos positivos."""
    value = value.strip().replace(",", ".")
    try:
        seconds = float(value)
    except ValueError:
        parts = value.split(":")
        if len(parts) != 3:
            return None
        try:
            hours, minutes, seconds = (float(part) for part in parts)
        except ValueError:
            return None
        seconds += hours * 3600 + minutes * 60
    return seconds if seconds > 0 else None


def _combine_periods(periods) -> dict:
    """Combina turnos y recalcula el porcentaje con su base temporal implícita."""
    periods = list(periods)
    minutes = sum(period["minutes"] for period in periods)
    frequency = sum(period["frequency"] for period in periods)
    total_product_count = sum(period.get("total_product_count", 0) for period in periods)
    denominators = [period["minutes"] * 100 / period["percent"] for period in periods if period["percent"] > 0]
    percent = round(minutes * 100 / sum(denominators), 2) if denominators else 0.0
    reasons = sorted(
        (reason for period in periods for reason in period["top_reasons"]),
        key=lambda row: row["minutes"],
        reverse=True,
    )
    return {
        "percent": percent,
        "minutes": round(minutes, 2),
        "frequency": frequency,
        "total_product_count": total_product_count,
        "top_reasons": reasons,
        "error": None,
    }


def _assign_aps_details_to_native_shift(periods: dict[str, dict]) -> dict[str, dict]:
    """Ubica cada detalle APS según su SHIFT_NUM, no solo por la ventana consultada."""
    details_by_shift = {shift_name: [] for shift_name in SHIFT_WINDOWS}
    for source_shift, period in periods.items():
        for detail in period.get("top_reasons", []):
            target_shift = APS_SHIFT_NUMBERS.get(str(detail.get("shift_num", "")), source_shift)
            details_by_shift[target_shift].append(detail)
    return {
        shift_name: {
            **period,
            "top_reasons": sorted(
                details_by_shift[shift_name], key=lambda detail: detail["minutes"], reverse=True
            ),
        }
        for shift_name, period in periods.items()
    }


def _unavailable(detail: str) -> dict:
    """Devuelve la estructura OEE vacía que el frontend siempre puede renderizar."""
    def empty():
        """Crea un período vacío independiente con el motivo de indisponibilidad."""
        return {
            "percent": 0.0,
            "minutes": 0.0,
            "frequency": 0,
            "total_product_count": 0,
            "top_reasons": [],
            "error": detail,
        }
    return {
        "status": "unavailable", "detail": detail,
        "daily_by_shift": {"all": empty(), **{name: empty() for name in SHIFT_WINDOWS}},
        "monthly": empty(), "month": "",
        "target": {"percent": None, "status": "unavailable", "detail": "Objetivo no disponible."},
    }


def _is_breakdown_row(values: dict[str, str]) -> bool:
    """Acepta la fila Breakdown por UID o por nombre de grupo en APS."""
    if values.get("OEE_GROUP_UID") == BREAKDOWN_GROUP_UID:
        return True
    return (values.get("OEE_GROUP") or "").strip().lower() == BREAKDOWN_GROUP_NAME.lower()


def _to_float(raw: str | None) -> float:
    """Convierte campos numéricos de APS con tolerancia a vacíos."""
    if not raw:
        return 0.0
    return float(raw)
