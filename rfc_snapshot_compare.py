"""Guarda una instantánea RFC aislada y la compara con la caché Semáforo actual."""

from __future__ import annotations

import argparse
import getpass
import json
import random
import time as clock
from datetime import date, datetime, time
from pathlib import Path

import database
from rfc_export_pm_probe import LOCATION, MAX_NOTIFICATIONS, PLANT, read_table, read_table_complete, value_range
from sap_damage import parse_damage_detail
from sap_rfc import (
    RFC_MAX_ATTEMPTS,
    RFC_RETRY_BASE_SECONDS,
    RFC_TIMEOUT_SECONDS,
    connection_parameters,
)
from subsystems import normalize_hf_machine


ROOT = Path(__file__).parent
PRODUCTION_DATABASE = ROOT / "instance" / "correctivo_hf.sqlite3"
RFC_DATABASE = ROOT / "instance" / "correctivo_hf_rfc.sqlite3"
RESULTS_DIRECTORY = ROOT / "rfc_exports"
def parse_arguments() -> argparse.Namespace:
    """Valida la fecha a exportar sin permitir un rango no acotado."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Fecha de aviso YYYY-MM-DD.")
    parser.add_argument(
        "--shift",
        choices=("noche", "manana", "tarde"),
        help="Limita la comparación RFC a la franja Semáforo indicada.",
    )
    arguments = parser.parse_args()
    try:
        arguments.report_date = date.fromisoformat(arguments.date)
    except ValueError as error:
        parser.error(f"--date debe usar el formato YYYY-MM-DD: {error}")
    return arguments


def _load_assignments(connection: Connection, notifications: list[dict]) -> list[dict]:
    """Consulta rangos acotados y conserva solo los avisos solicitados."""
    identifiers = {row["QMNUM"] for row in notifications if row.get("QMNUM")}
    if any(not identifier.isdigit() or len(identifier) > 12 for identifier in identifiers):
        raise ValueError("Identificador de aviso SAP inválido.")
    ordered = sorted(identifiers, key=int)
    assignments = []
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and int(ordered[end]) - int(ordered[start]) < 1000:
            end += 1
        rows = read_table_complete(
            connection,
            "AFIH",
            ("QMNUM", "AUFNR", "IWERK", "ILOAN"),
            [f"QMNUM >= '{ordered[start]}' AND QMNUM <= '{ordered[end - 1]}'"],
            MAX_NOTIFICATIONS * 2,
        )
        assignments.extend(row for row in rows if row.get("QMNUM") in identifiers)
        start = end
    return assignments


def fetch_orders(
    connection: Connection,
    report_date: date,
    include_work: bool = True,
    include_related_details: bool = True,
    include_confirmations: bool | None = None,
) -> list[dict]:
    """Lee avisos N1, órdenes PM y trabajo confirmado de L504/AREA-BUILD."""
    sap_date = report_date.strftime("%Y%m%d")
    notifications = read_table_complete(
        connection,
        "QMEL",
        ("QMNUM", "QMART", "STRMN", "STRUR", "QMTXT", "QMNAM"),
        [f"QMART = 'N1' AND STRMN = '{sap_date}'"],
        MAX_NOTIFICATIONS,
    )
    assignments = _load_assignments(connection, notifications)
    assignments_by_notification = {row["QMNUM"]: row for row in assignments}
    order_start, order_end = value_range(assignments, "AUFNR")
    orders = read_table_complete(
        connection,
        "AUFK",
        ("AUFNR", "WERKS", "STORT", "AUART", "KTEXT", "OBJNR"),
        [f"AUFNR >= '{order_start}' AND AUFNR <= '{order_end}'",
         f"AND WERKS = '{PLANT}' AND STORT = '{LOCATION}'"],
        MAX_NOTIFICATIONS * 4,
    ) if order_start else []
    orders_by_number = {row["AUFNR"]: row for row in orders}
    requested_order_numbers = {
        assignments_by_notification.get(notification["QMNUM"], {}).get("AUFNR", "")
        for notification in notifications
    }
    orders_by_number = {
        number: order for number, order in orders_by_number.items()
        if number in requested_order_numbers
    }
    if include_confirmations is None:
        include_confirmations = include_related_details
    confirmed_orders = _load_iw41_confirmed_orders(connection, orders_by_number) if include_confirmations else set()
    work_by_order = (
        _load_confirmed_work(connection, orders_by_number)
        if include_work and include_related_details
        else {}
    )
    functional_locations = (
        _load_functional_locations(
            connection, [assignment for assignment in assignments if assignment.get("AUFNR") in orders_by_number]
        )
        if include_related_details else {}
    )

    results = []
    for notification in notifications:
        assignment = assignments_by_notification.get(notification["QMNUM"], {})
        order_number = assignment.get("AUFNR", "")
        order = orders_by_number.get(order_number, {})
        if order.get("WERKS") != PLANT or order.get("STORT") != LOCATION:
            continue
        occurred_at = datetime.strptime(
            notification["STRMN"] + notification["STRUR"], "%Y%m%d%H%M%S"
        )
        results.append(
            {
                "area": "TBM",
                "equipment": normalize_hf_machine(
                    functional_locations.get(assignment.get("ILOAN", ""), "")
                ) or LOCATION,
                "description": notification["QMTXT"],
                "detail": notification["QMNAM"],
                "sap_order": order_number,
                "occurred_at": occurred_at.strftime("%d/%m/%Y %H:%M"),
                "status": "Orden notificada" if order_number in confirmed_orders else "Pendiente",
                "downtime": 0,
                "work": work_by_order.get(order_number, 0),
                "work_reported": order_number in work_by_order,
                "notification": notification["QMNUM"],
                "shift_definition": "",
                "traffic_light_color": 0,
                "circumstance": "",
                "gmct": "",
                "technician": "",
            }
        )
    return results


def _load_iw41_confirmed_orders(connection: Connection, orders_by_number: dict[str, dict]) -> set[str]:
    """Devuelve órdenes con una confirmación IW41 activa registrada en AFRU."""
    confirmed_orders = set()
    order_numbers = list(orders_by_number)
    for start in range(0, len(order_numbers), 3):
        batch = order_numbers[start:start + 3]
        options = ",".join(f"'{order_number}'" for order_number in batch)
        rows = read_table_complete(
            connection,
            "AFRU",
            ("AUFNR", "RUECK", "STOKZ"),
            [f"AUFNR IN ({options})"],
            len(batch) * 20,
        )
        confirmed_orders.update(
            row["AUFNR"]
            for row in rows
            if row.get("AUFNR") and row.get("RUECK") and not row.get("STOKZ")
        )
    return confirmed_orders


def _load_confirmed_work(connection: Connection, orders_by_number: dict[str, dict]) -> dict[str, float]:
    """Suma el trabajo confirmado por las operaciones de cada orden PM."""
    try:
        from pyrfc import ABAPApplicationError, ABAPRuntimeError, CommunicationError
    except ImportError:
        return {}
    work_by_order = {}
    for order_number in orders_by_number:
        try:
            response = connection.call("BAPI_ALM_ORDER_GET_DETAIL", NUMBER=order_number.zfill(12))
        except (ABAPApplicationError, ABAPRuntimeError, CommunicationError):
            continue
        if any(message.get("TYPE") in {"A", "E"} for message in response.get("RETURN", [])):
            continue
        work_hours = 0.0
        for operation in response.get("ET_OPERATIONS", []):
            actual = float(operation.get("WORK_ACTUAL") or 0)
            unit = str(operation.get("UN_WORK_ISO") or operation.get("UN_WORK") or "").strip().upper()
            if unit in {"MIN", "MINUTE"}:
                work_hours += actual / 60
            elif unit in {"H", "HR", "HUR", "STD"}:
                work_hours += actual
            elif actual:
                break
        else:
            work_by_order[order_number] = work_hours
    return work_by_order


def load_unmatched_sap_data(web_only: list[dict], rfc_only: list[dict]) -> tuple[dict[str, float], list[dict], int]:
    """Completa Work de órdenes web y paradas de avisos ausentes en Semáforo."""
    if not web_only and not rfc_only:
        return {}, [], 0
    try:
        from pyrfc import ABAPApplicationError, ABAPRuntimeError, CommunicationError, Connection, LogonError
    except ImportError:
        return {}, [], len(web_only) + len(rfc_only)
    try:
        connection = Connection(config={"timeout": RFC_TIMEOUT_SECONDS}, **connection_parameters())
    except (RuntimeError, LogonError, CommunicationError) as error:
        print(f"No se pudo completar SAP: {type(error).__name__}", flush=True)
        return {}, [], len(web_only) + len(rfc_only)
    try:
        numbers = {str(order.get("sap_order") or "").strip().zfill(12) for order in web_only}
        valid_numbers = {number for number in numbers if number.isdigit() and len(number) == 12 and int(number)}
        work = _load_confirmed_work(connection, {number: {} for number in valid_numbers})
        failed = len(numbers - valid_numbers) + len(valid_numbers - work.keys())
        details = []
        for order in rfc_only:
            notification = str(order.get("notification") or "").strip()
            try:
                if not notification.isdigit() or len(notification) > 12:
                    raise ValueError("Aviso inválido")
                response = connection.call("BAPI_ALM_NOTIF_GET_DETAIL", NUMBER=notification.zfill(12))
                details.append(parse_damage_detail(notification, response))
            except (ABAPApplicationError, ABAPRuntimeError, CommunicationError, ValueError) as error:
                print(f"No se pudo consultar la parada SAP: {type(error).__name__}", flush=True)
                failed += 1
        return work, details, failed
    finally:
        connection.close()


def _load_functional_locations(connection: Connection, assignments: list[dict]) -> dict[str, str]:
    """Resuelve identificadores internos de ubicación a su código funcional visible."""
    location_ids = sorted({assignment.get("ILOAN", "") for assignment in assignments if assignment.get("ILOAN")})
    locations = {}
    for start in range(0, len(location_ids), 3):
        location_ids_batch = location_ids[start:start + 3]
        options = ",".join(f"'{location_id}'" for location_id in location_ids_batch)
        rows = read_table(
            connection, "ILOA", ("ILOAN", "TPLNR"), [f"ILOAN IN ({options})"], len(location_ids_batch)
        )
        locations.update({row["ILOAN"]: row["TPLNR"] for row in rows if row.get("TPLNR")})
    return locations


def load_rfc_orders(
    report_date: date,
    include_work: bool = True,
    include_related_details: bool = True,
    include_confirmations: bool | None = None,
) -> tuple[list[dict], dict]:
    """Carga órdenes RFC usando la cuenta técnica configurada en el entorno."""
    try:
        from pyrfc import (
            ABAPApplicationError,
            ABAPRuntimeError,
            CommunicationError,
            Connection,
            LogonError,
        )
    except ImportError as error:
        return [], {"status": "unavailable", "kind": "rfc", "detail": "No se encontró pyrfc."}
    try:
        parameters = connection_parameters()
    except RuntimeError as error:
        return [], {"status": "unavailable", "kind": "rfc", "detail": str(error)}

    for attempt in range(1, RFC_MAX_ATTEMPTS + 1):
        connection = None
        try:
            connection = Connection(config={"timeout": RFC_TIMEOUT_SECONDS}, **parameters)
            orders = fetch_orders(
                connection,
                report_date,
                include_work,
                include_related_details,
                include_confirmations,
            )
            missing_work = sum(not order["work_reported"] for order in orders) if include_work and include_related_details else 0
            return orders, {
                "status": "partial" if missing_work else "ok",
                "kind": "rfc",
                "detail": f"RFC_READ_TABLE SAP; {missing_work} órdenes sin Work confirmado." if missing_work else "RFC_READ_TABLE SAP.",
            }
        except CommunicationError as error:
            if attempt == RFC_MAX_ATTEMPTS:
                return [], {
                    "status": "unavailable",
                    "kind": "rfc",
                    "detail": f"RFC falló tras {attempt} intentos: {error}",
                }
            delay = RFC_RETRY_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0, 0.25)
            clock.sleep(delay)
        except (LogonError, ABAPApplicationError, ABAPRuntimeError, RuntimeError) as error:
            return [], {"status": "unavailable", "kind": "rfc", "detail": str(error)}
        finally:
            if connection is not None:
                connection.close()
    return [], {"status": "unavailable", "kind": "rfc", "detail": "RFC sin resultado."}


def compare_orders(
    report_date: date, rfc_orders: list[dict], selected_shift: str | None = None
) -> dict[str, object]:
    """Contrasta el conjunto RFC con la caché productiva por número de aviso."""
    production_orders = database.list_sap_orders(PRODUCTION_DATABASE, report_date.isoformat())
    if selected_shift:
        production_orders = _orders_in_shift(production_orders, selected_shift)
        rfc_orders = _orders_in_shift(rfc_orders, selected_shift)
    production_by_notice = {
        _notification_key(row["notification"]): row
        for row in production_orders
        if row.get("notification")
    }
    rfc_by_notice = {
        _notification_key(row["notification"]): row for row in rfc_orders if row.get("notification")
    }
    shared = sorted(set(production_by_notice) & set(rfc_by_notice))
    field_mismatches = []
    for notice in shared:
        production = production_by_notice[notice]
        rfc = rfc_by_notice[notice]
        differences = {}
        if _sap_number_key(production.get("sap_order")) != _sap_number_key(rfc.get("sap_order")):
            differences["sap_order"] = {
                "semaforo": production.get("sap_order", ""),
                "rfc": rfc.get("sap_order", ""),
            }
        for field in ("occurred_at", "description"):
            if str(production.get(field, "")).strip() != str(rfc.get(field, "")).strip():
                differences[field] = {"semaforo": production.get(field, ""), "rfc": rfc.get(field, "")}
        if differences:
            field_mismatches.append({"notification": notice, "differences": differences})
    return {
        "date": report_date.isoformat(),
        "shift": selected_shift,
        "semaforo_notifications": len(production_by_notice),
        "rfc_notifications": len(rfc_by_notice),
        "shared_notifications": len(shared),
        "only_semaforo": sorted(
            production_by_notice[notice]["notification"]
            for notice in set(production_by_notice) - set(rfc_by_notice)
        ),
        "only_rfc": sorted(
            rfc_by_notice[notice]["notification"]
            for notice in set(rfc_by_notice) - set(production_by_notice)
        ),
        "field_mismatches": field_mismatches,
        "not_compared": ["shift_definition", "traffic_light_color", "circumstance", "work", "gmct", "technician"],
    }


def _orders_in_shift(orders: list[dict], selected_shift: str) -> list[dict]:
    """Conserva órdenes cuya hora pertenece a la franja fija de Semáforo."""
    windows = {
        "noche": (time(0), time(7)),
        "manana": (time(7), time(15)),
        "tarde": (time(15), time(23)),
    }
    start, end = windows[selected_shift]
    filtered_orders = []
    for order in orders:
        try:
            occurred_at = datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M")
        except (KeyError, TypeError, ValueError):
            continue
        if start <= occurred_at.time() < end:
            filtered_orders.append(order)
    return filtered_orders


def _notification_key(notification: object) -> str:
    """Devuelve la representación SAP canónica de un aviso numérico."""
    return _sap_number_key(notification)


def _sap_number_key(value: object) -> str:
    """Devuelve un identificador SAP numérico sin ceros de relleno."""
    normalized_value = str(value).strip()
    return normalized_value.lstrip("0") or "0"


def main() -> None:
    """Guarda la instantánea RFC separada y emite un JSON de comparación."""
    try:
        from pyrfc import (
            ABAPApplicationError,
            ABAPRuntimeError,
            CommunicationError,
            Connection,
            LogonError,
        )
    except ImportError as error:
        raise SystemExit("No se encontró pyrfc; instale el cliente RFC antes de ejecutar la extracción.") from error
    arguments = parse_arguments()
    user = input("SAP user: ").strip()
    password = getpass.getpass("SAP password: ")
    if not user or not password:
        raise RuntimeError("El usuario y la contraseña SAP son obligatorios.")
    parameters = connection_parameters(user=user, password=password)
    connection = None
    try:
        connection = Connection(**parameters)
        rfc_orders = fetch_orders(connection, arguments.report_date)
        database.initialize(RFC_DATABASE)
        database.save_sap_orders(RFC_DATABASE, rfc_orders)
        comparison = compare_orders(arguments.report_date, rfc_orders, arguments.shift)
        RESULTS_DIRECTORY.mkdir(exist_ok=True)
        result_path = RESULTS_DIRECTORY / f"semaforo_rfc_comparison_{arguments.report_date:%Y%m%d}.json"
        result_path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Instantánea RFC guardada: {RFC_DATABASE}")
        print(f"Comparación guardada: {result_path}")
        print(
            "Coincidencias por aviso: "
            f"{comparison['shared_notifications']} | "
            f"Solo Semáforo: {len(comparison['only_semaforo'])} | "
            f"Solo RFC: {len(comparison['only_rfc'])} | "
            f"Diferencias de campos: {len(comparison['field_mismatches'])}"
        )
    except LogonError:
        raise SystemExit("SAP rechazo el inicio de sesion.") from None
    except (CommunicationError, ABAPApplicationError, ABAPRuntimeError) as error:
        raise SystemExit(f"No fue posible crear la instantánea RFC: {error}") from None
    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    main()