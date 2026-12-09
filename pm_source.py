"""Extracción RFC de avisos preventivos N2 y órdenes ZM03 para las HF."""

from __future__ import annotations

import random
import time as clock
from datetime import date, datetime

from rfc_export_pm_probe import MAX_NOTIFICATIONS, PLANT, read_table, read_table_complete
from rfc_snapshot_compare import _load_functional_locations, _load_iw41_confirmed_orders
from sap_rfc import (
    RFC_MAX_ATTEMPTS,
    RFC_RETRY_BASE_SECONDS,
    RFC_TIMEOUT_SECONDS,
    connection_parameters,
)
from subsystems import normalize_hf_machine


PM_NOTIFICATION_TYPE = "N2"
PM_ORDER_TYPE = "ZM03"


def _read_complete_by_ids(connection, table: str, fields: tuple[str, ...], field: str, values: list[str]) -> list[dict]:
    rows = []
    for start in range(0, len(values), 3):
        batch = values[start:start + 3]
        if any(not value.isdigit() or len(value) > 12 for value in batch):
            raise ValueError(f"Identificador SAP inválido para {table}.")
        options = ",".join(f"'{value}'" for value in batch)
        rows.extend(read_table_complete(connection, table, fields, [f"{field} IN ({options})"]))
    return rows


def fetch_pm_created_orders(connection, report_date: date) -> list[dict]:
    """Obtiene órdenes ZM03 creadas en la fecha, asociadas a avisos N2 y máquinas HF."""
    sap_date = report_date.strftime("%Y%m%d")
    orders = read_table_complete(
        connection, "AUFK", ("AUFNR", "AUART", "ERDAT", "WERKS"),
        [f"AUART = '{PM_ORDER_TYPE}' AND ERDAT = '{sap_date}'", f"AND WERKS = '{PLANT}'"],
    )
    order_ids = [row["AUFNR"] for row in orders if row.get("AUFNR")]
    assignments = _read_complete_by_ids(
        connection, "AFIH", ("QMNUM", "AUFNR", "IWERK", "ILOAN", "GEWRK"), "AUFNR", order_ids,
    )
    notification_ids = sorted({row["QMNUM"] for row in assignments if row.get("QMNUM")})
    notifications = _read_complete_by_ids(
        connection, "QMEL", ("QMNUM", "QMART", "QMDAT", "QMTXT", "ARBPL"), "QMNUM", notification_ids,
    )
    notifications_by_number = {row["QMNUM"]: row for row in notifications}
    locations = _load_functional_locations(connection, assignments)
    centers = _load_work_center_details(connection, notifications)
    result = []
    for assignment in assignments:
        notification = notifications_by_number.get(assignment.get("QMNUM", ""), {})
        machine = normalize_hf_machine(locations.get(assignment.get("ILOAN", ""), ""))
        if notification.get("QMART") != PM_NOTIFICATION_TYPE or not machine:
            continue
        occurred_at = datetime.strptime(notification["QMDAT"], "%Y%m%d").strftime("%d/%m/%Y")
        center = centers.get(notification.get("ARBPL", ""), {})
        result.append({
            "sap_order": assignment["AUFNR"], "notification": notification["QMNUM"],
            "selected_date": report_date.isoformat(), "occurred_at": occurred_at,
            "machine": machine, "description": notification.get("QMTXT", ""),
            "observation": _notification_circumstances(connection, notification["QMNUM"]),
            "owner": center.get("name", ""), "work_center": center.get("code", ""),
            "cost_center": assignment.get("IWERK", ""), "notification_type": PM_NOTIFICATION_TYPE,
            "order_type": PM_ORDER_TYPE,
        })
    if len({row["sap_order"] for row in result}) != len(result):
        raise ValueError("SAP devolvió varias asociaciones para una orden PM.")
    return result


def fetch_pm_checks(connection, order_numbers: list[str]) -> list[dict]:
    """Consulta creación, cierre SAP y confirmaciones activas de cada orden."""
    if any(not number.strip().isdigit() or len(number.strip()) > 12 for number in order_numbers):
        raise ValueError("Número de orden PM inválido.")
    keys = [number.strip().zfill(12) for number in order_numbers]
    if len(set(keys)) != len(keys):
        raise ValueError("Números de orden PM duplicados.")
    orders = _read_complete_by_ids(
        connection, "AUFK", ("AUFNR", "AUART", "ERDAT", "OBJNR"), "AUFNR", keys,
    )
    by_number = {row["AUFNR"]: row for row in orders}
    if len(orders) != len(keys) or len(by_number) != len(keys) or set(by_number) != set(keys):
        raise ValueError("SAP no devolvió todas las órdenes solicitadas de forma única.")
    objects = [row.get("OBJNR", "") for row in orders]
    if any(not obj.isalnum() or len(obj) > 22 for obj in objects) or len(set(objects)) != len(objects):
        raise ValueError("Objeto de estado SAP ausente, inválido o duplicado.")
    states_by_object = {obj: set() for obj in objects}
    for start in range(0, len(objects), 3):
        options = ",".join(f"'{obj}'" for obj in objects[start:start + 3])
        states = read_table_complete(
            connection, "JEST", ("OBJNR", "STAT", "INACT"),
            [f"OBJNR IN ({options})", "AND INACT = ' '"], 100,
        )
        for state in states:
            if state.get("OBJNR") in states_by_object:
                states_by_object[state["OBJNR"]].add(state.get("STAT", ""))
    confirmed = _load_iw41_confirmed_orders(connection, by_number)
    checks = []
    for number in keys:
        order = by_number[number]
        states = states_by_object[order["OBJNR"]]
        if order.get("AUART") != PM_ORDER_TYPE or not any(state.startswith("I") for state in states):
            raise ValueError("Orden PM sin estados SAP activos verificables.")
        created = datetime.strptime(order["ERDAT"], "%Y%m%d").date().isoformat()
        status = "Cerrada" if states & {"I0045", "I0046"} else "Notificada" if number in confirmed else "Pendiente"
        checks.append({"sap_order": number.lstrip("0"), "created_date": created, "status": status})
    return checks


def _read_rows_by_ids(connection, table: str, fields: tuple[str, ...], field: str, values: list[str]) -> list[dict]:
    """Lee RFC_READ_TABLE por IDs exactos en lotes compatibles con OPTIONS."""
    rows = []
    for start in range(0, len(values), 3):
        batch = values[start:start + 3]
        options = ",".join(f"'{value}'" for value in batch)
        rows.extend(read_table(connection, table, fields, [f"{field} IN ({options})"], len(batch)))
    return rows


def _notification_circumstances(connection, notification_number: str) -> str:
    """Obtiene Circunstancias mediante el detalle funcional del aviso SAP."""
    response = connection.call(
        "BAPI_ALM_NOTIF_GET_DETAIL",
        NUMBER=str(notification_number).strip().zfill(12),
    )
    text_lines = response.get("NOTIFHDTEXT", [])
    if isinstance(text_lines, dict):
        text_lines = [text_lines]
    if not isinstance(text_lines, list):
        return ""
    return " ".join(
        str(line.get("TEXT_LINE") or line.get("TDLINE") or line.get("TEXT") or "").strip()
        for line in text_lines
        if str(line.get("TEXT_LINE") or line.get("TDLINE") or line.get("TEXT") or "").strip()
    )


def _load_work_center_details(connection, notifications: list[dict]) -> dict[str, dict[str, str]]:
    """Resuelve el puesto responsable del aviso y su descripción en español."""
    work_center_ids = sorted({row.get("ARBPL", "") for row in notifications if row.get("ARBPL")})
    if not work_center_ids:
        return {}
    if any(not value.isdigit() or len(value) != 8 for value in work_center_ids):
        raise ValueError("ID de puesto responsable SAP no válido")
    centers = _read_rows_by_ids(connection, "CRHD", ("OBJID", "OBJTY", "ARBPL"), "OBJID", work_center_ids)
    descriptions = {}
    for start in range(0, len(work_center_ids), 3):
        batch = work_center_ids[start:start + 3]
        options = ",".join(f"'{value}'" for value in batch)
        rows = read_table_complete(
            connection, "CRTX", ("OBJID", "KTEXT"),
            [f"OBJID IN ({options})", "AND OBJTY = 'A' AND SPRAS = 'S'"], len(batch),
        )
        descriptions.update({row["OBJID"]: row["KTEXT"] for row in rows if row.get("OBJID")})
    return {
        row["OBJID"]: {"code": row.get("ARBPL", ""), "name": descriptions.get(row["OBJID"], "")}
        for row in centers if row.get("OBJID") and row.get("OBJTY") == "A"
    }


def fetch_pm_orders(connection, report_date: date) -> list[dict]:
    """Obtiene avisos N2 vinculados a órdenes ZM03 de Área Build para un día."""
    sap_date = report_date.strftime("%Y%m%d")
    notifications = read_table(
        connection,
        "QMEL",
        ("QMNUM", "QMART", "QMDAT", "STRUR", "QMTXT", "ARBPL"),
        [f"QMART = '{PM_NOTIFICATION_TYPE}' AND QMDAT = '{sap_date}'"],
        MAX_NOTIFICATIONS,
    )
    notification_ids = [row["QMNUM"] for row in notifications if row.get("QMNUM")]
    if not notification_ids:
        return []
    assignments = _read_rows_by_ids(
        connection,
        "AFIH",
        ("QMNUM", "AUFNR", "IWERK", "ILOAN", "GEWRK"),
        "QMNUM",
        notification_ids,
    )
    assignments_by_notification = {assignment["QMNUM"]: assignment for assignment in assignments}
    order_ids = [row["AUFNR"] for row in assignments if row.get("AUFNR")]
    if not order_ids:
        return []
    orders = _read_rows_by_ids(
        connection,
        "AUFK",
        ("AUFNR", "WERKS", "STORT", "AUART", "KTEXT", "KOSTV"),
        "AUFNR",
        order_ids,
    )
    orders_by_number = {order["AUFNR"]: order for order in orders}
    confirmed_orders = _load_iw41_confirmed_orders(connection, orders_by_number)
    locations = _load_functional_locations(connection, assignments)
    work_centers = _load_work_center_details(connection, notifications)
    result = []
    for notification in notifications:
        assignment = assignments_by_notification.get(notification["QMNUM"], {})
        order = orders_by_number.get(assignment.get("AUFNR", ""), {})
        if (
            notification.get("QMART") != PM_NOTIFICATION_TYPE
            or order.get("AUART") != PM_ORDER_TYPE
        ):
            continue
        machine = normalize_hf_machine(locations.get(assignment.get("ILOAN", ""), ""))
        if not machine:
            continue
        try:
            occurred_at = datetime.strptime(notification["QMDAT"], "%Y%m%d")
        except ValueError:
            continue
        work_center = work_centers.get(notification.get("ARBPL", ""), {})
        result.append(
            {
                "sap_order": assignment.get("AUFNR", ""),
                "notification": notification["QMNUM"],
                "selected_date": report_date.isoformat(),
                "occurred_at": occurred_at.strftime("%d/%m/%Y"),
                "machine": machine,
                "description": notification.get("QMTXT", ""),
                "observation": _notification_circumstances(connection, notification["QMNUM"]),
                "owner": work_center.get("name", ""),
                "work_center": work_center.get("code", ""),
                "cost_center": assignment.get("IWERK", ""),
                "status": "Notificada" if assignment.get("AUFNR", "") in confirmed_orders else "Pendiente",
                "notification_type": PM_NOTIFICATION_TYPE,
                "order_type": PM_ORDER_TYPE,
            }
        )
    return result


def load_rfc_pm_orders(report_date: date) -> tuple[list[dict], dict]:
    """Carga las órdenes PM con reintentos y devuelve un estado apto para sincronización."""
    try:
        from pyrfc import ABAPApplicationError, ABAPRuntimeError, CommunicationError, Connection, LogonError
    except ImportError:
        return [], {"status": "unavailable", "kind": "rfc", "detail": "No se encontró pyrfc."}
    try:
        parameters = connection_parameters()
    except RuntimeError as error:
        return [], {"status": "unavailable", "kind": "rfc", "detail": str(error)}
    for attempt in range(1, RFC_MAX_ATTEMPTS + 1):
        connection = None
        try:
            connection = Connection(config={"timeout": RFC_TIMEOUT_SECONDS}, **parameters)
            return fetch_pm_orders(connection, report_date), {
                "status": "ok", "kind": "rfc", "detail": "RFC N2/ZM03 Área Build.",
            }
        except CommunicationError as error:
            if attempt == RFC_MAX_ATTEMPTS:
                return [], {"status": "unavailable", "kind": "rfc", "detail": f"RFC falló: {error}"}
            clock.sleep(RFC_RETRY_BASE_SECONDS * 2 ** (attempt - 1) + random.uniform(0, 0.25))
        except (LogonError, ABAPApplicationError, ABAPRuntimeError) as error:
            return [], {"status": "unavailable", "kind": "rfc", "detail": str(error)}
        finally:
            if connection is not None:
                connection.close()
    return [], {"status": "unavailable", "kind": "rfc", "detail": "RFC sin resultado."}