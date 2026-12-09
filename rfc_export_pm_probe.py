"""Consulta limitada de avisos IW29 y órdenes IW39 mediante RFC_READ_TABLE."""

from __future__ import annotations

import argparse
import getpass
from datetime import date

from sap_rfc import connection_parameters

MAX_NOTIFICATIONS = 500
PLANT = "L504"
LOCATION = "AREA-BUILD"


def parse_arguments() -> argparse.Namespace:
    """Valida una fecha ISO para mantener la lectura limitada a un día."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=date.today().isoformat())
    arguments = parser.parse_args()
    try:
        arguments.report_date = date.fromisoformat(arguments.date)
    except ValueError as error:
        parser.error(f"--date debe usar el formato YYYY-MM-DD: {error}")
    return arguments


def read_table(
    connection: Connection,
    table: str,
    fields: tuple[str, ...],
    options: list[str],
    rowcount: int = 1,
    rowskip: int = 0,
) -> list[dict[str, str]]:
    """Lee columnas explícitas y filtros delimitados mediante RFC_READ_TABLE."""
    result = connection.call(
        "RFC_READ_TABLE",
        QUERY_TABLE=table,
        DELIMITER="|",
        FIELDS=[{"FIELDNAME": field} for field in fields],
        OPTIONS=[{"TEXT": option} for option in options],
        ROWCOUNT=rowcount,
        ROWSKIPS=rowskip,
    )
    rows = []
    for raw_row in result.get("DATA", []):
        values = raw_row["WA"].split("|")
        rows.append(
            {
                field: values[index].strip() if index < len(values) else ""
                for index, field in enumerate(fields)
            }
        )
    return rows


def read_table_complete(
    connection: Connection,
    table: str,
    fields: tuple[str, ...],
    options: list[str],
    page_size: int = MAX_NOTIFICATIONS,
) -> list[dict[str, str]]:
    """Lee páginas RFC completas o informa si se supera el límite seguro."""
    rows = []
    for offset in range(0, 10000, page_size):
        page = read_table(connection, table, fields, options, page_size, rowskip=offset)
        rows.extend(page)
        if len(page) < page_size:
            return rows
    raise RuntimeError(f"La consulta RFC de {table} alcanzó el límite de 10000 filas.")


def value_range(rows: list[dict[str, str]], field: str) -> tuple[str, str]:
    """Devuelve los extremos numéricos de un identificador SAP no vacío."""
    values = sorted(row[field] for row in rows if row.get(field))
    if not values:
        return "", ""
    return values[0], values[-1]


def main() -> None:
    """Une avisos N1 con órdenes PM sin escribir ni guardar datos SAP."""
    try:
        from pyrfc import (
            ABAPApplicationError,
            ABAPRuntimeError,
            CommunicationError,
            Connection,
            LogonError,
        )
    except ImportError as error:
        raise SystemExit("No se encontró pyrfc; instale el cliente RFC antes de ejecutar la consulta.") from error
    arguments = parse_arguments()
    user = input("SAP user: ").strip()
    password = getpass.getpass("SAP password: ")
    if not user or not password:
        raise RuntimeError("El usuario y la contraseña SAP son obligatorios.")

    parameters = connection_parameters(user=user, password=password)
    sap_date = arguments.report_date.strftime("%Y%m%d")
    connection = None
    try:
        connection = Connection(**parameters)
        notifications = read_table(
            connection,
            "QMEL",
            ("QMNUM", "QMART", "STRMN", "STRUR", "QMTXT", "QMNAM"),
            [f"QMART = 'N1' AND STRMN = '{sap_date}'"],
            MAX_NOTIFICATIONS,
        )
        notification_start, notification_end = value_range(notifications, "QMNUM")
        assignments = read_table(
            connection,
            "AFIH",
            ("QMNUM", "AUFNR", "IWERK", "ILOAN"),
            [f"QMNUM >= '{notification_start}' AND QMNUM <= '{notification_end}'"],
            MAX_NOTIFICATIONS * 2,
        ) if notification_start else []
        assignments_by_notification = {
            assignment["QMNUM"]: assignment for assignment in assignments
        }
        order_start, order_end = value_range(assignments, "AUFNR")
        orders = read_table(
            connection,
            "AUFK",
            ("AUFNR", "WERKS", "STORT", "AUART", "KTEXT", "OBJNR"),
            [f"AUFNR >= '{order_start}' AND AUFNR <= '{order_end}'"],
            MAX_NOTIFICATIONS * 4,
        ) if order_start else []
        orders_by_number = {order["AUFNR"]: order for order in orders}
        matching_rows = []
        for notification in notifications:
            assignment = assignments_by_notification.get(notification["QMNUM"], {})
            order_data = orders_by_number.get(assignment.get("AUFNR", ""), {})
            if order_data.get("WERKS") != PLANT or order_data.get("STORT") != LOCATION:
                continue
            matching_rows.append((notification, assignment, order_data))

        print(
            f"Avisos N1 recibidos: {len(notifications)}; "
            f"L504 / AREA-BUILD: {len(matching_rows)}"
        )
        for notification, assignment, order_data in matching_rows:
            print(
                " | ".join(
                    (
                        notification["QMNUM"],
                        notification["STRMN"],
                        notification["STRUR"],
                        assignment.get("AUFNR", "SIN_ORDEN"),
                        order_data.get("WERKS", ""),
                        order_data.get("STORT", ""),
                        notification["QMTXT"],
                    )
                )
            )
    except LogonError:
        raise SystemExit("SAP rechazo el inicio de sesion.") from None
    except (CommunicationError, ABAPApplicationError, ABAPRuntimeError) as error:
        raise SystemExit(f"No fue posible consultar avisos u órdenes PM: {error}") from None
    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    main()