"""Cliente de solo lectura para los cierres del visualizador REDTAG corporativo."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from network import fetch

DETAIL_ROWS_INDEX = 14
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_ASSIGNMENT_RESPONSE_BYTES = 20 * 1024 * 1024
DEFAULT_REDTAG_DETAIL_URL = "https://cl01sv37a/ingenieria/redtag/static/phpscripts/mysql/dash_totals.php"
DEFAULT_REDTAG_ASSIGNMENT_URL = "https://cl01sv37a/ingenieria/redtag/static/phpscripts/mysql/tabla_dash.php"


def load_closed_redtags(month: str, endpoint_url: str) -> tuple[list[dict], dict]:
    """Consulta cierres HVA del mes y selecciona únicamente campos operativos."""
    if not endpoint_url:
        return [], _source("unavailable", "Fuente REDTAG deshabilitada.")
    try:
        start, end = _month_window(month)
    except ValueError:
        return [], _source("unavailable", "Mes REDTAG no válido.")

    parameters = {
        "division": "Div-B",
        "depto": "HVA",
        "maquina": "",
        "subsistema": "",
        "start": start.strftime("%Y-%m-%d %H:%M:%S"),
        "end": end.strftime("%Y-%m-%d %H:%M:%S"),
    }
    request = Request(
        endpoint_url,
        data=urlencode(parameters).encode("ascii"),
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Correctivo-HF/1.0"},
    )
    try:
        content = fetch(request, timeout=5, maximum_bytes=MAX_RESPONSE_BYTES)
        records = parse_closed_redtags(content)
        return records, _source("ok", f"Visualizador REDTAG · {len(records)} cierres del mes")
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
        return [], _source("unavailable", f"REDTAG no disponible: {error}")


def load_redtag_assignment_cards(month: str, endpoint_url: str) -> tuple[list[dict], dict]:
    """Obtiene tarjetas REDTAG asignadas sin excluir abiertos de meses anteriores."""
    if not endpoint_url:
        return [], _source("unavailable", "Fuente REDTAG de asignaciones deshabilitada.")
    try:
        _month_window(month)
        request = Request(
            endpoint_url,
            data=urlencode({"filtroF": "A", "filtroZ": "T"}).encode("ascii"),
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Correctivo-HF/1.0"},
        )
        content = fetch(request, timeout=30, maximum_bytes=MAX_ASSIGNMENT_RESPONSE_BYTES)
        cards = parse_redtag_assignment_cards(content)
        return cards, _source("ok", f"Visualizador REDTAG · {len(cards)} tarjetas asignadas")
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
        return [], _source("unavailable", f"REDTAG asignaciones no disponible: {error}")


def parse_closed_redtags(content: bytes) -> list[dict]:
    """Transforma ``result[14]`` sin conservar las columnas sensibles restantes."""
    payload = json.loads(content.decode("utf-8"))
    if not isinstance(payload, list) or len(payload) <= DETAIL_ROWS_INDEX:
        raise ValueError("Respuesta REDTAG incompleta")
    rows = payload[DETAIL_ROWS_INDEX]
    if not isinstance(rows, list):
        raise ValueError("Detalle REDTAG no válido")

    records = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 37:
            continue
        closed_at = _timestamp(row[1])
        if not closed_at or row[4] != "Div-B" or row[5] != "HVA" or str(row[21]) != "2":
            continue
        technician_id = _text(row[24], 40).upper()
        technician_name = _text(f"{row[35] or ''} {row[36] or ''}", 100)
        records.append(
            {
                "tag_number": _text(row[8], 40),
                "division": "Div-B",
                "department": "HVA",
                "machine": _text(row[6], 40),
                "technician": technician_name or technician_id,
                "technician_id": technician_id,
                "closed_at": closed_at,
                "description": _text(row[23] or row[9], 500),
                "subsystem_code": "",
                "subsystem_path": _text(row[7], 200),
                "sap_order": _text(row[22], 20),
                "sap_notification": _text(row[25], 30),
                "registered_shift": _text(row[3], 8).upper(),
            }
        )
    return sorted(records, key=lambda record: record["closed_at"], reverse=True)


def parse_redtag_assignment_cards(content: bytes) -> list[dict]:
    """Normaliza tarjetas abiertas asignadas, usando encabezados cuando REDTAG los incluye."""
    rows = json.loads(content.decode("utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Tabla REDTAG de asignaciones no válida")
    header_index, columns = _assignment_header_columns(rows)
    data_rows = rows[header_index + 1:] if columns else rows
    cards = []
    for row in data_rows:
        if not isinstance(row, list) or len(row) < 11:
            continue
        if columns:
            created_at = _timestamp(_column_value(row, columns, "created_at"))
            closed_at = _column_value(row, columns, "closed_at")
            machine = _text(_column_value(row, columns, "machine"), 40).upper()
            tag_number = _text(_column_value(row, columns, "tag_number"), 40)
            notification = _text(_column_value(row, columns, "notification"), 30)
            assigned_to = _text(_column_value(row, columns, "assigned_to"), 40).upper()
            description = _text(_column_value(row, columns, "description"), 500)
            status = "Abierto"
        else:
            created_at = _timestamp(row[0])
            closed_at = ""
            machine = _text(row[3], 40).upper()
            tag_number = _text(row[5], 40)
            notification = _text(row[6], 30)
            assigned_to = _text(row[2], 40).upper()
            description = _text(row[7], 500)
            status = _text(row[9], 8)
        if not created_at:
            continue
        if str(closed_at or "").strip():
            continue
        if not columns and status != "1":
            continue
        if not machine.startswith("HF") or not tag_number or not notification or not assigned_to:
            continue
        cards.append(
            {
                "tag_number": tag_number,
                "notification": notification,
                "assigned_to": assigned_to,
                "machine": machine,
                "created_at": created_at,
                "status": status,
                "description": description,
            }
        )
    return sorted(cards, key=lambda card: card["created_at"], reverse=True)


def _assignment_header_columns(rows: list[object]) -> tuple[int, dict[str, int]]:
    """Localiza las columnas estables del exporte de asignaciones REDTAG."""
    required = {
        "created_at": {"creado"},
        "machine": {"maquina"},
        "tag_number": {"etiqueta"},
        "notification": {"aviso"},
        "assigned_to": {"userassigned"},
    }
    optional = {
        "closed_at": {"cerrado"},
        "description": {"descrip", "descripcion"},
    }
    for index, row in enumerate(rows):
        if not isinstance(row, list):
            continue
        names = {_normalized_header(value): position for position, value in enumerate(row)}
        columns = {
            field: next((names[name] for name in aliases if name in names), None)
            for field, aliases in {**required, **optional}.items()
        }
        if all(columns[field] is not None for field in required):
            return index, {field: position for field, position in columns.items() if position is not None}
    return -1, {}


def _column_value(row: list[object], columns: dict[str, int], field: str) -> object:
    """Devuelve una celda de asignación por nombre, sin fallar en filas truncadas."""
    index = columns.get(field)
    return row[index] if index is not None and index < len(row) else ""


def _normalized_header(value: object) -> str:
    """Compara encabezados REDTAG sin depender de mayúsculas, acentos o separadores."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    return re.sub(r"[^a-z0-9]", "", text.encode("ascii", "ignore").decode("ascii").lower())


def _month_window(month: str) -> tuple[datetime, datetime]:
    start_date = date.fromisoformat(f"{month}-01")
    if start_date.month == 12:
        next_month = date(start_date.year + 1, 1, 1)
    else:
        next_month = date(start_date.year, start_date.month + 1, 1)
    return datetime.combine(start_date, time.min), datetime.combine(next_month, time.min)


def _timestamp(value: object) -> str | None:
    try:
        return datetime.fromisoformat(str(value)).isoformat()
    except ValueError:
        return None


def _text(value: object, maximum_length: int) -> str:
    return " ".join(str(value or "").split())[:maximum_length]


def _source(status: str, detail: str) -> dict:
    return {"status": status, "kind": "corporate", "detail": detail}