"""Indicadores de confiabilidad (MTTR y Hora Hombre) calculados desde SQLite.

Este módulo es una capa de servicio independiente del dashboard operativo.
Reutiliza las mismas reglas de asignación de turnos que ``app.py`` (calendario
6x2 + franjas SAP) para que los KPIs sean consistentes con la vista principal,
pero no la modifica.

Definiciones operacionales (acordadas con el área):
- Población de averías: órdenes SAP **cerradas** (estado contiene "Orden
    Notificada") y con ``downtime > 0`` para MTTR.
- MTTR (minutos perdidos) por turno = Σ downtime (minutos) / count(distinct orden).
- Hora Hombre por turno = Σ work / count(distinct orden).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
import re

import database
from sources import extract_sap_author, sap_shift_for_timestamp
from subsystems import load_hf_order_equipment_catalog, load_subsystem_catalog

# Estratos SAP fijos: Noche(23-07), Mañana(07-15), Tarde(15-23).
SAP_SHIFTS = ("Noche", "Mañana", "Tarde")

# Clasificación por vocabulario del detalle de la orden hacia familias de
# subsistema de área. Cuando la orden no imputa un subsistema estructurado, se
# asocia la familia reconocible por las palabras registradas por el técnico.
SUBSYSTEM_KEYWORDS = [
    ("Cuchillo / Corte", ("cuchillo", "corte", "overlay", "guillotina", "nak", "knife")),
    ("Banda", ("banda", "strip", "cinta", "tread", "laminado")),
    ("Torreta / Transfer", ("torreta", "transfer", "turret", "carru", "gira", "rotat")),
    ("Sensores / Scaner", ("sensor", "scaner", "scanner", "prox", "fotocelda", "photo", "detector", "lectura", "camara")),
    ("Prensa / Stitch", ("prensa", "stitch", "estamp", "presión", "presion", "aplasta", "pistón", "piston")),
    ("Cortina de seguridad", ("cortina", "seguridad", "light curtain", "cortin", "e-stop", "paro de emergencia")),
    ("Cilindro / Actuador", ("cilindro", "actuador", "gato", "bore", "piston", "pistón")),
    ("Válvula / Neumática", ("valvula", "válvula", "solenoide", "neumat", "manifold", "presostato")),
    ("Rodillos / Polín", ("polin", "polín", "rodillo", "rollo", "roller", "conveyor", "transportador")),
    ("Pernos / Torque", ("perno", "pernos", "torque", "tornillo", "apriete", "bullon", "tuerca")),
    ("Cableado / Eléctrico", ("cable", "cableado", "electric", "eléctric", "conector", "bornera", "relay", "contactor", "fusible", "breaker")),
    ("Motor / Transmisión", ("motor", "gearbox", "reductor", "transmis", "acople", "correa", "banda v", "freno", "brake")),
    ("Lubricación", ("lubric", "grasa", "aceite", "engrase", "manguera", "fuga")),
    ("Mesas / Estructura", ("mesa", "estructura", "bastidor", "frame", "platina", "soporte")),
]


def classify_subsystem(detail: str) -> str:
    """Devuelve la familia de subsistema reconocida en el detalle de la orden."""
    text = " ".join(str(detail or "").split()).lower()
    for family, keywords in SUBSYSTEM_KEYWORDS:
        for keyword in keywords:
            if keyword in text:
                return family
    return ""


def _parse_occurred_at(value: object) -> datetime | None:
    """Convierte ``dd/mm/YYYY HH:MM`` a datetime o devuelve ``None``."""
    try:
        return datetime.strptime(str(value).strip(), "%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return None


def is_closed(status: object, traffic_light_color: object = 0) -> bool:
    """Indica si una orden está cerrada/notificada."""
    text = " ".join(str(status or "").split()).lower()
    if "orden notificada" in text or "notificada" in text:
        return True
    return str(traffic_light_color) in {"2", "6", "12"}


def _sap_shift_for_order(
    order: dict, schedule_by_date: dict[str, dict[str, str]]
) -> str:
    """Resuelve la franja SAP (Noche/Mañana/Tarde) igual que el dashboard."""
    shift_definition = str(order.get("shift_definition") or "").strip()
    definition_map = {"1": "Mañana", "2": "Tarde", "3": "Noche"}
    if shift_definition in definition_map:
        return definition_map[shift_definition]
    occurred_at = _parse_occurred_at(order.get("occurred_at"))
    if occurred_at is not None:
        shift = sap_shift_for_timestamp(occurred_at.isoformat())
        if shift:
            return shift
    order_date = occurred_at.date().isoformat() if occurred_at else ""
    scheduled = schedule_by_date.get(order_date, {})
    return scheduled.get("Noche") and "Noche" or ""


def assign_shift(
    order: dict,
    schedule_by_date: dict[str, dict[str, str]],
    sap_shift: str | None = None,
) -> str:
    """Asigna el turno A/B/C/D a una orden usando calendario 6x2 o el turno
    explícito registrado en el detalle (igual que el dashboard principal)."""
    import re

    detail = " ".join(str(order.get("detail") or "").split())
    explicit = re.search(r"\bturno\s*([A-D])\b", detail, re.IGNORECASE)
    if explicit:
        return explicit.group(1).upper()
    if sap_shift is None:
        sap_shift = _sap_shift_for_order(order, schedule_by_date)
    order_date = (
        _parse_occurred_at(order.get("occurred_at")).date().isoformat()
        if _parse_occurred_at(order.get("occurred_at"))
        else ""
    )
    return schedule_by_date.get(order_date, {}).get(sap_shift, "Sin asignar")


def load_period_orders(
    database_path: str,
    start_date: str,
    end_date: str,
) -> tuple[list[dict], dict[str, dict[str, str]]]:
    """Carga órdenes SAP cerradas del rango con turno y franja resueltos.

    Entrega únicamente las órdenes asignadas a un turno A/B/C/D (los cuatro
    turnos del calendario 6x2 se consideran activos, igual que en el tablero).
    """
    orders = database.list_sap_orders_for_period(database_path, start_date[:4], end_date[:4])
    schedule_by_date = database.list_operational_turns_for_aps_dates(
        database_path, start_date, end_date
    )
    equipment_catalog = load_hf_order_equipment_catalog(
        Path(__file__).parent / "Base de datos GDM.xlsx"
    )

    parsed = []
    for order in orders:
        if database.is_excluded_tbm_order(order.get("sap_order")) or str(order.get("area") or "").strip().upper() != "TBM":
            continue
        occurred_at = _parse_occurred_at(order.get("occurred_at"))
        if occurred_at is None:
            continue
        order_date = occurred_at.date().isoformat()
        if not (start_date <= order_date <= end_date):
            continue
        if not is_closed(order.get("status"), order.get("traffic_light_color")):
            continue
        sap_shift = _sap_shift_for_order(order, schedule_by_date)
        assigned = assign_shift(order, schedule_by_date, sap_shift)
        if assigned not in {"A", "B", "C", "D"}:
            continue
        sap_order = str(order.get("sap_order") or "").strip().lstrip("0")
        subsystem = equipment_catalog.get(sap_order, str(order.get("equipment") or "").strip())
        parsed.append(
            {
                "sap_order": sap_order,
                "equipment": str(order.get("equipment") or "").strip(),
                "machine": _machine_key(order.get("equipment")),
                "subsystem": subsystem,
                "description": str(order.get("description") or "").strip(),
                "occurred_at": occurred_at,
                "occurred_date": order_date,
                "sap_shift": sap_shift,
                "shift": assigned,
                "downtime": float(order.get("downtime") or 0),
                "work": float(order.get("work") or 0),
                "status": str(order.get("status") or "").strip(),
                "detail": str(order.get("detail") or "").strip(),
            }
        )
    return parsed, schedule_by_date


def _machine_key(value: object) -> str:
    """Extrae ``HF###`` de cualquier texto de equipo, sin normalizar la máquina."""
    import re

    match = re.search(r"\bHF\s*-?\s*(\d{3})\b", str(value or ""), re.IGNORECASE)
    return f"HF{match.group(1)}" if match else ""


def _hours(minutes: float) -> float:
    """Convierte minutos a horas con dos decimales."""
    return round(minutes / 60.0, 2)


def sap_offender_equipment_label(equipment: str, catalog: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """Resuelve máquina y estación GDM de un equipo SAP identificado."""
    match = re.fullmatch(r"(?:L504-)?(HF\d{3})-(\d{6})", str(equipment or "").strip().upper())
    if not match:
        return {"machine": _machine_key(equipment), "station": ""}
    hierarchy = catalog.get(match.group(2), ())
    station = hierarchy[-1] if hierarchy else ""
    if len(hierarchy) > 1 and hierarchy[0].casefold() != station.casefold():
        station = f"{hierarchy[0]} - {station}"
    return {"machine": match.group(1), "station": station}


@lru_cache(maxsize=1)
def _sap_offender_catalog() -> dict[str, tuple[str, ...]]:
    return load_subsystem_catalog(Path(__file__).parent / "Base de datos GDM.xlsx")


def _sap_offender_order_detail(order: dict) -> dict:
    defect = order.get("defect_type")
    return {
        "sap_order": str(order.get("sap_order") or ""),
        "notification": str(order.get("notification_key") or ""),
        "occurred_at": str(order.get("occurred_at") or ""),
        "description": str(order.get("description") or ""),
        "circumstance": str(order.get("circumstance") or ""),
        "detail": str(order.get("detail") or ""),
        "minutes": round(float(order.get("damage_minutes") or 0), 2),
        "defect_type": defect if defect in {"electrical", "mechanical"} else "unknown",
    }


def _missing_equipment_machines(orders: list[dict]) -> dict[tuple[str, str], str]:
    """Resuelve la ubicación de un aviso sin equipo solo si es inequívoca."""
    candidates: dict[tuple[str, str], set[str]] = {}
    for order in orders:
        if order.get("stop_confirmed") is not True or str(order.get("damage_equipment") or "").strip():
            continue
        notification = str(order.get("notification_key") or "").strip()
        key = ("notification", notification) if notification else ("order", str(order.get("sap_order") or ""))
        machine = _machine_key(order.get("order_equipment"))
        candidates.setdefault(key, set())
        if machine:
            candidates[key].add(machine)
    return {key: next(iter(values)) if len(values) == 1 else "" for key, values in candidates.items()}


def summarize_sap_offenders(orders: list[dict]) -> list[dict]:
    """Suma minutos de parada confirmada por equipo y tipo de defecto SAP."""
    equipment_totals = {}
    counted_notifications = set()
    missing_machines = _missing_equipment_machines(orders)
    for order in orders:
        equipment = str(order.get("damage_equipment") or "").strip()
        minutes = float(order.get("damage_minutes") or 0)
        if order.get("stop_confirmed") is not True or minutes <= 0:
            continue
        notification = str(order.get("notification_key") or "").strip()
        missing_key = ("notification", notification) if notification else ("order", str(order.get("sap_order") or ""))
        machine = missing_machines.get(missing_key, "") if not equipment else ""
        key = (equipment, machine)
        bucket = equipment_totals.setdefault(key, {
            "equipment": equipment or "Sin equipo", "minutes": 0, "electrical_minutes": 0,
            "mechanical_minutes": 0, "other_minutes": 0, "orders": [],
        })
        if not equipment:
            bucket["equipment_missing"] = True
            bucket["machine"] = machine
        defect = order.get("defect_type")
        field = f"{defect}_minutes" if defect in {"electrical", "mechanical"} else "other_minutes"
        event_key = missing_key if not equipment else (("notification", notification) if notification else None)
        already_counted = event_key is not None and event_key in counted_notifications
        if not already_counted:
            bucket["minutes"] += minutes
            bucket[field] += minutes
            if event_key is not None:
                counted_notifications.add(event_key)
        if "sap_order" in order:
            order_detail = _sap_offender_order_detail(order)
            if already_counted:
                order_detail["shared_notification"] = True
            bucket["orders"].append(order_detail)
    for bucket in equipment_totals.values():
        for field in ("minutes", "electrical_minutes", "mechanical_minutes", "other_minutes"):
            bucket[field] = round(bucket[field], 2)
        bucket["orders"].sort(key=lambda item: (-item["minutes"], item["sap_order"], item["notification"]))
    return sorted(equipment_totals.values(), key=lambda item: (-item["minutes"], item["equipment"]))


def summarize_missing_equipment(orders: list[dict]) -> tuple[int, float]:
    """Cuenta órdenes sin equipo y suma sus paradas una vez por aviso compartido."""
    missing = [
        order for order in orders
        if order.get("stop_confirmed") is True
        and not str(order.get("damage_equipment") or "").strip()
    ]
    order_count = len({str(order.get("sap_order") or "") for order in missing})
    counted = set()
    minutes = 0.0
    for order in missing:
        notification = str(order.get("notification_key") or "").strip()
        key = ("notification", notification) if notification else ("order", str(order.get("sap_order") or ""))
        if key not in counted:
            duration = float(order.get("damage_minutes") or 0)
            if duration > 0:
                minutes += duration
            counted.add(key)
    return order_count, round(minutes, 2)


def list_sap_breakdown_exclusions(
    database_path: str, start_date: str, end_date: str, machines: set[str]
) -> list[dict]:
    """Lista las órdenes excluidas del Breakdown y resuelve sus autores locales."""
    details = [
        item for item in database.list_sap_damage_details(database_path, start_date, end_date)
        if not database.is_excluded_tbm_order(item.get("sap_order"))
    ]
    excluded = []
    for offender in summarize_sap_offenders(details):
        if offender.get("equipment_missing"):
            continue
        machine = sap_offender_equipment_label(offender["equipment"], {})["machine"]
        if machine not in machines:
            excluded.extend({
                **order, "reason": "Fuera del catálogo", "equipment": offender["equipment"], "machine": machine, "included": False,
            } for order in offender["orders"])
    counted = set()
    missing_machines = _missing_equipment_machines(details)
    for order in details:
        if order.get("stop_confirmed") is not True or str(order.get("damage_equipment") or "").strip():
            continue
        item = _sap_offender_order_detail(order)
        key = ("notification", item["notification"]) if item["notification"] else ("order", item["sap_order"])
        if key in counted:
            item["shared_notification"] = True
        counted.add(key)
        machine = missing_machines.get(key, "")
        excluded.append({**item, "reason": "Sin equipo", "equipment": "", "machine": machine, "included": machine in machines})
    names = database.list_sap_user_names(database_path)
    names.update(database.list_sap_author_directory_names(database_path))
    for order in excluded:
        order["author"] = extract_sap_author(order["detail"])
        order["author_name"] = names.get(order["author"].upper(), "")
    return sorted(excluded, key=lambda item: (-item["minutes"], item["sap_order"], item["notification"]))


def summarize_mttr_effort(orders: list[dict]) -> dict:
    """Calcula MTTR y Esfuerzo por turno para el conjunto de órdenes dado."""
    result: dict[str, dict] = {}
    for order in orders:
        shift = order["shift"]
        bucket = result.setdefault(
            shift,
            {
                "mttr_minutes": 0.0,
                "effort_hours": 0.0,
                "orders_total": 0,
                "orders_with_downtime": 0,
                "orders_with_work": 0,
                "downtime_minutes": 0.0,
                "work_hours": 0.0,
            },
        )
        bucket["orders_total"] += 1
        if order["downtime"] > 0:
            bucket["downtime_minutes"] += order["downtime"]
            bucket["orders_with_downtime"] += 1
        if order["work"] > 0:
            bucket["work_hours"] += order["work"]
            bucket["orders_with_work"] += 1
    for shift, bucket in result.items():
        bucket["mttr_minutes"] = (
            round(bucket["downtime_minutes"] / bucket["orders_with_downtime"], 2)
            if bucket["orders_with_downtime"]
            else 0.0
        )
        bucket["effort_hours"] = (
            round(bucket["work_hours"] / bucket["orders_with_work"], 2)
            if bucket["orders_with_work"]
            else 0.0
        )
    return result


def rank_mttr_by_shift(orders: list[dict]) -> list[dict]:
    """Ordena los turnos con parada por MTTR ascendente para el ranking."""
    by_shift = summarize_mttr_effort(orders)
    ranking = [
        {
            "shift": shift,
            "mttr_minutes": metrics["mttr_minutes"],
            "orders_with_downtime": metrics["orders_with_downtime"],
            "downtime_minutes": metrics["downtime_minutes"],
        }
        for shift, metrics in by_shift.items()
        if metrics["orders_with_downtime"] > 0
    ]
    ranking.sort(key=lambda item: (item["mttr_minutes"], item["shift"]))
    for position, item in enumerate(ranking, start=1):
        item["rank"] = position
    return ranking


def hour_man_by_shift(orders: list[dict]) -> list[dict]:
    """Resume Hora Hombre por turno sin interpretar el valor como desempeño."""
    by_shift = summarize_mttr_effort(orders)
    return [
        {
            "shift": shift,
            "hour_man_hours": metrics["effort_hours"],
            "orders_with_work": metrics["orders_with_work"],
            "work_hours": metrics["work_hours"],
        }
        for shift in ("A", "B", "C", "D")
        if (metrics := by_shift.get(shift)) and metrics["orders_with_work"] > 0
    ]


def post_pm_analysis(
    orders: list[dict],
    pm_orders: list[dict],
    machine: str,
    start_date: str,
) -> list[dict]:
    """Para una máquina, tras cada PM, calcula el tiempo hasta la siguiente
    intervención y el subsistema causante.

    ``pm_orders`` son órdenes identificadas como preventivas (tipo PM).
    """
    machine_events = sorted(
        (o["occurred_at"] for o in orders if o["machine"] == machine),
    )
    machine_pm = sorted(
        (_parse_occurred_at(o.get("occurred_at")) for o in pm_orders if _same_machine(o, machine)),
    )
    result = []
    for pm_at in machine_pm:
        following = [e for e in machine_events if e and e > pm_at]
        if not following:
            continue
        first = min(following)
        gap_days = (first.date() - pm_at.date()).days
        order = next(
            (
                o
                for o in orders
                if o["machine"] == machine and o["occurred_at"] == first
            ),
            None,
        )
        result.append(
            {
                "pm_date": pm_at.date().isoformat(),
                "failure_date": first.date().isoformat(),
                "gap_days": gap_days,
                "subsystem": order["subsystem"] if order else "",
                "sap_order": order["sap_order"] if order else "",
                "description": order["detail"][:120] if order else "",
            }
        )
    return result


def _same_machine(order: dict, machine: str) -> bool:
    return _machine_key(order.get("equipment")) == machine


def closest_month(start_date: str) -> str:
    """Mes de una fecha YYYY-MM-DD como ``YYYY-MM``."""
    return start_date[:7]


def _orders_in_range(orders: list[dict], start_date: str, end_date: str) -> list[dict]:
    """Filtra órdenes ya cargadas sin volver a consultar SQLite."""
    return [
        order for order in orders
        if start_date <= order["occurred_date"] <= end_date
    ]


def compute_sap_breakdown(database_path: str, start_date: str, end_date: str) -> dict:
    """Calcula los ofensores SAP y su cobertura sin recalcular MTTR."""
    damage_details = [
        item for item in database.list_sap_damage_details(database_path, start_date, end_date)
        if not database.is_excluded_tbm_order(item.get("sap_order"))
    ]
    sap_offenders = summarize_sap_offenders(damage_details)
    missing_equipment_count, missing_equipment_minutes = summarize_missing_equipment(damage_details)
    catalog = _sap_offender_catalog() if sap_offenders else {}
    for offender in sap_offenders:
        if offender.get("equipment_missing"):
            offender["station"] = ""
        else:
            offender.update(sap_offender_equipment_label(offender["equipment"], catalog))
    return {
        "start_date": start_date,
        "end_date": end_date,
        "sap_offenders": sap_offenders,
        "sap_offenders_coverage": {
            "total": len(damage_details),
            "available": sum(order["stop_confirmed"] is not None for order in damage_details),
            "without_notification": sum(not order["notification_key"] for order in damage_details),
            "without_equipment": missing_equipment_count,
            "without_equipment_minutes": missing_equipment_minutes,
        },
    }


def compute_sap_daily_breakdown(
    database_path: str, start_date: str, end_date: str, machines: set[str]
) -> dict:
    """Reparte intervalos SAP verificables entre días operativos de 23 a 23."""
    first_day = date.fromisoformat(start_date)
    last_day = date.fromisoformat(end_date)
    details = database.list_sap_damage_details(database_path, "0001-01-01", "9999-12-31")
    notices: dict[tuple[str, str], list[dict]] = {}
    for item in details:
        if database.is_excluded_tbm_order(item.get("sap_order")):
            continue
        occurred_at = _parse_occurred_at(item.get("occurred_at"))
        if occurred_at is None:
            continue
        notification = str(item.get("notification_key") or "").strip()
        key = ("notification", notification) if notification else ("order", str(item.get("sap_order") or ""))
        notices.setdefault(key, []).append(item)

    days = {
        (first_day + timedelta(days=offset)).isoformat(): {
            "date": (first_day + timedelta(days=offset)).isoformat(),
            "minutes": 0.0, "orders": 0, "available": 0, "unallocated": 0, "excluded": 0, "midnight": 0,
        }
        for offset in range((last_day - first_day).days + 1)
    }
    for items in notices.values():
        item = items[0]
        start, end = _sap_damage_interval(item)
        if item["stop_confirmed"] is True and float(item["damage_minutes"] or 0) > 0 and start and end:
            missing = _missing_equipment_machines(items)
            notification = str(item.get("notification_key") or "").strip()
            key = ("notification", notification) if notification else ("order", str(item.get("sap_order") or ""))
            equipment = str(item.get("damage_equipment") or "").strip()
            machine = _machine_key(equipment) if equipment else missing.get(key, "")
            for bucket in days.values():
                day = date.fromisoformat(bucket["date"])
                window_end = datetime.combine(day, time(23))
                overlap = (min(end, window_end) - max(start, window_end - timedelta(days=1))).total_seconds()
                if overlap <= 0:
                    continue
                bucket["orders"] += 1
                bucket["available"] += 1
                bucket["midnight"] += int(start.time() == time.min)
                if machine in machines:
                    bucket["minutes"] += overlap / 60
                else:
                    bucket["excluded"] += 1
        else:
            occurred_at = min(_parse_occurred_at(order["occurred_at"]) for order in items)
            operational_day = (occurred_at.date() + timedelta(days=occurred_at.hour >= 23)).isoformat()
            bucket = days.get(operational_day)
            if bucket is not None:
                bucket["orders"] += 1
                if item["stop_confirmed"] is False or (item["stop_confirmed"] is True and not item["damage_minutes"]):
                    bucket["available"] += 1
                else:
                    bucket["unallocated"] += 1

    basis = len(machines) * 24 * 60
    for bucket in days.values():
        minutes = bucket["minutes"]
        bucket["minutes"] = round(minutes, 2) if bucket["available"] else None
        bucket["percent"] = round(minutes * 100 / basis, 4) if basis and bucket["available"] else None
    return {"start_date": start_date, "end_date": end_date, "machine_count": len(machines), "days": list(days.values())}


def _sap_damage_interval(item: dict) -> tuple[datetime | None, datetime | None]:
    try:
        start = datetime.fromisoformat(item["malfunction_start"])
        end = datetime.fromisoformat(item["malfunction_end"])
        duration = float(item["damage_minutes"] or 0) * 60
        if start.tzinfo or end.tzinfo or end <= start or abs((end - start).total_seconds() - duration) > 60:
            return None, None
        return start, end
    except (TypeError, ValueError):
        return None, None


def compute_kpis(database_path: str, start_date: str, end_date: str) -> dict:
    """Reúne todos los indicadores para el rango solicitado."""
    selected_end = date.fromisoformat(end_date)
    week_start = selected_end - timedelta(days=selected_end.weekday())
    month_start = selected_end.replace(day=1)
    earliest_date = min(start_date, week_start.isoformat(), month_start.isoformat())
    all_orders, _ = load_period_orders(database_path, earliest_date, end_date)
    orders = _orders_in_range(all_orders, start_date, end_date)
    weekly_orders = _orders_in_range(all_orders, week_start.isoformat(), end_date)
    monthly_orders = _orders_in_range(all_orders, month_start.isoformat(), end_date)

    mttr_effort = summarize_mttr_effort(orders)
    breakdown = compute_sap_breakdown(database_path, start_date, end_date)
    sap_downtime_minutes = round(sum(order["downtime"] for order in orders), 2)
    sap_downtime_event_count = sum(order["downtime"] > 0 for order in orders)
    orders_payload = sorted(
        (
            {
                "sap_order": order["sap_order"],
                "machine": order["machine"],
                "subsystem": order["subsystem"],
                "description": order["description"],
                "occurred_at": order["occurred_at"].strftime("%d/%m/%Y %H:%M"),
                "sap_shift": order["sap_shift"],
                "shift": order["shift"],
                "downtime": order["downtime"],
                "work": order["work"],
                "is_event": order["downtime"] > 0 or order["work"] > 0,
                "detail": order["detail"][:160],
            }
            for order in orders
        ),
        key=lambda item: item["occurred_at"],
    )

    return {
        "start_date": start_date,
        "end_date": end_date,
        "month": closest_month(start_date),
        "order_count": len(orders),
        "aps_event_count": database.sum_oee_event_frequency(
            database_path, start_date, end_date
        ),
        "aps_lost_minutes": database.sum_oee_lost_minutes(
            database_path, start_date, end_date
        ),
        "sap_downtime_minutes": sap_downtime_minutes,
        "sap_offenders": breakdown["sap_offenders"],
        "sap_offenders_coverage": breakdown["sap_offenders_coverage"],
        "sap_downtime_event_count": sap_downtime_event_count,
        "sap_mttr_minutes": round(sap_downtime_minutes / sap_downtime_event_count, 2)
        if sap_downtime_event_count else 0,
        "by_shift": mttr_effort,
        "mttr_rankings": {
            "period": {
                "start_date": start_date,
                "end_date": end_date,
                "shifts": rank_mttr_by_shift(orders),
            },
            "weekly": {
                "start_date": week_start.isoformat(),
                "end_date": end_date,
                "shifts": rank_mttr_by_shift(weekly_orders),
            },
            "monthly": {
                "start_date": month_start.isoformat(),
                "end_date": end_date,
                "shifts": rank_mttr_by_shift(monthly_orders),
            },
        },
        "hour_man_by_shift": {
            "period": {
                "start_date": start_date,
                "end_date": end_date,
                "shifts": hour_man_by_shift(orders),
            },
            "weekly": {
                "start_date": week_start.isoformat(),
                "end_date": end_date,
                "shifts": hour_man_by_shift(weekly_orders),
            },
            "monthly": {
                "start_date": month_start.isoformat(),
                "end_date": end_date,
                "shifts": hour_man_by_shift(monthly_orders),
            },
        },
        "orders": orders_payload,
    }
