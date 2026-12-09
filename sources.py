"""Lectura del reporte SAP y reglas de asignación de turnos.

La fuente puede ser una captura HTML local o el reporte corporativo en vivo.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date as calendar_date
from datetime import datetime, time, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from network import fetch
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from subsystems import normalize_hf_machine


REPORT_COLUMNS = (
    "area",
    "equipment",
    "description",
    "detail",
    "sap_order",
    "occurred_at",
    "status",
    "downtime",
)


def _repair_text(value: str) -> str:
    """Normaliza espacios y repara texto UTF-8 interpretado como Latin-1."""
    cleaned = " ".join(value.split())
    if "Ã" not in cleaned and "Â" not in cleaned:
        return cleaned
    try:
        return cleaned.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return cleaned


def _normalize_sap_status(value: object) -> str:
    """Presenta ZM01 como una orden SAP ya notificada."""
    status = str(value or "").strip()
    return "Orden notificada" if status.upper() == "ZM01" else status


def _normalize_sap_equipment(value: object) -> str:
    """Conserva el equipo descriptivo o reduce una ubicación L504-HF### a HF###."""
    return normalize_hf_machine(value) or str(value or "").strip()


class SapReportParser(HTMLParser):
    """Extrae órdenes habilitadas desde la tabla principal del reporte SAP."""

    def __init__(self) -> None:
        """Inicializa el estado necesario para recorrer tabla, filas y celdas."""
        super().__init__()
        self.in_target_table = False
        self.table_depth = 0
        self.in_row = False
        self.in_cell = False
        self.current_cell: list[str] = []
        self.current_row: list[str] = []
        self.current_attributes: dict[str, str] = {}
        self.orders: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Detecta la tabla objetivo e inicia la captura de filas y celdas."""
        attributes = {key: value or "" for key, value in attrs}
        if tag == "table" and attributes.get("id") == "tablaOfensoresDia":
            self.in_target_table = True
            self.table_depth = 1
            return
        if not self.in_target_table:
            return
        if tag == "table":
            self.table_depth += 1
        elif tag == "tr":
            self.in_row = True
            self.current_row = []
            self.current_attributes = attributes
        elif tag in {"td", "th"} and self.in_row:
            self.in_cell = True
            self.current_cell = []
        elif tag == "i" and self.in_cell and attributes.get("title"):
            self.current_cell.append(attributes["title"])

    def handle_data(self, data: str) -> None:
        """Acumula texto únicamente mientras se procesa una celda válida."""
        if self.in_cell:
            self.current_cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        """Finaliza celdas, filas y la tabla respetando tablas anidadas."""
        if not self.in_target_table:
            return
        if tag in {"td", "th"} and self.in_cell:
            self.current_row.append(_repair_text(" ".join(self.current_cell)))
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            self._finish_row()
            self.in_row = False
        elif tag == "table":
            self.table_depth -= 1
            if self.table_depth == 0:
                self.in_target_table = False

    def _finish_row(self) -> None:
        """Convierte una fila habilitada en el diccionario usado por la API."""
        if len(self.current_row) != len(REPORT_COLUMNS) or self.current_row[0] == "Área":
            return
        if self.current_attributes.get("data-b-enabled") != "1":
            return
        order = dict(zip(REPORT_COLUMNS, self.current_row, strict=True))
        order["equipment"] = _normalize_sap_equipment(order["equipment"])
        order["status"] = _normalize_sap_status(order["status"])
        try:
            order["downtime"] = int(order["downtime"])
        except ValueError:
            order["downtime"] = 0
        order["work"] = 0
        order["work_reported"] = False
        order["notification"] = ""
        order["shift_definition"] = ""
        order["gmct"] = ""
        order["technician"] = ""
        self.orders.append(order)


def parse_sap_report(content: str) -> list[dict]:
    """Analiza un documento HTML y devuelve sus órdenes SAP válidas."""
    parser = SapReportParser()
    parser.feed(content)
    return parser.orders


def load_sap_orders(
    date: str, report_directory: Path, report_url: str, force_live: bool = False
) -> tuple[list[dict], dict]:
    """Carga SAP localmente o desde la URL corporativa cuando se solicita actualización en vivo."""
    if not force_live:
        export_orders = load_sap_export(report_directory / "sap_exports", date)
        if export_orders:
            return export_orders, {
                "status": "ok",
                "kind": "sap-export",
                "detail": "Exportación SAP Semáforo local",
            }
        local_report = report_directory / f"reporte_{date}.html"
        if local_report.exists():
            content = local_report.read_text(encoding="utf-8", errors="replace")
            return parse_sap_report(content), {"status": "ok", "kind": "snapshot", "detail": local_report.name}

    url = report_url.format(date=date)
    try:
        request = Request(url, headers={"User-Agent": "Correctivo-HF/1.0"})
        content = fetch(request, timeout=8).decode("utf-8", errors="replace")
        orders = parse_sap_report(content)
        status = "ok" if orders else "unavailable"
        detail = url if orders else "La fuente respondió sin una tabla SAP accesible."
        return orders, {"status": status, "kind": "live", "detail": detail}
    except (HTTPError, URLError, TimeoutError) as error:
        return [], {"status": "unavailable", "kind": "live", "detail": str(error)}


def load_sap_operational_day(
    selected_date: str,
    report_directory: Path,
    report_url: str,
    force_live: bool = False,
    lookback_days: int = 1,
) -> tuple[list[dict], dict]:
    """Carga el día operativo SAP: desde las 23:00 previas hasta las 23:00 seleccionadas."""
    selected_day = calendar_date.fromisoformat(selected_date)
    report_dates = tuple(selected_day - timedelta(days=offset) for offset in range(lookback_days, -1, -1))
    results = [
        load_sap_orders(report_date.isoformat(), report_directory, report_url, force_live=force_live)
        for report_date in report_dates
    ]
    orders = operational_day_orders(
        [order for report_orders, _ in results for order in report_orders],
        selected_date,
        lookback_days=lookback_days,
    )
    sources = [source for _, source in results]
    available_sources = [source for source in sources if source["status"] == "ok"]
    if available_sources:
        source = available_sources[-1].copy()
        source["detail"] = f"Día operativo {report_dates[0].isoformat()} 23:00 a {selected_date} 23:00."
        return orders, source
    return [], sources[-1]


def _order_identity(order: dict) -> tuple[str, str]:
    """Normaliza la clave de deduplicación para órdenes repetidas entre días o fuentes."""
    notification = str(order.get("notification") or "").strip()
    sap_order = str(order.get("sap_order") or "").strip()
    if notification:
        canonical = notification.lstrip("0") if notification.isdigit() else notification
        return ("notification", canonical)
    if sap_order:
        canonical = sap_order.lstrip("0") if sap_order.isdigit() else sap_order
        return ("sap_order", canonical)
    return ("occurred_at", str(order.get("occurred_at") or "").strip())


def operational_day_orders(orders: list[dict], selected_date: str, lookback_days: int = 1) -> list[dict]:
    """Conserva únicamente las órdenes dentro del intervalo operativo SAP y evita duplicados."""
    if lookback_days < 1:
        raise ValueError("lookback_days debe ser al menos 1.")
    end = datetime.combine(calendar_date.fromisoformat(selected_date), time(23, 0))
    start = end - timedelta(days=lookback_days)
    filtered_orders = []
    seen: set[tuple[str, str]] = set()
    for order in orders:
        try:
            occurred_at = datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M")
        except ValueError:
            continue
        if not (start <= occurred_at < end):
            continue
        identity = _order_identity(order)
        if identity in seen:
            continue
        seen.add(identity)
        filtered_orders.append(order)
    return sorted(filtered_orders, key=lambda order: datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M"))


def load_sap_export(
    export_directory: Path, selected_date: str, filename_pattern: str = "semaforo_*.xlsx"
) -> list[dict]:
    """Consolida exportes Semáforo de una fecha, priorizando el más reciente."""
    if not export_directory.exists():
        return []
    orders_by_key = {}
    for workbook_path in sorted(export_directory.glob(filename_pattern), key=lambda path: path.stat().st_mtime):
        try:
            orders = _parse_sap_export(workbook_path, selected_date)
        except (InvalidFileException, OSError, ValueError):
            continue
        for order in orders:
            orders_by_key[(order["sap_order"], order["occurred_at"])] = order
    return sorted(
        orders_by_key.values(),
        key=lambda order: datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M"),
    )


def _parse_sap_export(workbook_path: Path, selected_date: str) -> list[dict]:
    """Convierte las columnas operativas del XLSX de Semáforo a órdenes SAP."""
    colors_by_order = _load_sap_export_colors(workbook_path)
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        worksheet = workbook.active
        rows = worksheet.iter_rows(values_only=True)
        headings = next(rows, None)
        if not headings:
            return []
        columns = {_heading(value): index for index, value in enumerate(headings) if value is not None}
        field_columns = {
            "date": _first_column(columns, "fecha de aviso"),
            "time": _first_column(columns, "hora", "hora del aviso"),
            "notification": _first_column(columns, "aviso"),
            "shift_definition": _first_column(columns, "definicion de turno", "turno"),
            "order": _first_column(columns, "orden"),
            "description": _first_column(columns, "descripcion de notificacion"),
            "equipment": _first_column(columns, "ubic.tecn.", "ubicacion tecnica"),
            "author": _first_column(columns, "autor aviso", "autor del aviso"),
            "status": _first_column(columns, "tipo orden"),
            "work": _first_column(columns, "trabajo"),
            "gmct": _first_column(columns, "pstotbjo", "puesto de trabajo"),
        }
        required_fields = ("date", "time", "notification", "order", "description", "equipment", "author", "status", "work", "gmct")
        if any(field_columns[name] is None for name in required_fields):
            return []
        orders = []
        for row in rows:
            occurred_at = _export_timestamp(row[field_columns["date"]], row[field_columns["time"]])
            if not occurred_at or (selected_date and occurred_at[:10] != selected_date):
                continue
            equipment = _normalize_sap_equipment(_cell_at(row, field_columns["equipment"]))
            if "HF" not in equipment.upper():
                continue
            orders.append(
                {
                    "area": "TBM",
                    "equipment": equipment,
                    "description": _cell_at(row, field_columns["description"]),
                    "detail": _cell_at(row, field_columns["author"]),
                    "notification": _cell_at(row, field_columns["notification"]),
                    "shift_definition": _cell_at(row, field_columns["shift_definition"]),
                    "sap_order": _cell_at(row, field_columns["order"]),
                    "occurred_at": datetime.fromisoformat(occurred_at).strftime("%d/%m/%Y %H:%M"),
                    "status": _normalize_sap_status(_cell_at(row, field_columns["status"])),
                    "downtime": 0,
                    "work": _number(_cell_at(row, field_columns["work"])),
                    "traffic_light_color": colors_by_order.get((
                        _cell_at(row, field_columns["notification"]),
                        _cell_at(row, field_columns["order"]),
                    ), 0),
                    "gmct": _cell_at(row, field_columns["gmct"]),
                    "technician": _first_cell(
                        row,
                        columns,
                        "tecnico imputado",
                        "nombre tecnico",
                        "tecnico",
                        "nombre empleado",
                        "nombre de empleado",
                        "responsable",
                    ),
                }
            )
        return orders
    finally:
        workbook.close()


def _load_sap_export_colors(workbook_path: Path) -> dict[tuple[str, str], int]:
    """Lee el color Semáforo guardado junto al Excel por la automatización SAP."""
    color_path = workbook_path.with_suffix(".colors.tsv")
    if not color_path.exists():
        return {}
    colors = {}
    for line in color_path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
        notification, separator, remainder = line.partition("\t")
        order, separator, color = remainder.partition("\t") if separator else ("", "", "")
        try:
            colors[(notification.strip(), order.strip())] = int(color.strip())
        except ValueError:
            continue
    return colors


def _heading(value: object) -> str:
    """Normaliza encabezados Excel para soportar tildes y mayúsculas."""
    text = unicodedata.normalize("NFD", str(value)).encode("ascii", "ignore").decode("ascii")
    return " ".join(text.lower().split())


def _first_column(columns: dict[str, int], *headings: str) -> int | None:
    """Encuentra la primera variante disponible de un encabezado SAP."""
    return next((columns[heading] for heading in headings if heading in columns), None)


def _cell_at(row: tuple[object, ...], index: int | None) -> str:
    """Devuelve una celda por índice, tolerando filas incompletas."""
    return "" if index is None or index >= len(row) or row[index] is None else str(row[index]).strip()


def _cell(row: tuple[object, ...], columns: dict[str, int], heading: str) -> str:
    """Devuelve una celda como texto limpio si la columna existe."""
    index = columns.get(heading)
    return "" if index is None or index >= len(row) or row[index] is None else str(row[index]).strip()


def _first_cell(row: tuple[object, ...], columns: dict[str, int], *headings: str) -> str:
    """Devuelve la primera columna disponible para un mismo dato SAP."""
    return next((value for heading in headings if (value := _cell(row, columns, heading))), "")


def _export_timestamp(date_value: object, time_value: object) -> str | None:
    """Une fecha y hora de Excel en una marca ISO válida."""
    if isinstance(date_value, datetime):
        day = date_value.date()
    elif isinstance(date_value, calendar_date):
        day = date_value
    else:
        raw_date = str(date_value).strip()
        day = next((
            datetime.strptime(raw_date, pattern).date()
            for pattern in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d")
            if _matches_date(raw_date, pattern)
        ), None)
    if not day:
        return None
    if isinstance(time_value, datetime):
        clock = time_value.time()
    elif isinstance(time_value, time):
        clock = time_value
    else:
        raw_time = str(time_value).strip()
        try:
            clock = time.fromisoformat(raw_time)
        except ValueError:
            return None
    return datetime.combine(day, clock).isoformat(timespec="minutes")


def _matches_date(value: str, pattern: str) -> bool:
    """Indica si un texto se ajusta a un formato de fecha sin propagar errores."""
    try:
        datetime.strptime(value, pattern)
        return True
    except ValueError:
        return False


def _number(value: str) -> float:
    """Convierte una magnitud SAP a número sin interrumpir la carga."""
    try:
        return round(float(value.replace(",", ".")), 2)
    except ValueError:
        return 0.0


def shift_for_timestamp(timestamp: str, shifts: list[dict]) -> str | None:
    """Busca el turno REDTAG configurable que contiene una fecha y hora ISO."""
    try:
        event_time = datetime.fromisoformat(timestamp).time()
    except ValueError:
        return None
    for shift in shifts:
        if not shift["enabled"]:
            continue
        start = time.fromisoformat(shift["start_time"])
        end = time.fromisoformat(shift["end_time"])
        if start < end and start <= event_time < end:
            return shift["name"]
        if start > end and (event_time >= start or event_time < end):
            return shift["name"]
    return None


def sap_shift_for_timestamp(timestamp: str) -> str | None:
    """Asigna los turnos SAP fijos Noche, Mañana o Tarde a una hora ISO."""
    try:
        event_time = datetime.fromisoformat(timestamp).time()
    except ValueError:
        return None
    if time(7, 0) <= event_time < time(15, 0):
        return "Mañana"
    if time(15, 0) <= event_time < time(23, 0):
        return "Tarde"
    return "Noche"


def extract_sap_author(detail: str) -> str:
    """Extrae el ID corporativo o conserva el autor visible de Semáforo."""
    author = " ".join(detail.split())
    match = re.search(r"\(([A-Z]{2,8}\d{3,8})\)", author, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    return author if author and len(author) <= 100 else "No identificado"