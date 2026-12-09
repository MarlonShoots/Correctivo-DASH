"""Lectura del daño estructurado de avisos SAP para indicadores de parada."""

from __future__ import annotations

import math
import unicodedata
from datetime import datetime


def _defect_category(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").strip().upper())
    text = "".join(character for character in text if not unicodedata.combining(character))
    if text in {"ELECTRIC", "ELECTRICAL", "ELECTRICO", "ELECTRICA"}:
        return "electrical"
    if text in {"MECHANICAL", "MECHANIC", "MECANICO", "MECANICA"}:
        return "mechanical"
    return "unknown"


def parse_notification_text(response: dict) -> str | None:
    """Extrae el texto largo del encabezado del aviso, o None si SAP no lo entregó."""
    lines = response.get("NOTLONGTXT")
    if not isinstance(lines, list):
        return None
    return "\n".join(
        str(line.get("TEXT_LINE") or "").rstrip()
        for line in lines
        if isinstance(line, dict) and line.get("OBJTYPE") == "QMEL"
    ).strip()


def _malfunction_timestamp(header: dict, date_field: str, time_field: str) -> str | None:
    date_value = str(header.get(date_field) or "").replace("-", "").strip()
    time_value = str(header.get(time_field) or "").replace(":", "").strip()
    if len(date_value) != 8 or len(time_value) != 6 or not (date_value + time_value).isdigit():
        return None
    try:
        return datetime.strptime(date_value + time_value, "%Y%m%d%H%M%S").isoformat()
    except ValueError:
        return None


def parse_damage_detail(notification: str, response: dict) -> dict:
    """Convierte un resultado BAPI en parada, minutos, equipo y defecto verificables."""
    if not notification.isdigit() or len(notification) > 12:
        raise ValueError("El número de aviso SAP no es válido.")
    if any(item.get("TYPE") in {"A", "E"} for item in response.get("RETURN", [])):
        raise ValueError("SAP no entregó el detalle del aviso.")
    header = response.get("NOTIFHEADER_EXPORT")
    if not isinstance(header, dict) or "BREAKDOWN" not in header or "DOWNTIME" not in header:
        raise ValueError("El detalle SAP no contiene los campos de parada.")
    seconds = float(header["DOWNTIME"])
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("La duración SAP no es válida.")
    categories = {
        _defect_category(item.get("TXT_OBJPTCD") or item.get("TXT_PROBCD"))
        for item in response.get("NOTITEM", [])
        if not item.get("DELETE_FLAG")
    }
    defect = next(iter(categories)) if len(categories) == 1 else "unknown"
    return {
        "notification_key": notification.lstrip("0") or "0",
        "equipment": str(header.get("EQUIPMENT") or "").strip(),
        "stop_confirmed": int(str(header["BREAKDOWN"]).strip().upper() == "X"),
        "minutes": seconds / 60,
        "defect_type": defect,
        "malfunction_start": _malfunction_timestamp(header, "STRMLFNDATE", "STRMLFNTIME"),
        "malfunction_end": _malfunction_timestamp(header, "ENDMLFNDATE", "ENDMLFNTIME"),
        "interval_checked": 1,
    }