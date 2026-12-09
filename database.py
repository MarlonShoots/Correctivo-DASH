"""Persistencia SQLite para turnos, técnicos, REDTAG y administración.

Todas las consultas reciben explícitamente la ruta de la base para que la capa
pueda reutilizarse con una base temporal durante las pruebas.
"""

import json
import re
import sqlite3
import unicodedata
from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from subsystems import normalize_hf_machine
ROOT = Path(__file__).parent
OPERATIONAL_SCHEDULE_WORKBOOK = ROOT / "2026 - Sistema Operativo 6x2 v03 (1).xlsx"
EXCEL_SCHEDULE_SOURCE = "Excel Sistema Operativo 6x2 v03"
LEGACY_PDF_SCHEDULE_SOURCE = "PDF Sistema Operativo 6x2 v03"
UPLOADED_EXCEL_SCHEDULE_SOURCE = "Excel calendario cargado"

SAP_DAMAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS sap_damage_details (
    notification_key TEXT PRIMARY KEY,
    equipment TEXT NOT NULL,
    stop_confirmed INTEGER NOT NULL CHECK (stop_confirmed IN (0, 1)),
    minutes REAL NOT NULL CHECK (minutes >= 0),
    defect_type TEXT NOT NULL CHECK (defect_type IN ('electrical', 'mechanical', 'unknown')),
    malfunction_start TEXT,
    malfunction_end TEXT,
    interval_checked INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sap_damage_order_links (
    order_id INTEGER PRIMARY KEY,
    sap_order TEXT NOT NULL,
    notification_key TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sap_notification_texts (
    notification_key TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# Esquema mínimo que initialize() crea de forma idempotente al arrancar.
SCHEMA = """
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    color TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
);

CREATE TABLE IF NOT EXISTS closed_redtags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_number TEXT NOT NULL UNIQUE,
    division TEXT NOT NULL,
    department TEXT NOT NULL,
    machine TEXT NOT NULL,
    technician TEXT NOT NULL,
    closed_at TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    subsystem_code TEXT,
    subsystem_path TEXT,
    sap_order TEXT NOT NULL DEFAULT '',
    sap_notification TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS redtag_assignment_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag_number TEXT NOT NULL,
    notification TEXT NOT NULL,
    assigned_to TEXT NOT NULL,
    machine TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    UNIQUE(tag_number, notification)
);

CREATE TABLE IF NOT EXISTS redtag_directory_users (
    user_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    resolved_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS technicians (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    shift_name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    FOREIGN KEY (shift_name) REFERENCES shifts(name)
);

CREATE TABLE IF NOT EXISTS sap_user_names (
    user_id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sap_author_directory_cache (
    user_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    checked_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sap_user_aliases (
    alias TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES sap_user_names(user_id)
);

CREATE TABLE IF NOT EXISTS administrators (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dashboard_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sap_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sap_order TEXT NOT NULL,
    area TEXT NOT NULL,
    equipment TEXT NOT NULL,
    description TEXT NOT NULL,
    detail TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    status TEXT NOT NULL,
    downtime INTEGER NOT NULL,
    work REAL NOT NULL DEFAULT 0,
    work_reported INTEGER NOT NULL DEFAULT 1,
        notification TEXT NOT NULL DEFAULT '',
        shift_definition TEXT NOT NULL DEFAULT '',
    traffic_light_color INTEGER NOT NULL DEFAULT 0,
    circumstance TEXT NOT NULL DEFAULT '',
    gmct TEXT NOT NULL DEFAULT '',
    technician TEXT NOT NULL DEFAULT '',
    notification_key TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT 'legacy',
    UNIQUE(sap_order, occurred_at)
);

CREATE TABLE IF NOT EXISTS pm_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sap_order TEXT NOT NULL,
    notification TEXT NOT NULL,
    selected_date TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    machine TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    observation TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    work_center TEXT NOT NULL DEFAULT '',
    cost_center TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pendiente',
    notification_type TEXT NOT NULL DEFAULT 'N2',
    order_type TEXT NOT NULL DEFAULT 'ZM03',
    source_kind TEXT NOT NULL DEFAULT 'rfc',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(sap_order, notification, selected_date)
);

CREATE TABLE IF NOT EXISTS sap_open_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sap_order TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    detail TEXT NOT NULL,
    UNIQUE(sap_order, occurred_at)
);

CREATE TABLE IF NOT EXISTS sap_open_order_exports (
    selected_month TEXT PRIMARY KEY,
    imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sap_history_months (
    selected_month TEXT PRIMARY KEY,
    imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sap_backup_runs (
    selected_date TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('ok', 'failed')),
    order_count INTEGER NOT NULL DEFAULT 0,
    source_kind TEXT NOT NULL,
    source_detail TEXT NOT NULL,
    started_at TEXT,
    synced_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sap_data_version (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL
);
INSERT OR IGNORE INTO sap_data_version (id, version) VALUES (1, 0);

CREATE TABLE IF NOT EXISTS oee_breakdown_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    selected_date TEXT NOT NULL,
    selected_month TEXT NOT NULL,
    period_key TEXT NOT NULL,
    percent REAL NOT NULL,
    minutes REAL NOT NULL,
    frequency INTEGER NOT NULL,
    total_product_count INTEGER NOT NULL DEFAULT 0,
    top_reasons_json TEXT NOT NULL DEFAULT '[]',
    period_error TEXT,
    source_status TEXT NOT NULL,
    source_detail TEXT NOT NULL,
    target_percent REAL,
    target_status TEXT NOT NULL,
    target_detail TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(selected_date, selected_month, period_key)
);

CREATE TABLE IF NOT EXISTS aps_breakdown_range_cache (
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    percent REAL NOT NULL,
    minutes REAL NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (start_date, end_date)
);

CREATE TABLE IF NOT EXISTS oee_month_closures (
    selected_month TEXT PRIMARY KEY,
    closed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS hyperdrive_cache (
    snapshot_key TEXT PRIMARY KEY,
    rows_json TEXT NOT NULL,
    source_status TEXT NOT NULL,
    source_detail TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS torque_cache (
    snapshot_key TEXT PRIMARY KEY,
    rows_json TEXT NOT NULL,
    source_status TEXT NOT NULL,
    source_detail TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS operational_shift_schedule (
    schedule_date TEXT NOT NULL,
    sap_shift TEXT NOT NULL CHECK (sap_shift IN ('Noche', 'Mañana', 'Tarde')),
    shift_name TEXT NOT NULL CHECK (shift_name IN ('A', 'B', 'C', 'D')),
    free_shift TEXT NOT NULL DEFAULT '' CHECK (free_shift IN ('', 'A', 'B', 'C', 'D')),
    source TEXT NOT NULL,
    PRIMARY KEY (schedule_date, sap_shift)
);

CREATE INDEX IF NOT EXISTS idx_sap_orders_occurred_at ON sap_orders(occurred_at);
CREATE INDEX IF NOT EXISTS idx_pm_orders_date_machine ON pm_orders(selected_date, machine);
CREATE INDEX IF NOT EXISTS idx_sap_backup_runs_synced_at ON sap_backup_runs(synced_at);
CREATE INDEX IF NOT EXISTS idx_sap_open_orders_occurred_at ON sap_open_orders(occurred_at);
CREATE INDEX IF NOT EXISTS idx_oee_breakdown_cache_lookup ON oee_breakdown_cache(selected_date, selected_month);
CREATE INDEX IF NOT EXISTS idx_operational_shift_schedule_date ON operational_shift_schedule(schedule_date);
""" + SAP_DAMAGE_SCHEMA

DEFAULT_SHIFTS = (
    ("A", "00:00", "06:00", "#2563eb"),
    ("B", "06:00", "12:00", "#0f766e"),
    ("C", "12:00", "18:00", "#d97706"),
    ("D", "18:00", "00:00", "#be123c"),
    ("PM", "00:00", "00:01", "#475569"),
)

DEFAULT_TECHNICIANS = (
    ("AC16729", "Deny Diaz", "A"),
    ("AC13447", "Ricardo Alarcon", "A"),
    ("AC32566", "Andres Mora", "A"),
    ("AC75751", "Sebastian Vera", "A"),
    ("AC01397", "Darwin Sanchez", "B"),
    ("AC13515", "Alexis Fernandez", "B"),
    ("AC71055", "Felipe Alarcon", "B"),
    ("AC83429", "Matias Ossa", "B"),
    ("AC17042", "Jonathan Castro", "C"),
    ("AA68759", "Rodrigo Vergara", "C"),
    ("AC28340", "Jose Sanchez", "C"),
    ("AC63423", "Angel Villaroel", "C"),
    ("AC13720", "Jorge Mella", "D"),
    ("AC43025", "Luis Lopez", "D"),
    ("AC17156", "Rodrigo Martinez", "D"),
    ("AC81800", "Rodrigo Vasquez", "D"),
    ("AA01171", "Carlos Torres", "PM"),
    ("AA06598", "Cristian Fajardo", "PM"),
    ("AC14790", "Miguel Palacios", "PM"),
    ("AC44144", "Manuel Acuña", "PM"),
    ("AC93439", "Abiel Espinoza", "PM"),
    ("AC98979", "Fabian Cumsille", "PM"),
)

DEFAULT_SAP_USER_NAMES = (
    ("AC98979", "Fabian Cumsille"),
    ("AC38797", "Joaquin Martinez"),
)

PM_OWNER_USER_ID_PATTERN = re.compile(r"^(?:AC|AA)\d{4,8}$", re.IGNORECASE)

MAINTENANCE_ROSTER_PATH = Path(__file__).parent / "integrantes mantenimeinto construccion 1.xlsx"

LEGACY_TECHNICIAN_IDS = dict(
    zip(
        (
            "DENY.DIAZ",
            "RICARDO.ALARCON",
            "ANDRES.MORA",
            "SEBASTIAN.VERA",
            "DARWIN.SANCHEZ",
            "ALEXIS.FERNANDEZ",
            "FELIPE.ALARCON",
            "MATIAS.OSSA",
            "JONATHAN.CASTRO",
            "RODRIGO.VERGARA",
            "JOSE.SANCHEZ",
            "ANGEL.VILLAROEL",
            "JORGE.MELLA",
            "LUIS.LOPEZ",
            "RODRIGO.MARTINEZ",
            "RODRIGO.VASQUEZ",
        ),
        (employee_id for employee_id, _, _ in DEFAULT_TECHNICIANS[:16]),
        strict=True,
    )
)


def connect(database_path: str | Path) -> sqlite3.Connection:
    """Abre SQLite con filas accesibles por nombre y claves foráneas activas."""
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(database_path: str | Path) -> None:
    """Crea, migra y carga los turnos y técnicos iniciales de la aplicación."""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as connection:
        connection.executescript(SCHEMA)
        _migrate_sap_damage_intervals(connection)
        existing_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(closed_redtags)").fetchall()
        }
        if "subsystem_code" not in existing_columns:
            connection.execute("ALTER TABLE closed_redtags ADD COLUMN subsystem_code TEXT")
        if "subsystem_path" not in existing_columns:
            connection.execute("ALTER TABLE closed_redtags ADD COLUMN subsystem_path TEXT")
        if "sap_order" not in existing_columns:
            connection.execute("ALTER TABLE closed_redtags ADD COLUMN sap_order TEXT NOT NULL DEFAULT ''")
        if "sap_notification" not in existing_columns:
            connection.execute("ALTER TABLE closed_redtags ADD COLUMN sap_notification TEXT NOT NULL DEFAULT ''")
        sap_order_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(sap_orders)").fetchall()
        }
        if "work" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN work REAL NOT NULL DEFAULT 0")
        if "notification" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN notification TEXT NOT NULL DEFAULT ''")
        if "shift_definition" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN shift_definition TEXT NOT NULL DEFAULT ''")
        if "traffic_light_color" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN traffic_light_color INTEGER NOT NULL DEFAULT 0")
        if "circumstance" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN circumstance TEXT NOT NULL DEFAULT ''")
        if "gmct" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN gmct TEXT NOT NULL DEFAULT ''")
        if "technician" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN technician TEXT NOT NULL DEFAULT ''")
        if "notification_key" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN notification_key TEXT NOT NULL DEFAULT ''")
        if "source_kind" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'legacy'")
        if "work_reported" not in sap_order_columns:
            connection.execute("ALTER TABLE sap_orders ADD COLUMN work_reported INTEGER NOT NULL DEFAULT 1")
            connection.execute(
                "UPDATE sap_orders SET work_reported = 0 WHERE source_kind = 'web' AND work = 0"
            )
        backup_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(sap_backup_runs)").fetchall()
        }
        if "started_at" not in backup_columns:
            connection.execute("ALTER TABLE sap_backup_runs ADD COLUMN started_at TEXT")
        pm_order_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(pm_orders)").fetchall()
        }
        if "work_center" not in pm_order_columns:
            connection.execute("ALTER TABLE pm_orders ADD COLUMN work_center TEXT NOT NULL DEFAULT ''")
        if "cost_center" not in pm_order_columns:
            connection.execute("ALTER TABLE pm_orders ADD COLUMN cost_center TEXT NOT NULL DEFAULT ''")
        if "created_date" not in pm_order_columns:
            connection.execute("ALTER TABLE pm_orders ADD COLUMN created_date TEXT NOT NULL DEFAULT ''")
        if "checked_at" not in pm_order_columns:
            connection.execute("ALTER TABLE pm_orders ADD COLUMN checked_at TEXT NOT NULL DEFAULT ''")
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_pm_order_number ON pm_orders(sap_order)")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS pm_sync_state (name TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        _migrate_sap_order_identity(connection)
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sap_orders_notification_key "
            "ON sap_orders(notification_key) WHERE notification_key <> ''"
        )
        schedule_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(operational_shift_schedule)").fetchall()
        }
        if "free_shift" not in schedule_columns:
            connection.execute(
                "ALTER TABLE operational_shift_schedule ADD COLUMN free_shift TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            """
            UPDATE sap_orders
            SET traffic_light_color = 2
            WHERE lower(status) LIKE '%orden notificada%'
            """
        )
        _normalize_sap_order_display_fields(connection)
        # INSERT OR IGNORE conserva cualquier horario que ya haya sido editado.
        connection.executemany(
            """
            INSERT OR IGNORE INTO shifts (name, start_time, end_time, color)
            VALUES (?, ?, ?, ?)
            """,
            DEFAULT_SHIFTS,
        )
        _seed_operational_schedule_2026(connection)
        for legacy_id, employee_id in LEGACY_TECHNICIAN_IDS.items():
            # Migra los antiguos alias nombre.apellido a los IDs SAP actuales.
            connection.execute(
                "UPDATE closed_redtags SET technician = ? WHERE UPPER(technician) = ?",
                (employee_id, legacy_id),
            )
            existing = connection.execute(
                "SELECT 1 FROM technicians WHERE employee_id = ?", (employee_id,)
            ).fetchone()
            if existing:
                connection.execute("DELETE FROM technicians WHERE employee_id = ?", (legacy_id,))
            else:
                connection.execute(
                    "UPDATE technicians SET employee_id = ? WHERE employee_id = ?",
                    (employee_id, legacy_id),
                )
        connection.executemany(
            """
            INSERT OR IGNORE INTO technicians (employee_id, name, shift_name)
            VALUES (?, ?, ?)
            """,
            DEFAULT_TECHNICIANS,
        )
        connection.executemany(
            """
            INSERT INTO sap_user_names (user_id, name)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET name = excluded.name
            """,
            DEFAULT_SAP_USER_NAMES,
        )
        connection.execute(
            "INSERT OR IGNORE INTO dashboard_settings (setting_key, setting_value) VALUES (?, ?)",
            ("breakdown_target_percent", "3.18"),
        )
        _save_maintenance_roster(connection)


def _seed_operational_schedule_2026(connection: sqlite3.Connection) -> None:
    """Carga los tres turnos y el equipo libre desde el calendario oficial 6x2."""
    existing_schedule = connection.execute(
        "SELECT 1 FROM operational_shift_schedule WHERE schedule_date LIKE '2026-%' LIMIT 1"
    ).fetchone()
    if existing_schedule:
        return
    rows = _read_operational_schedule_workbook()
    connection.executemany(
        """
        INSERT INTO operational_shift_schedule (schedule_date, sap_shift, shift_name, free_shift, source)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(schedule_date, sap_shift) DO UPDATE SET
            shift_name = excluded.shift_name,
            free_shift = excluded.free_shift,
            source = excluded.source
        WHERE operational_shift_schedule.source IN (?, ?)
        """,
        ((*row, EXCEL_SCHEDULE_SOURCE, EXCEL_SCHEDULE_SOURCE, LEGACY_PDF_SCHEDULE_SOURCE) for row in rows),
    )
    connection.executemany(
        """
        INSERT INTO operational_shift_schedule (schedule_date, sap_shift, shift_name, free_shift, source)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(schedule_date, sap_shift) DO UPDATE SET
            shift_name = excluded.shift_name,
            free_shift = excluded.free_shift,
            source = excluded.source
        """,
        (
            ("2026-08-07", "Noche", "D", "B", "Calendario operativo confirmado"),
            ("2026-08-07", "Mañana", "A", "B", "Calendario operativo confirmado"),
            ("2026-08-07", "Tarde", "C", "B", "Calendario operativo confirmado"),
        ),
    )


def _read_operational_schedule_workbook() -> list[tuple[str, str, str, str]]:
    """Lee los turnos por fecha desde las celdas del calendario oficial 6x2."""
    if not OPERATIONAL_SCHEDULE_WORKBOOK.exists():
        raise FileNotFoundError(f"No existe el calendario operativo: {OPERATIONAL_SCHEDULE_WORKBOOK.name}")
    month_numbers = {
        "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4, "MAYO": 5, "JUNIO": 6,
        "JULIO": 7, "AGOSTO": 8, "SEPTIEMBRE": 9, "OCTUBRE": 10, "NOVIEMBRE": 11, "DICIEMBRE": 12,
    }
    workbook = load_workbook(OPERATIONAL_SCHEDULE_WORKBOOK, read_only=True, data_only=True)
    try:
        _, rows = _parse_operational_schedule_worksheet(workbook.active, month_numbers)
    finally:
        workbook.close()
    if not rows:
        raise ValueError("El Excel de calendario no contiene turnos válidos.")
    return rows


def import_operational_schedule_workbook(database_path: str | Path, content: bytes) -> dict:
    """Valida e importa un calendario 6x2 Excel sin reemplazar confirmaciones manuales."""
    month_numbers = {
        "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4, "MAYO": 5, "JUNIO": 6,
        "JULIO": 7, "AGOSTO": 8, "SEPTIEMBRE": 9, "OCTUBRE": 10, "NOVIEMBRE": 11, "DICIEMBRE": 12,
    }
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError) as error:
        raise ValueError("El archivo no es un Excel válido.") from error
    try:
        year, rows = _parse_operational_schedule_worksheet(workbook.active, month_numbers)
    finally:
        workbook.close()
    source = f"{UPLOADED_EXCEL_SCHEDULE_SOURCE} {year}"
    with connect(database_path) as connection:
        connection.execute(
            """
            DELETE FROM operational_shift_schedule
            WHERE substr(schedule_date, 1, 4) = ?
              AND (source = ? OR source = ? OR source LIKE ?)
            """,
            (str(year), EXCEL_SCHEDULE_SOURCE, LEGACY_PDF_SCHEDULE_SOURCE, f"{UPLOADED_EXCEL_SCHEDULE_SOURCE} %"),
        )
        connection.executemany(
            """
            INSERT INTO operational_shift_schedule (schedule_date, sap_shift, shift_name, free_shift, source)
            VALUES (?, ?, ?, ?, ?)
            """,
            ((*row, source) for row in rows),
        )
    return {"year": year, "days": len(rows) // 3}


def _parse_operational_schedule_worksheet(worksheet, month_numbers: dict[str, int]) -> tuple[int, list[tuple[str, str, str, str]]]:
    """Convierte la hoja de calendario con cuatro filas de turnos en registros diarios."""
    years = {
        value for row in worksheet.iter_rows(values_only=True) for value in row
        if isinstance(value, int) and 2000 <= value <= 2100
    }
    if len(years) != 1:
        raise ValueError("El Excel debe contener un único año de calendario.")
    year = years.pop()
    rows = []
    for row_index in range(1, worksheet.max_row + 1):
        month_starts = [
            (column_index, month)
            for column_index in range(1, worksheet.max_column + 1)
            if (month := month_numbers.get(str(worksheet.cell(row_index, column_index).value or "").strip().upper()))
        ]
        for month_index, (start_column, month) in enumerate(month_starts):
            end_column = month_starts[month_index + 1][0] if month_index + 1 < len(month_starts) else worksheet.max_column + 1
            for current_column in range(start_column, end_column):
                day = worksheet.cell(row_index + 2, current_column).value
                if not isinstance(day, int):
                    continue
                try:
                    schedule_day = date(year, month, day)
                except ValueError:
                    continue
                scheduled = tuple(
                    str(worksheet.cell(row_index + offset, current_column).value or "").strip().upper()
                    for offset in (3, 4, 5, 6)
                )
                if set(scheduled) != {"A", "B", "C", "D"}:
                    continue
                rows.extend(
                    (schedule_day.isoformat(), sap_shift, shift_name, scheduled[3])
                    for sap_shift, shift_name in zip(("Noche", "Mañana", "Tarde"), scheduled[:3], strict=True)
                )
    if not rows:
        raise ValueError("El Excel no contiene fechas con tres turnos y un equipo libre válidos.")
    return year, rows


def list_operational_turns_for_aps_dates(
    database_path: str | Path, start_date: str, end_date: str
) -> dict[str, dict[str, str]]:
    """Resuelve el turno 6x2 según la fecha en que termina cada turno."""
    start = date.fromisoformat(start_date)
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT schedule_date, sap_shift, shift_name
            FROM operational_shift_schedule
            WHERE schedule_date BETWEEN ? AND ?
            """,
            (start.isoformat(), end_date),
        ).fetchall()
    schedule = {
        (row["schedule_date"], row["sap_shift"]): row["shift_name"]
        for row in rows
    }
    resolved = {}
    current = date.fromisoformat(start_date)
    final = date.fromisoformat(end_date)
    while current <= final:
        resolved[current.isoformat()] = {
            "Noche": schedule.get((current.isoformat(), "Noche"), "Sin asignar"),
            "Mañana": schedule.get((current.isoformat(), "Mañana"), "Sin asignar"),
            "Tarde": schedule.get((current.isoformat(), "Tarde"), "Sin asignar"),
        }
        current += timedelta(days=1)
    return resolved


def list_shifts(database_path: str | Path) -> list[dict]:
    """Lista los turnos REDTAG ordenados por nombre."""
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT id, name, start_time, end_time, color, enabled FROM shifts ORDER BY name"
        ).fetchall()
    return [dict(row) for row in rows]


def save_shift(database_path: str | Path, shift: dict) -> dict:
    """Inserta un turno o actualiza sus datos si el nombre ya existe."""
    with connect(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO shifts (name, start_time, end_time, color, enabled)
            VALUES (:name, :start_time, :end_time, :color, :enabled)
            ON CONFLICT(name) DO UPDATE SET
                start_time = excluded.start_time,
                end_time = excluded.end_time,
                color = excluded.color,
                enabled = excluded.enabled
            RETURNING id, name, start_time, end_time, color, enabled
            """,
            shift,
        )
        return dict(cursor.fetchone())


def get_breakdown_target_percent(database_path: str | Path) -> float:
    """Devuelve la meta APS configurable de Breakdown en porcentaje."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT setting_value FROM dashboard_settings WHERE setting_key = ?",
            ("breakdown_target_percent",),
        ).fetchone()
    return float(row["setting_value"]) if row else 3.18


def save_breakdown_target_percent(database_path: str | Path, target_percent: float) -> float:
    """Actualiza la meta APS de Breakdown y devuelve el valor guardado."""
    with connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO dashboard_settings (setting_key, setting_value)
            VALUES (?, ?)
            ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value
            """,
            ("breakdown_target_percent", str(target_percent)),
        )
    return target_percent


def list_technicians(database_path: str | Path) -> list[dict]:
    """Lista técnicos ordenados por turno y nombre."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT id, employee_id, name, shift_name, enabled
            FROM technicians
            ORDER BY shift_name, name
            """
        ).fetchall()
    return [dict(row) for row in rows]


def list_sap_user_names(database_path: str | Path) -> dict[str, str]:
    """Devuelve el catálogo local de IDs SAP y nombres corporativos."""
    with connect(database_path) as connection:
        rows = connection.execute("SELECT user_id, name FROM sap_user_names ORDER BY user_id").fetchall()
    return {row["user_id"].upper(): row["name"] for row in rows}


def list_sap_author_directory_names(database_path: str | Path) -> dict[str, str]:
    """Devuelve nombres de autores verificados en el directorio corporativo."""
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT user_id, name FROM sap_author_directory_cache WHERE name <> ''"
        ).fetchall()
    return {row["user_id"].upper(): row["name"] for row in rows}


def _save_maintenance_roster(connection: sqlite3.Connection) -> None:
    """Importa integrantes y turnos desde la nómina local de mantenimiento."""
    if not MAINTENANCE_ROSTER_PATH.is_file():
        return
    try:
        workbook = load_workbook(MAINTENANCE_ROSTER_PATH, read_only=True, data_only=True)
    except OSError:
        return
    try:
        rows = workbook["LISTADO"].iter_rows(values_only=True)
        headings = next(rows, ())
        columns = {_author_key(value): index for index, value in enumerate(headings) if value}
        name_index = columns.get("NOMBRE")
        shift_index = columns.get("TURNO")
        user_index = columns.get("USUARIO")
        if name_index is None or shift_index is None or user_index is None:
            return
        members = []
        technicians = []
        for row in rows:
            if max(name_index, shift_index, user_index) >= len(row):
                continue
            name = " ".join(str(row[name_index] or "").split())
            shift_name = str(row[shift_index] or "").strip().upper()
            user_id = str(row[user_index] or "").strip().upper()
            if name and re.fullmatch(r"(?:AC|AA)\d{4,8}", user_id):
                members.append((user_id, name))
                if shift_name == "PM":
                    technicians.append((user_id, name, "PM"))
        connection.executemany(
            """
            INSERT INTO sap_user_names (user_id, name) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET name = excluded.name
            """,
            members,
        )
        aliases = [
            (alias, user_id)
            for user_id, name in members
            for alias in _roster_aliases(user_id, name)
        ]
        connection.executemany(
            """
            INSERT INTO sap_user_aliases (alias, user_id) VALUES (?, ?)
            ON CONFLICT(alias) DO UPDATE SET user_id = excluded.user_id
            """,
            aliases,
        )
        connection.executemany(
            """
            INSERT INTO technicians (employee_id, name, shift_name)
            VALUES (?, ?, ?)
            ON CONFLICT(employee_id) DO UPDATE SET
                name = excluded.name,
                shift_name = excluded.shift_name
            """,
            technicians,
        )
    finally:
        workbook.close()


def save_technician(database_path: str | Path, technician: dict) -> dict:
    """Inserta o actualiza un técnico identificado por su ID SAP."""
    with connect(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO technicians (employee_id, name, shift_name, enabled)
            VALUES (:employee_id, :name, :shift_name, :enabled)
            ON CONFLICT(employee_id) DO UPDATE SET
                name = excluded.name,
                shift_name = excluded.shift_name,
                enabled = excluded.enabled
            RETURNING id, employee_id, name, shift_name, enabled
            """,
            technician,
        )
        return dict(cursor.fetchone())


def delete_technician(database_path: str | Path, employee_id: str) -> bool:
    """Elimina una asociación de técnico sin modificar cierres históricos REDTAG."""
    with connect(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM technicians WHERE employee_id = ?", (employee_id,)
        )
    return cursor.rowcount == 1


def administrator_exists(database_path: str | Path) -> bool:
    """Indica si ya se completó la configuración administrativa inicial."""
    with connect(database_path) as connection:
        row = connection.execute("SELECT 1 FROM administrators LIMIT 1").fetchone()
    return row is not None


def create_administrator(database_path: str | Path, username: str, password_hash: str) -> None:
    """Guarda un administrador usando exclusivamente su hash de contraseña."""
    with connect(database_path) as connection:
        connection.execute(
            "INSERT INTO administrators (username, password_hash) VALUES (?, ?)",
            (username, password_hash),
        )


def get_administrator(database_path: str | Path, username: str) -> dict | None:
    """Busca las credenciales cifradas de un administrador por usuario."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT username, password_hash FROM administrators WHERE username = ?",
            (username,),
        ).fetchone()
    return dict(row) if row else None


def save_closed_redtag(database_path: str | Path, redtag: dict) -> dict:
    """Inserta o reemplaza los datos de cierre de un número REDTAG."""
    with connect(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO closed_redtags
                (tag_number, division, department, machine, technician, closed_at, description,
                 subsystem_code, subsystem_path, sap_order, sap_notification)
            VALUES
                (:tag_number, :division, :department, :machine, :technician, :closed_at, :description,
                 :subsystem_code, :subsystem_path, :sap_order, :sap_notification)
            ON CONFLICT(tag_number) DO UPDATE SET
                division = excluded.division,
                department = excluded.department,
                machine = excluded.machine,
                technician = excluded.technician,
                closed_at = excluded.closed_at,
                description = excluded.description,
                subsystem_code = excluded.subsystem_code,
                subsystem_path = excluded.subsystem_path,
                sap_order = excluded.sap_order,
                sap_notification = excluded.sap_notification
            RETURNING id, tag_number, division, department, machine, technician, closed_at, description,
                      subsystem_code, subsystem_path, sap_order, sap_notification
            """,
            {**redtag, "sap_order": redtag.get("sap_order", ""), "sap_notification": redtag.get("sap_notification", "")},
        )
        return dict(cursor.fetchone())


def save_closed_redtags(database_path: str | Path, redtags: list[dict]) -> None:
    """Guarda en lote cierres REDTAG recibidos desde la fuente corporativa."""
    for redtag in redtags:
        save_closed_redtag(
            database_path,
            {
                "tag_number": redtag["tag_number"],
                "division": redtag["division"],
                "department": redtag["department"],
                "machine": redtag["machine"],
                "technician": redtag["technician_id"] or redtag["technician"],
                "closed_at": redtag["closed_at"],
                "description": redtag["description"],
                "subsystem_code": redtag["subsystem_code"],
                "subsystem_path": redtag["subsystem_path"],
                "sap_order": redtag["sap_order"],
                "sap_notification": redtag["sap_notification"],
            },
        )


def save_redtag_assignment_cards(
    database_path: str | Path, cards: list[dict], replace_snapshot: bool = False
) -> None:
    """Persiste tarjetas REDTAG y, opcionalmente, reconcilia el inventario activo."""
    with connect(database_path) as connection:
        connection.executemany(
            """
            INSERT INTO redtag_assignment_cards
                (tag_number, notification, assigned_to, machine, created_at, status, description)
            VALUES
                (:tag_number, :notification, :assigned_to, :machine, :created_at, :status, :description)
            ON CONFLICT(tag_number, notification) DO UPDATE SET
                assigned_to = excluded.assigned_to,
                machine = excluded.machine,
                created_at = excluded.created_at,
                status = excluded.status,
                description = excluded.description
            """,
            cards,
        )
        if replace_snapshot:
            connection.execute(
                "CREATE TEMP TABLE current_redtag_assignment_keys (tag_number TEXT, notification TEXT, "
                "PRIMARY KEY (tag_number, notification))"
            )
            connection.executemany(
                "INSERT INTO current_redtag_assignment_keys (tag_number, notification) VALUES (?, ?)",
                ((card["tag_number"], card["notification"]) for card in cards),
            )
            connection.execute(
                """
                DELETE FROM redtag_assignment_cards
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM current_redtag_assignment_keys AS current
                    WHERE current.tag_number = redtag_assignment_cards.tag_number
                      AND current.notification = redtag_assignment_cards.notification
                )
                """
            )


def list_redtag_assignment_cards(
    database_path: str | Path, selected_date: str | None = None
) -> list[dict]:
    """Lista tarjetas REDTAG que seguían abiertas al cierre de la fecha elegida."""
    selected_day_end = f"{selected_date}T23:59:59.999999" if selected_date else None
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT cards.tag_number, cards.notification, cards.assigned_to, cards.machine,
                   cards.created_at, cards.status, cards.description
            FROM redtag_assignment_cards AS cards
            WHERE (? IS NULL OR cards.created_at <= ?)
              AND NOT EXISTS (
                  SELECT 1
                  FROM closed_redtags AS closed
                   WHERE closed.tag_number = cards.tag_number
                    AND closed.closed_at <= ?
              )
            ORDER BY cards.created_at DESC
            """,
            (selected_day_end, selected_day_end, selected_day_end),
        ).fetchall()
    return [dict(row) for row in rows]


def save_redtag_directory_users(database_path: str | Path, users: list[dict]) -> None:
    """Guarda nombres resueltos del directorio corporativo para usuarios REDTAG."""
    if not users:
        return
    with connect(database_path) as connection:
        connection.executemany(
            """
            INSERT INTO redtag_directory_users (user_id, name, resolved_at)
            VALUES (:user_id, :name, datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                name = excluded.name,
                resolved_at = excluded.resolved_at
            """,
            users,
        )


def list_redtag_directory_user_names(database_path: str | Path) -> dict[str, str]:
    """Devuelve el nombre corporativo disponible por ID de usuario REDTAG."""
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT user_id, name FROM redtag_directory_users ORDER BY user_id"
        ).fetchall()
    return {row["user_id"]: row["name"] for row in rows}


def list_unresolved_redtag_assignees(database_path: str | Path, limit: int) -> list[str]:
    """Lista IDs REDTAG sin nombre en caché para una consulta acotada al directorio."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT cards.assigned_to
            FROM redtag_assignment_cards AS cards
            LEFT JOIN redtag_directory_users AS directory
                ON directory.user_id = cards.assigned_to
            WHERE directory.user_id IS NULL
            ORDER BY cards.assigned_to
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [row["assigned_to"] for row in rows]


def list_closed_redtag_identifiers(database_path: str | Path) -> tuple[set[str], set[str]]:
    """Devuelve avisos y tarjetas REDTAG cerrados para depurar asignaciones activas."""
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT tag_number, sap_notification FROM closed_redtags"
        ).fetchall()
    return (
        {row["tag_number"] for row in rows if row["tag_number"]},
        {row["sap_notification"] for row in rows if row["sap_notification"]},
    )


def _canonical_sap_identifier(value: object) -> str:
    """Normaliza identificadores SAP numéricos para comparar RFC y exportaciones."""
    normalized_value = str(value or "").strip()
    if not normalized_value:
        return ""
    return (normalized_value.lstrip("0") or "0") if normalized_value.isdigit() else normalized_value


TBM_EXCLUDED_ORDERS = frozenset({
    "7634107", "7635440", "7637542", "7640161", "7640170", "7639627",
})


def is_excluded_tbm_order(order_number: object) -> bool:
    """Indica si una orden fue confirmada como ajena a la imputación TBM."""
    return _canonical_sap_identifier(order_number) in TBM_EXCLUDED_ORDERS


def _migrate_sap_order_identity(connection: sqlite3.Connection) -> None:
    """Completa identificadores y conserva la fuente SAP más confiable por evento."""
    rows = connection.execute(
        "SELECT id, notification FROM sap_orders WHERE notification_key = ''"
    ).fetchall()
    connection.executemany(
        "UPDATE sap_orders SET notification_key = ? WHERE id = ?",
        ((_canonical_sap_identifier(row["notification"]), row["id"]) for row in rows),
    )
    duplicates = connection.execute(
        """
        SELECT notification_key
        FROM sap_orders
        WHERE notification_key <> ''
        GROUP BY notification_key
        HAVING COUNT(*) > 1
        """
    ).fetchall()
    for duplicate in duplicates:
        records = connection.execute(
            """
            SELECT id
            FROM sap_orders
            WHERE notification_key = ?
            ORDER BY CASE source_kind
                WHEN 'rfc' THEN 3
                WHEN 'vbs' THEN 2
                WHEN 'web' THEN 1
                ELSE 0
            END DESC, id DESC
            """,
            (duplicate["notification_key"],),
        ).fetchall()
        connection.executemany(
            "DELETE FROM sap_orders WHERE id = ?",
            ((record["id"],) for record in records[1:]),
        )
    duplicates = connection.execute(
        """
        SELECT sap_order
        FROM sap_orders
        WHERE sap_order <> ''
        GROUP BY sap_order
        HAVING COUNT(*) > 1
        """
    ).fetchall()
    for duplicate in duplicates:
        records = connection.execute(
            """
            SELECT id
            FROM sap_orders
            WHERE sap_order = ?
            ORDER BY CASE source_kind
                WHEN 'rfc' THEN 3
                WHEN 'vbs' THEN 2
                WHEN 'web' THEN 1
                ELSE 0
            END DESC, id DESC
            """,
            (duplicate["sap_order"],),
        ).fetchall()
        connection.executemany(
            "DELETE FROM sap_orders WHERE id = ?",
            ((record["id"],) for record in records[1:]),
        )


def save_sap_orders(
    database_path: str | Path, orders: list[dict], source_kind: str = "legacy"
) -> None:
    """Inserta órdenes por aviso canónico, sin permitir duplicados entre fuentes SAP."""
    normalized_orders = [
        {
            **order,
            "sap_order": _canonical_sap_identifier(order.get("sap_order")),
            "notification": _canonical_sap_identifier(order.get("notification")),
            "notification_key": _canonical_sap_identifier(order.get("notification")),
            "equipment": normalize_hf_machine(order.get("equipment")) or str(order.get("equipment") or "").strip(),
            "status": (
                "Orden notificada"
                if str(order.get("status") or "").strip().upper() == "ZM01"
                else str(order.get("status") or "").strip()
            ),
            "source_kind": source_kind,
            "work": order.get("work", 0),
            "work_reported": int(order.get("work_reported", source_kind != "web")),
            "shift_definition": order.get("shift_definition", ""),
            "traffic_light_color": order.get("traffic_light_color", 0),
            "circumstance": order.get("circumstance", ""),
            "gmct": order.get("gmct", ""),
            "technician": order.get("technician", ""),
        }
        for order in orders
    ]
    orders_with_notification = [order for order in normalized_orders if order["notification_key"]]
    orders_without_notification = [order for order in normalized_orders if not order["notification_key"]]
    with connect(database_path) as connection:
        connection.executemany(
            """
            UPDATE sap_orders
            SET notification = :notification,
                notification_key = :notification_key
            WHERE sap_order = :sap_order
              AND notification_key = ''
              AND NOT EXISTS (
                  SELECT 1 FROM sap_orders AS other
                  WHERE other.notification_key = :notification_key AND other.id <> sap_orders.id
              )
            """,
            orders_with_notification,
        )
        connection.executemany(
            """
            INSERT INTO sap_orders
                (sap_order, area, equipment, description, detail, occurred_at, status, downtime, work, work_reported, notification, shift_definition, traffic_light_color, circumstance, gmct, technician, notification_key, source_kind)
            VALUES
                (:sap_order, :area, :equipment, :description, :detail, :occurred_at, :status, :downtime, :work, :work_reported, :notification, :shift_definition, :traffic_light_color, :circumstance, :gmct, :technician, :notification_key, :source_kind)
            ON CONFLICT(notification_key) WHERE notification_key <> '' DO UPDATE SET
                area = excluded.area,
                equipment = CASE
                    WHEN excluded.equipment <> '' THEN excluded.equipment ELSE equipment
                END,
                description = excluded.description,
                detail = excluded.detail,
                status = CASE
                    WHEN excluded.source_kind = 'rfc'
                         AND lower(sap_orders.status) LIKE '%notificada%'
                    THEN sap_orders.status
                    ELSE excluded.status
                END,
                downtime = CASE WHEN excluded.downtime > 0 THEN excluded.downtime ELSE downtime END,
                work = CASE WHEN excluded.work > 0 THEN excluded.work ELSE work END,
                work_reported = CASE WHEN excluded.work_reported = 1 THEN 1 ELSE work_reported END,
                notification = CASE WHEN excluded.notification <> '' THEN excluded.notification ELSE notification END,
                shift_definition = CASE WHEN excluded.shift_definition <> '' THEN excluded.shift_definition ELSE shift_definition END,
                traffic_light_color = CASE WHEN excluded.traffic_light_color > 0 THEN excluded.traffic_light_color ELSE traffic_light_color END,
                circumstance = CASE WHEN excluded.circumstance <> '' THEN excluded.circumstance ELSE circumstance END,
                gmct = CASE WHEN excluded.gmct <> '' THEN excluded.gmct ELSE gmct END,
                technician = CASE WHEN excluded.technician <> '' THEN excluded.technician ELSE technician END,
                source_kind = excluded.source_kind
                        WHERE CASE excluded.source_kind
                                        WHEN 'rfc' THEN 3 WHEN 'vbs' THEN 2 WHEN 'web' THEN 1 ELSE 0
                                    END >= CASE sap_orders.source_kind
                                        WHEN 'rfc' THEN 3 WHEN 'vbs' THEN 2 WHEN 'web' THEN 1 ELSE 0
                                    END
            """,
            orders_with_notification,
        )
        connection.executemany(
            """
            INSERT INTO sap_orders
                (sap_order, area, equipment, description, detail, occurred_at, status, downtime, work, work_reported, notification, shift_definition, traffic_light_color, circumstance, gmct, technician, notification_key, source_kind)
            VALUES
                (:sap_order, :area, :equipment, :description, :detail, :occurred_at, :status, :downtime, :work, :work_reported, :notification, :shift_definition, :traffic_light_color, :circumstance, :gmct, :technician, :notification_key, :source_kind)
            ON CONFLICT(sap_order, occurred_at) DO UPDATE SET
                area = excluded.area,
                equipment = excluded.equipment,
                description = excluded.description,
                detail = excluded.detail,
                status = excluded.status,
                downtime = CASE WHEN excluded.downtime > 0 THEN excluded.downtime ELSE downtime END,
                work = excluded.work,
                work_reported = excluded.work_reported,
                source_kind = excluded.source_kind
                        WHERE CASE excluded.source_kind
                                        WHEN 'rfc' THEN 3 WHEN 'vbs' THEN 2 WHEN 'web' THEN 1 ELSE 0
                                    END >= CASE sap_orders.source_kind
                                        WHEN 'rfc' THEN 3 WHEN 'vbs' THEN 2 WHEN 'web' THEN 1 ELSE 0
                                    END
            """,
            orders_without_notification,
        )
        _migrate_sap_order_identity(connection)
        if normalized_orders:
            connection.execute("UPDATE sap_data_version SET version = version + 1 WHERE id = 1")


def _normalize_sap_order_display_fields(connection: sqlite3.Connection) -> None:
    """Alinea estados y ubicaciones históricas con la presentación SAP vigente."""
    connection.execute(
        """
        UPDATE sap_orders
        SET status = 'Orden notificada', traffic_light_color = 2
        WHERE upper(trim(status)) = 'ZM01'
        """
    )
    equipment_updates = [
        (normalized_equipment, row["id"])
        for row in connection.execute("SELECT id, equipment FROM sap_orders").fetchall()
        if (normalized_equipment := normalize_hf_machine(row["equipment"]))
        and normalized_equipment != row["equipment"]
    ]
    if equipment_updates:
        connection.executemany(
            "UPDATE sap_orders SET equipment = ? WHERE id = ?",
            equipment_updates,
        )


def record_sap_backup_run(
    database_path: str | Path, selected_date: str, source: dict, order_count: int
) -> None:
    """Guarda el resultado del respaldo SAP para un día, incluso si la fuente falló."""
    status = "ok" if source["status"] == "ok" else "failed"
    with connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO sap_backup_runs (selected_date, status, order_count, source_kind, source_detail, started_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(selected_date) DO UPDATE SET
                status = excluded.status,
                order_count = excluded.order_count,
                source_kind = excluded.source_kind,
                source_detail = excluded.source_detail,
                started_at = excluded.started_at,
                synced_at = datetime('now')
            """,
            (selected_date, status, order_count, source["kind"], source["detail"], source.get("started_at")),
        )


def sap_backup_status(
    database_path: str | Path, start_date: date, end_date: date
) -> dict:
    """Resume el último respaldo correcto y las fechas sin respaldo en un intervalo."""
    if start_date > end_date:
        raise ValueError("La fecha inicial no puede ser posterior a la final.")
    with connect(database_path) as connection:
        successful_rows = connection.execute(
            """
            SELECT selected_date FROM sap_backup_runs
            WHERE status = 'ok' AND selected_date BETWEEN ? AND ?
            """,
            (start_date.isoformat(), end_date.isoformat()),
        ).fetchall()
        last_success = connection.execute(
            """
            SELECT selected_date, order_count, source_kind, synced_at
            FROM sap_backup_runs
            WHERE status = 'ok'
            ORDER BY selected_date DESC, synced_at DESC
            LIMIT 1
            """
        ).fetchone()
    successful_dates = {row["selected_date"] for row in successful_rows}
    total_days = (end_date - start_date).days + 1
    pending_dates = [
        (start_date + timedelta(days=offset)).isoformat()
        for offset in range(total_days)
        if (start_date + timedelta(days=offset)).isoformat() not in successful_dates
    ]
    return {
        "last_success": dict(last_success) if last_success else None,
        "pending_dates": pending_dates,
    }


def sap_export_status_for_day(database_path: str | Path, selected_date: str) -> dict:
    """Devuelve el resultado del último respaldo SAP del día operativo solicitado."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT status, started_at, synced_at FROM sap_backup_runs WHERE selected_date = ?",
            (selected_date,),
        ).fetchone()
    if row is None:
        return {"status": "unavailable", "started_at": None, "synced_at": None}
    return {
        "status": row["status"],
        "started_at": row["started_at"] if row["status"] == "ok" else None,
        "synced_at": f"{row['synced_at'].replace(' ', 'T')}Z" if row["status"] == "ok" else None,
    }


def enrich_sap_downtime(database_path: str | Path, orders: list[dict]) -> int:
    """Completa datos Semáforo por orden, tolerando diferencias horarias con RFC."""
    updated = 0
    with connect(database_path) as connection:
        for order in orders:
            status = order.get("status") or ""
            notified_color = 2 if "orden notificada" in status.lower() else 0
            cursor = connection.execute(
                """
                UPDATE sap_orders
                SET downtime = CASE WHEN ? > 0 THEN ? ELSE downtime END,
                    description = ?, detail = ?, status = ?,
                    traffic_light_color = ?
                WHERE sap_order = ?
                """,
                (
                    int(order.get("downtime") or 0),
                    int(order.get("downtime") or 0),
                    order.get("description") or "",
                    order.get("detail") or "",
                    status,
                    notified_color,
                    order["sap_order"],
                ),
            )
            updated += cursor.rowcount
        if updated:
            connection.execute("UPDATE sap_data_version SET version = version + 1 WHERE id = 1")
    return updated


def enrich_sap_work(database_path: str | Path, orders: list[dict]) -> int:
    """Completa Work SAP de Semáforo cuando RFC no informó trabajo confirmado."""
    updated = 0
    with connect(database_path) as connection:
        for order in orders:
            work = float(order.get("work") or 0)
            if work <= 0 and not order.get("work_reported"):
                continue
            cursor = connection.execute(
                """
                UPDATE sap_orders
                SET work = CASE WHEN ? > 0 THEN ? ELSE work END,
                    work_reported = 1
                WHERE sap_order = ? AND work <= 0
                """,
                (work, work, order["sap_order"]),
            )
            updated += cursor.rowcount
        if updated:
            connection.execute("UPDATE sap_data_version SET version = version + 1 WHERE id = 1")
    return updated


def sap_data_version(database_path: str | Path) -> int:
    """Devuelve la versión de las órdenes SAP persistidas."""
    with connect(database_path) as connection:
        row = connection.execute("SELECT version FROM sap_data_version WHERE id = 1").fetchone()
    return row["version"]


def mark_sap_history_month(database_path: str | Path, month: str) -> None:
    """Registra que un mes fue consolidado desde Semáforo en la base local."""
    with connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO sap_history_months (selected_month)
            VALUES (?)
            ON CONFLICT(selected_month) DO UPDATE SET imported_at = datetime('now')
            """,
            (month,),
        )


def has_sap_history_month(database_path: str | Path, month: str) -> bool:
    """Indica si el mes ya se debe consultar desde SQLite y no desde SAP."""
    with connect(database_path) as connection:
        return connection.execute(
            "SELECT 1 FROM sap_history_months WHERE selected_month = ?", (month,)
        ).fetchone() is not None


def save_sap_user_names(database_path: str | Path, users: list[dict]) -> None:
    """Guarda nombres corporativos resueltos para IDs SAP."""
    values = [
        {
            "user_id": str(user.get("user_id") or "").strip().upper(),
            "name": str(user.get("name") or "").strip()[:100],
        }
        for user in users
        if PM_OWNER_USER_ID_PATTERN.fullmatch(str(user.get("user_id") or "").strip())
        and str(user.get("name") or "").strip()
    ]
    if not values:
        return
    with connect(database_path) as connection:
        connection.executemany(
            """
            INSERT INTO sap_user_names (user_id, name) VALUES (:user_id, :name)
            ON CONFLICT(user_id) DO UPDATE SET name = excluded.name
            """,
            values,
        )


def list_unresolved_pm_owner_ids(database_path: str | Path, limit: int) -> list[str]:
    """Lista IDs corporativos de PM que aún no tienen nombre en el catálogo local."""
    if limit < 1:
        return []
    known_user_ids = set(list_sap_user_names(database_path))
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT DISTINCT owner FROM pm_orders WHERE owner <> '' ORDER BY owner"
        ).fetchall()
    return [
        owner
        for row in rows
        if PM_OWNER_USER_ID_PATTERN.fullmatch(owner := row["owner"].strip())
        and owner.upper() not in known_user_ids
    ][:limit]


def replace_pm_owner_ids_with_names(database_path: str | Path, user_names: dict[str, str]) -> None:
    """Reemplaza IDs corporativos PM por nombres, sin tocar owners de texto libre."""
    values = [
        {"user_id": user_id.upper(), "name": name.strip()[:100]}
        for user_id, name in user_names.items()
        if PM_OWNER_USER_ID_PATTERN.fullmatch(user_id.strip()) and name.strip()
    ]
    if not values:
        return
    with connect(database_path) as connection:
        connection.executemany(
            "UPDATE pm_orders SET owner = :name WHERE UPPER(owner) = :user_id",
            values,
        )


def save_pm_orders(
    database_path: str | Path,
    orders: list[dict],
    source_kind: str = "rfc",
    replace_snapshot: bool = False,
) -> None:
    """Inserta o reemplaza snapshots PM sin afectar órdenes correctivas."""
    values = [
        {
            "sap_order": str(order.get("sap_order") or "").strip().lstrip("0"),
            "notification": str(order.get("notification") or "").strip(),
            "selected_date": str(order.get("selected_date") or "").strip(),
            "occurred_at": str(order.get("occurred_at") or "").strip(),
            "machine": str(order.get("machine") or "").strip().upper(),
            "description": str(order.get("description") or "").strip(),
            "observation": str(order.get("observation") or "").strip(),
            "owner": str(order.get("owner") or "").strip(),
            "work_center": str(order.get("work_center") or "").strip(),
            "cost_center": str(order.get("cost_center") or "").strip(),
            "status": str(order.get("status") or "Pendiente").strip(),
            "notification_type": str(order.get("notification_type") or "N2").strip(),
            "order_type": str(order.get("order_type") or "ZM03").strip(),
            "source_kind": source_kind,
        }
        for order in orders
        if order.get("sap_order") and order.get("notification") and order.get("selected_date")
    ]
    with connect(database_path) as connection:
        if replace_snapshot:
            selected_dates = {str(order.get("selected_date") or "").strip() for order in orders}
            if len(selected_dates) != 1 or not next(iter(selected_dates), ""):
                raise ValueError("El reemplazo PM requiere una sola fecha de snapshot válida.")
            connection.execute(
                "DELETE FROM pm_orders WHERE selected_date = ?",
                (next(iter(selected_dates)),),
            )
        if not values:
            return
        connection.executemany(
            """
            INSERT INTO pm_orders
                (sap_order, notification, selected_date, occurred_at, machine, description,
                  observation, owner, work_center, cost_center, status, notification_type, order_type, source_kind)
            VALUES
                (:sap_order, :notification, :selected_date, :occurred_at, :machine, :description,
                  :observation, :owner, :work_center, :cost_center, :status, :notification_type, :order_type, :source_kind)
            ON CONFLICT(sap_order) DO UPDATE SET
                notification = excluded.notification,
                occurred_at = excluded.occurred_at,
                machine = excluded.machine,
                description = excluded.description,
                observation = excluded.observation,
                owner = excluded.owner,
                work_center = excluded.work_center,
                cost_center = excluded.cost_center,
                status = excluded.status,
                notification_type = excluded.notification_type,
                order_type = excluded.order_type,
                source_kind = excluded.source_kind,
                updated_at = datetime('now')
            """,
            values,
        )


def list_pm_orders(
    database_path: str | Path, start_date: str, end_date: str, machine: str | None = None
) -> list[dict]:
    """Lista órdenes preventivas N2/ZM03 almacenadas para un período y máquina."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT sap_order, notification, selected_date, occurred_at, machine, description,
                     observation, owner, work_center, cost_center, status, notification_type, order_type,
                     created_date, checked_at
            FROM pm_orders
            WHERE selected_date BETWEEN ? AND ?
              AND (? IS NULL OR machine = ?)
            ORDER BY selected_date DESC, machine, sap_order
            """,
            (start_date, end_date, machine, machine),
        ).fetchall()
    orders = [dict(row) for row in rows]
    for order in orders:
        created = order["created_date"]
        due = pm_due_date(date.fromisoformat(created)) if created else None
        order["due_date"] = due.isoformat() if due else ""
        order["overdue"] = bool(due and date.today() > due and order["status"] != "Cerrada")
    return orders


def pm_due_date(created: date) -> date:
    """Calcula el cuarto día desde creación, excluyendo domingos."""
    current = created
    counted = 0
    while counted < 4:
        if current.weekday() != 6:
            counted += 1
        if counted < 4:
            current += timedelta(days=1)
    return current


def pm_orders_to_check(database_path: str | Path, recent_date: str) -> list[dict]:
    """Lista órdenes abiertas, recientes o sin fecha de creación verificable."""
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT sap_order FROM pm_orders WHERE status <> 'Cerrada' "
            "OR created_date = '' OR created_date >= ? ORDER BY sap_order",
            (recent_date,),
        ).fetchall()
    return [dict(row) for row in rows]


def update_pm_checks(database_path: str | Path, checks: list[dict]) -> None:
    """Actualiza únicamente órdenes existentes verificadas contra SAP."""
    with connect(database_path) as connection:
        connection.executemany(
            "UPDATE pm_orders SET status = :status, created_date = :created_date, "
            "checked_at = datetime('now', 'localtime'), updated_at = datetime('now') "
            "WHERE sap_order = :sap_order",
            checks,
        )


def pm_sync_date(database_path: str | Path) -> str:
    """Devuelve la última fecha de importación completada."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT value FROM pm_sync_state WHERE name = 'last_import_date'"
        ).fetchone()
    return row["value"] if row else ""


def set_pm_sync_date(database_path: str | Path, value: str) -> None:
    """Registra una fecha de importación completada."""
    with connect(database_path) as connection:
        connection.execute(
            "INSERT INTO pm_sync_state(name, value) VALUES ('last_import_date', ?) "
            "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (value,),
        )


def save_open_sap_orders(database_path: str | Path, orders: list[dict], month: str) -> None:
    """Reemplaza las órdenes sin cierre técnico del mes exportado desde Semáforo."""
    with connect(database_path) as connection:
        connection.execute(
            "DELETE FROM sap_open_orders WHERE substr(occurred_at, 7, 4) || '-' || substr(occurred_at, 4, 2) = ?",
            (month,),
        )
        connection.executemany(
            """
            INSERT INTO sap_open_orders (sap_order, occurred_at, detail)
            VALUES (:sap_order, :occurred_at, :detail)
            ON CONFLICT(sap_order, occurred_at) DO UPDATE SET detail = excluded.detail
            """,
            (
                {"sap_order": order["sap_order"], "occurred_at": order["occurred_at"], "detail": order["detail"]}
                for order in orders
            ),
        )
        connection.execute(
            """
            INSERT INTO sap_open_order_exports (selected_month)
            VALUES (?)
            ON CONFLICT(selected_month) DO UPDATE SET imported_at = datetime('now')
            """,
            (month,),
        )


def list_sap_orders(database_path: str | Path, selected_date: str) -> list[dict]:
    """Devuelve las órdenes del día operativo: 23:00 previo a 23:00 seleccionado."""
    selected_day = date.fromisoformat(selected_date)
    previous_day = (selected_day - timedelta(days=1)).isoformat()
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT current.area, current.equipment, current.description, current.detail, current.sap_order,
                   current.occurred_at, current.status, current.downtime, current.work, current.work_reported, current.notification,
                       current.shift_definition,
                     current.traffic_light_color,
                   COALESCE(NULLIF(current.circumstance, ''), (
                       SELECT candidate.circumstance
                       FROM sap_orders AS candidate
                       WHERE candidate.sap_order = current.sap_order AND candidate.circumstance <> ''
                       ORDER BY candidate.occurred_at DESC
                       LIMIT 1
                   )) AS circumstance,
                   current.gmct, current.technician
            FROM sap_orders AS current
            WHERE substr(current.occurred_at, 7, 4) || '-' || substr(current.occurred_at, 4, 2) || '-' || substr(current.occurred_at, 1, 2) IN (?, ?)
            ORDER BY current.occurred_at
            """,
            (previous_day, selected_date),
        ).fetchall()
    start = datetime.combine(selected_day - timedelta(days=1), time(23, 0))
    end = start + timedelta(days=1)
    operational_rows = [
        dict(row) for row in rows
        if start <= datetime.strptime(row["occurred_at"], "%d/%m/%Y %H:%M") < end
    ]
    orders_with_notification = {row["sap_order"] for row in operational_rows if row["notification"]}
    return [
        row for row in operational_rows
        if row["notification"] or row["sap_order"] not in orders_with_notification
    ]


def list_sap_orders_for_period(
    database_path: str | Path, period: str, end_period: str | None = None
) -> list[dict]:
    """Lista órdenes SAP para un mes, año o rango inclusivo de meses o años."""
    end_period = end_period or period
    if (not re.fullmatch(r"\d{4}(?:-\d{2})?", period)
            or not re.fullmatch(r"\d{4}(?:-\d{2})?", end_period)
            or len(period) != len(end_period) or end_period < period):
        raise ValueError("El período SAP debe usar YYYY o YYYY-MM.")
    with connect(database_path) as connection:
        rows = connection.execute(
            """
                 SELECT current.area, current.equipment, current.description, current.detail, current.sap_order,
                     current.occurred_at, current.status, current.downtime, current.work, current.work_reported, current.notification,
                     current.shift_definition,
                     current.traffic_light_color,
                     COALESCE(NULLIF(current.circumstance, ''), (
                         SELECT candidate.circumstance
                         FROM sap_orders AS candidate
                         WHERE candidate.sap_order = current.sap_order AND candidate.circumstance <> ''
                         ORDER BY candidate.occurred_at DESC
                         LIMIT 1
                     )) AS circumstance,
                     current.gmct, current.technician
            FROM sap_orders AS current
            WHERE substr(current.occurred_at, 7, 4) || CASE WHEN length(?) = 7 THEN '-' || substr(current.occurred_at, 4, 2) ELSE '' END BETWEEN ? AND ?
            ORDER BY substr(current.occurred_at, 7, 4), substr(current.occurred_at, 4, 2), substr(current.occurred_at, 1, 2), current.occurred_at
            """,
            (period, period, end_period),
        ).fetchall()
    return [dict(row) for row in rows]


def save_sap_damage_details(database_path: str | Path, details: list[dict]) -> None:
    """Guarda detalles confirmados de avisos SAP sin alterar otras fuentes."""
    with connect(database_path) as connection:
        connection.executemany(
            """INSERT INTO sap_damage_details
                   (notification_key, equipment, stop_confirmed, minutes, defect_type,
                    malfunction_start, malfunction_end, interval_checked)
               VALUES (:notification_key, :equipment, :stop_confirmed, :minutes, :defect_type,
                       :malfunction_start, :malfunction_end, :interval_checked)
               ON CONFLICT(notification_key) DO UPDATE SET
                   equipment = excluded.equipment, stop_confirmed = excluded.stop_confirmed,
                   minutes = excluded.minutes, defect_type = excluded.defect_type,
                   malfunction_start = CASE WHEN excluded.interval_checked = 1 THEN excluded.malfunction_start ELSE malfunction_start END,
                   malfunction_end = CASE WHEN excluded.interval_checked = 1 THEN excluded.malfunction_end ELSE malfunction_end END,
                   interval_checked = max(interval_checked, excluded.interval_checked),
                   updated_at = datetime('now')""",
            [{"malfunction_start": None, "malfunction_end": None, "interval_checked": 0, **detail} for detail in details],
        )


def _migrate_sap_damage_intervals(connection: sqlite3.Connection) -> None:
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(sap_damage_details)")}
    for name, definition in (
        ("malfunction_start", "TEXT"), ("malfunction_end", "TEXT"),
        ("interval_checked", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in columns:
            connection.execute(f"ALTER TABLE sap_damage_details ADD COLUMN {name} {definition}")


def initialize_sap_damage(database_path: str | Path) -> None:
    """Crea y migra únicamente la caché de daño."""
    with connect(database_path) as connection:
        connection.executescript(SAP_DAMAGE_SCHEMA)
        _migrate_sap_damage_intervals(connection)


def save_sap_notification_text(database_path: str | Path, notification: str, text: str) -> None:
    """Guarda el texto largo consultado de un aviso, incluso cuando SAP lo entrega vacío."""
    with connect(database_path) as connection:
        connection.execute(
            """INSERT INTO sap_notification_texts (notification_key, text) VALUES (?, ?)
               ON CONFLICT(notification_key) DO UPDATE SET
                   text = CASE WHEN excluded.text <> '' THEN excluded.text ELSE text END,
                   updated_at = datetime('now')""",
            (notification, text),
        )


def list_sap_damage_details(database_path: str | Path, start_date: str, end_date: str) -> list[dict]:
    """Lista avisos TBM del período y sus datos de avería cuando están disponibles."""
    with connect(database_path) as connection:
        rows = connection.execute(
                 """SELECT orders.sap_order,
                     COALESCE(NULLIF(orders.notification_key, ''), links.notification_key, '') AS notification_key,
                     orders.occurred_at, orders.description, orders.equipment AS order_equipment,
                      COALESCE(NULLIF(trim(orders.circumstance), ''), texts.text, '') AS circumstance,
                      orders.detail, damage.equipment AS damage_equipment,
                      damage.stop_confirmed, damage.minutes AS damage_minutes, damage.defect_type,
                      damage.malfunction_start, damage.malfunction_end, damage.interval_checked
               FROM sap_orders AS orders
                 LEFT JOIN sap_damage_order_links AS links ON links.order_id = orders.id AND links.sap_order = orders.sap_order
                 LEFT JOIN sap_damage_details AS damage ON damage.notification_key = COALESCE(NULLIF(orders.notification_key, ''), links.notification_key)
                 LEFT JOIN sap_notification_texts AS texts ON texts.notification_key = COALESCE(NULLIF(orders.notification_key, ''), links.notification_key)
               WHERE upper(trim(orders.area)) = 'TBM'
                 AND substr(orders.occurred_at, 7, 4) || '-' || substr(orders.occurred_at, 4, 2)
                     || '-' || substr(orders.occurred_at, 1, 2) BETWEEN ? AND ?""",
            (start_date, end_date),
        ).fetchall()
    result = [dict(row) for row in rows]
    for row in result:
        if row["stop_confirmed"] is not None:
            row["stop_confirmed"] = bool(row["stop_confirmed"])
    return result


def list_sap_monthly_max_downtime(database_path: str | Path, year: str) -> list[dict]:
    """Devuelve la orden de mayor parada de cada mes para enlazar el gráfico APS."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT sap_order, occurred_at, description, detail, downtime
            FROM sap_orders
            WHERE substr(occurred_at, 7, 4) = ?
                            AND downtime > 0
            ORDER BY downtime DESC, occurred_at ASC, sap_order ASC
            """,
            (year,),
        ).fetchall()
    maximum_by_month: dict[str, dict] = {}
    for row in rows:
        item = dict(row)
        if is_excluded_tbm_order(item["sap_order"]):
            continue
        month = f"{item['occurred_at'][6:10]}-{item['occurred_at'][3:5]}"
        maximum_by_month.setdefault(month, item)
    return [
        {"month": month, "order": maximum_by_month.get(month)}
        for month in (f"{year}-{number:02d}" for number in range(1, 13))
    ]


def list_closed_redtags(database_path: str | Path, date: str) -> list[dict]:
    """Devuelve cierres diarios de División B y departamento HVA."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
                 SELECT id, tag_number, division, department, machine, technician, closed_at, description,
                     subsystem_code, subsystem_path, sap_order, sap_notification
            FROM closed_redtags
            WHERE division = ? AND department = ? AND substr(closed_at, 1, 10) = ?
            ORDER BY closed_at DESC
            """,
            ("Div-B", "HVA", date),
        ).fetchall()
    return [dict(row) for row in rows]


def list_closed_redtags_month(database_path: str | Path, month: str) -> list[dict]:
    """Devuelve cierres de un mes o año de División B y departamento HVA."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
                 SELECT id, tag_number, division, department, machine, technician, closed_at, description,
                     subsystem_code, subsystem_path, sap_order, sap_notification
            FROM closed_redtags
            WHERE division = ? AND department = ?
                AND substr(closed_at, 1, length(?)) = ?
            ORDER BY closed_at DESC
            """,
            ("Div-B", "HVA", month, month),
        ).fetchall()
    return [dict(row) for row in rows]


def save_oee_breakdown(
    database_path: str | Path,
    selected_date: str,
    selected_month: str,
    oee_breakdown: dict,
) -> None:
    """Guarda snapshot APS/OEE por período para consulta anualizada local."""
    target = oee_breakdown.get("target", {})
    source_status = oee_breakdown.get("status", "unavailable")
    source_detail = oee_breakdown.get("detail", "Sin detalle")
    rows = []
    for period_key in ("Noche", "Mañana", "Tarde", "all"):
        period = oee_breakdown.get("daily_by_shift", {}).get(period_key)
        if period is None:
            continue
        rows.append(
            _oee_cache_row(
                selected_date,
                selected_month,
                period_key,
                period,
                source_status,
                source_detail,
                target,
            )
        )
    monthly = oee_breakdown.get("monthly")
    if monthly is not None:
        rows.append(
            _oee_cache_row(
                selected_date,
                selected_month,
                "monthly",
                monthly,
                source_status,
                source_detail,
                target,
            )
        )
    if not rows:
        return
    with connect(database_path) as connection:
        connection.executemany(
            """
            INSERT INTO oee_breakdown_cache (
                selected_date, selected_month, period_key,
                percent, minutes, frequency, total_product_count,
                top_reasons_json, period_error,
                source_status, source_detail,
                target_percent, target_status, target_detail,
                updated_at
            )
            VALUES (
                :selected_date, :selected_month, :period_key,
                :percent, :minutes, :frequency, :total_product_count,
                :top_reasons_json, :period_error,
                :source_status, :source_detail,
                :target_percent, :target_status, :target_detail,
                datetime('now')
            )
            ON CONFLICT(selected_date, selected_month, period_key) DO UPDATE SET
                percent = CASE WHEN excluded.period_error IS NULL THEN excluded.percent ELSE percent END,
                minutes = CASE WHEN excluded.period_error IS NULL THEN excluded.minutes ELSE minutes END,
                frequency = CASE WHEN excluded.period_error IS NULL THEN excluded.frequency ELSE frequency END,
                total_product_count = CASE WHEN excluded.period_error IS NULL THEN excluded.total_product_count ELSE total_product_count END,
                top_reasons_json = CASE
                    WHEN excluded.period_error IS NOT NULL
                        AND oee_breakdown_cache.top_reasons_json <> '[]'
                    THEN oee_breakdown_cache.top_reasons_json
                    ELSE excluded.top_reasons_json
                END,
                period_error = CASE
                    WHEN excluded.period_error IS NULL THEN NULL
                    ELSE oee_breakdown_cache.period_error
                END,
                source_status = CASE
                    WHEN excluded.period_error IS NULL THEN excluded.source_status
                    ELSE source_status
                END,
                source_detail = CASE
                    WHEN excluded.period_error IS NULL THEN excluded.source_detail
                    ELSE source_detail
                END,
                target_percent = excluded.target_percent,
                target_status = excluded.target_status,
                target_detail = excluded.target_detail,
                updated_at = CASE
                    WHEN excluded.period_error IS NULL THEN datetime('now')
                    ELSE updated_at
                END
            """,
            rows,
        )


def initialize_hyperdrive(database_path: str | Path) -> None:
    """Crea solo la tabla de capturas Hiperdrive, sin migrar otras fuentes."""
    with connect(database_path) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS hyperdrive_cache (
            snapshot_key TEXT PRIMARY KEY, rows_json TEXT NOT NULL,
            source_status TEXT NOT NULL, source_detail TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )""")


def save_hyperdrive_status(database_path: str | Path, snapshot_key: str, payload: dict) -> None:
    """Guarda el snapshot APS Hiperdrive correspondiente a una ventana de turno."""
    with connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO hyperdrive_cache (snapshot_key, rows_json, source_status, source_detail, updated_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT(snapshot_key) DO UPDATE SET
                rows_json = excluded.rows_json,
                source_status = excluded.source_status,
                source_detail = excluded.source_detail,
                updated_at = datetime('now')
            """,
            (snapshot_key, json.dumps(payload.get("rows", [])), payload["status"], payload["detail"]),
        )


def load_hyperdrive_status(database_path: str | Path, snapshot_key: str | None = None) -> dict | None:
    """Lee un snapshot Hiperdrive específico o el último disponible en SQLite."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM hyperdrive_cache WHERE snapshot_key = ?" if snapshot_key else
            """SELECT * FROM hyperdrive_cache WHERE source_status = 'ok'
               AND CASE WHEN json_valid(rows_json) THEN json_array_length(rows_json) > 0 ELSE 0 END
               ORDER BY updated_at DESC LIMIT 1""",
            (snapshot_key,) if snapshot_key else (),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    return {
        "status": result["source_status"], "detail": result["source_detail"],
        "rows": json.loads(result["rows_json"]), "snapshot_key": result["snapshot_key"],
        "updated_at": result["updated_at"],
    }


def save_torque_snapshot(database_path: str | Path, snapshot_key: str, payload: dict) -> None:
    """Guarda el único snapshot CIP solicitado explícitamente por el usuario."""
    with connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO torque_cache (snapshot_key, rows_json, source_status, source_detail, updated_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT(snapshot_key) DO UPDATE SET
                rows_json = excluded.rows_json,
                source_status = excluded.source_status,
                source_detail = excluded.source_detail,
                updated_at = datetime('now')
            """,
            (snapshot_key, json.dumps(payload.get("rows", [])), payload["status"], payload["detail"]),
        )


def load_torque_snapshot(database_path: str | Path, snapshot_key: str | None = None) -> dict | None:
    """Lee un snapshot CIP sin provocar comunicaciones nuevas con los PLC."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM torque_cache WHERE snapshot_key = ?" if snapshot_key else
            "SELECT * FROM torque_cache ORDER BY updated_at DESC LIMIT 1",
            (snapshot_key,) if snapshot_key else (),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    return {
        "status": result["source_status"], "detail": result["source_detail"],
        "rows": json.loads(result["rows_json"]), "snapshot_key": result["snapshot_key"],
        "updated_at": result["updated_at"],
    }


def get_aps_breakdown_range(database_path: str | Path, start_date: str, end_date: str) -> dict | None:
    """Lee la última captura APS del rango exacto, o None cuando no existe."""
    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT percent, minutes, updated_at FROM aps_breakdown_range_cache WHERE start_date = ? AND end_date = ?",
            (start_date, end_date),
        ).fetchone()
    return dict(row) if row else None


def save_aps_breakdown_range(database_path: str | Path, start_date: str, end_date: str, result: dict) -> dict:
    """Guarda una captura APS correcta y devuelve los valores y fecha guardados."""
    with connect(database_path) as connection:
        connection.execute(
            """INSERT INTO aps_breakdown_range_cache (start_date, end_date, percent, minutes, updated_at)
               VALUES (?, ?, ?, ?, datetime('now'))
               ON CONFLICT(start_date, end_date) DO UPDATE SET
                   percent = excluded.percent, minutes = excluded.minutes, updated_at = excluded.updated_at""",
            (start_date, end_date, result["percent"], result["minutes"]),
        )
        row = connection.execute(
            "SELECT percent, minutes, updated_at FROM aps_breakdown_range_cache WHERE start_date = ? AND end_date = ?",
            (start_date, end_date),
        ).fetchone()
    return dict(row)


def list_aps_breakdown_ranges(database_path: str | Path, before_date: str) -> list[tuple[str, str]]:
    """Lista rangos cerrados ya consultados para actualizar sus capturas."""
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT start_date, end_date FROM aps_breakdown_range_cache WHERE end_date < ? ORDER BY updated_at, start_date, end_date",
            (before_date,),
        ).fetchall()
    return [(row["start_date"], row["end_date"]) for row in rows]


def load_oee_breakdown(database_path: str | Path, selected_date: str, selected_month: str) -> dict | None:
    """Reconstruye el payload OEE desde SQLite para evitar consultas repetitivas."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT selected_month, period_key, percent, minutes, frequency, total_product_count,
                   top_reasons_json, period_error,
                   source_status, source_detail,
                   target_percent, target_status, target_detail
            FROM oee_breakdown_cache
            WHERE selected_date = ? AND selected_month = ?
            """,
            (selected_date, selected_month),
        ).fetchall()
    if not rows:
        return None
    by_period = {row["period_key"]: row for row in rows}
    required = {"Noche", "Mañana", "Tarde", "all", "monthly"}
    if not required.issubset(by_period):
        return None
    first = rows[0]
    return {
        "status": first["source_status"],
        "detail": first["source_detail"],
        "daily_by_shift": {
            shift: _oee_period_from_row(by_period[shift])
            for shift in ("Noche", "Mañana", "Tarde", "all")
        },
        "monthly": _oee_period_from_row(by_period["monthly"]),
        "month": first["selected_month"],
        "target": {
            "percent": first["target_percent"],
            "status": first["target_status"],
            "detail": first["target_detail"],
        },
    }


def list_oee_daily_breakdowns(
    database_path: str | Path, start_date: str, end_date: str
) -> dict[str, dict[str, dict]]:
    """Devuelve snapshots APS diarios por franja dentro de un período inclusive."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT selected_date, period_key, percent, minutes, frequency, total_product_count,
                   top_reasons_json, period_error
            FROM oee_breakdown_cache
            WHERE selected_date BETWEEN ? AND ?
              AND period_key IN ('Noche', 'Mañana', 'Tarde')
            ORDER BY selected_date, updated_at
            """,
            (start_date, end_date),
        ).fetchall()
    periods_by_date: dict[str, dict[str, dict]] = {}
    for row in rows:
        periods_by_date.setdefault(row["selected_date"], {})[row["period_key"]] = _oee_period_from_row(row)
    return periods_by_date


def sum_oee_event_frequency(
    database_path: str | Path, start_date: str, end_date: str
) -> int:
    """Suma la frecuencia APS diaria total, sin duplicar turnos por fecha."""
    with connect(database_path) as connection:
        row = connection.execute(
            """
            SELECT COALESCE(SUM(frequency), 0) AS frequency
            FROM oee_breakdown_cache
            WHERE selected_date BETWEEN ? AND ?
              AND period_key = 'all'
            """,
            (start_date, end_date),
        ).fetchone()
    return int(row["frequency"] or 0)


def sum_oee_lost_minutes(
    database_path: str | Path, start_date: str, end_date: str
) -> float:
    """Suma los minutos perdidos APS diarios, sin duplicar turnos por fecha."""
    with connect(database_path) as connection:
        row = connection.execute(
            """
            SELECT COALESCE(SUM(minutes), 0) AS minutes
            FROM oee_breakdown_cache
            WHERE selected_date BETWEEN ? AND ?
              AND period_key = 'all'
            """,
            (start_date, end_date),
        ).fetchone()
    return round(float(row["minutes"] or 0), 2)


def aggregate_oee_daily_breakdowns(
    database_path: str | Path, start_date: str, end_date: str
) -> dict | None:
    """Consolida franjas APS diarias cuando el acumulado mensual no está disponible."""
    periods_by_date = list_oee_daily_breakdowns(database_path, start_date, end_date)
    periods = [period for daily_periods in periods_by_date.values() for period in daily_periods.values()]
    if not periods:
        return None
    reasons: dict[tuple[str, str], dict] = {}
    for period in periods:
        for reason in period["top_reasons"]:
            key = (str(reason.get("machine", "")), str(reason.get("reason", "")))
            entry = reasons.get(key)
            if entry is None:
                entry = {**reason, "minutes": 0.0, "frequency": 0}
                if "lost_production" in entry:
                    entry["lost_production"] = 0.0
                reasons[key] = entry
            reason_minutes = float(reason.get("minutes") or 0)
            reason_frequency = int(reason.get("frequency") or 0)
            entry["minutes"] += reason_minutes
            entry["frequency"] += reason_frequency
            if "lost_production" in reason:
                entry["lost_production"] = entry.get("lost_production", 0.0) + float(
                    reason.get("lost_production") or 0
                )
            breakdown_percent = float(reason.get("breakdown_percent") or 0)
            if breakdown_percent > 0 and reason_minutes > 0:
                entry["_breakdown_denominator"] = entry.get("_breakdown_denominator", 0.0) + reason_minutes * 100 / breakdown_percent
            frequency_percent = float(reason.get("frequency_percent") or 0)
            if frequency_percent > 0 and reason_frequency > 0:
                entry["_frequency_denominator"] = entry.get("_frequency_denominator", 0.0) + reason_frequency * 100 / frequency_percent
    for entry in reasons.values():
        breakdown_denominator = entry.pop("_breakdown_denominator", 0.0)
        if breakdown_denominator:
            entry["breakdown_percent"] = round(entry["minutes"] * 100 / breakdown_denominator, 2)
        frequency_denominator = entry.pop("_frequency_denominator", 0.0)
        if frequency_denominator:
            entry["frequency_percent"] = round(entry["frequency"] * 100 / frequency_denominator, 2)
        if "lost_production" in entry:
            entry["lost_production"] = round(entry["lost_production"], 2)
    minutes = sum(float(period["minutes"]) for period in periods)
    denominators = [
        float(period["minutes"]) * 100 / float(period["percent"])
        for period in periods
        if float(period["percent"]) > 0
    ]
    return {
        "percent": round(minutes * 100 / sum(denominators), 2) if denominators else 0,
        "minutes": round(minutes, 2),
        "frequency": sum(int(period["frequency"]) for period in periods),
        "total_product_count": sum(int(period["total_product_count"]) for period in periods),
        "top_reasons": sorted(reasons.values(), key=lambda reason: reason["minutes"], reverse=True),
        "error": "APS mensual no disponible; consolidado diario desde caché local.",
    }


def _oee_cache_row(
    selected_date: str,
    selected_month: str,
    period_key: str,
    period: dict,
    source_status: str,
    source_detail: str,
    target: dict,
) -> dict:
    """Normaliza un período OEE al formato de fila SQLite."""
    return {
        "selected_date": selected_date,
        "selected_month": selected_month,
        "period_key": period_key,
        "percent": float(period.get("percent") or 0),
        "minutes": float(period.get("minutes") or 0),
        "frequency": int(period.get("frequency") or 0),
        "total_product_count": int(period.get("total_product_count") or 0),
        "top_reasons_json": json.dumps(period.get("top_reasons", []), ensure_ascii=True),
        "period_error": period.get("error"),
        "source_status": source_status,
        "source_detail": source_detail,
        "target_percent": target.get("percent"),
        "target_status": target.get("status", "unavailable"),
        "target_detail": target.get("detail", "Objetivo no disponible."),
    }


def _oee_period_from_row(row: sqlite3.Row) -> dict:
    """Convierte una fila de caché en la estructura consumida por el frontend."""
    try:
        reasons = json.loads(row["top_reasons_json"] or "[]")
        if not isinstance(reasons, list):
            reasons = []
    except (TypeError, json.JSONDecodeError):
        reasons = []
    return {
        "percent": float(row["percent"] or 0),
        "minutes": float(row["minutes"] or 0),
        "frequency": int(row["frequency"] or 0),
        "total_product_count": int(row["total_product_count"] or 0),
        "top_reasons": reasons,
        "error": row["period_error"],
    }


def list_oee_monthly_history(database_path: str | Path, year: str) -> list[dict]:
    """Devuelve el último acumulado APS disponible de cada mes del año."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
                 SELECT current.selected_month, current.percent, current.minutes, current.frequency,
                         current.total_product_count, current.top_reasons_json, current.period_error,
                         current.target_percent
            FROM oee_breakdown_cache AS current
            WHERE current.period_key = 'monthly'
              AND substr(current.selected_month, 1, 4) = ?
                            AND current.rowid = (
                                    SELECT candidate.rowid
                                    FROM oee_breakdown_cache AS candidate
                                    WHERE candidate.selected_month = current.selected_month
                                        AND candidate.period_key = 'monthly'
                                    ORDER BY CASE WHEN candidate.minutes > 0 THEN 1 ELSE 0 END DESC,
                                                     candidate.selected_date DESC
                                    LIMIT 1
                            )
            ORDER BY current.selected_month
            """,
            (year,),
        ).fetchall()
    history = [
        {
            **dict(row),
            "top_reasons": _oee_period_from_row(row)["top_reasons"],
        }
        for row in rows
    ]
    for period in history:
        if period["top_reasons"]:
            continue
        month_start = date.fromisoformat(f"{period['selected_month']}-01")
        next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        daily_summary = aggregate_oee_daily_breakdowns(
            database_path, month_start.isoformat(), (next_month - timedelta(days=1)).isoformat()
        )
        if daily_summary:
            period["top_reasons"] = daily_summary["top_reasons"]
    return history


def has_oee_month_closure(database_path: str | Path, month: str) -> bool:
    """Indica si el acumulado APS del mes ya se consolidó después de su cierre."""
    with connect(database_path) as connection:
        return connection.execute(
            "SELECT 1 FROM oee_month_closures WHERE selected_month = ?", (month,)
        ).fetchone() is not None


def mark_oee_month_closure(database_path: str | Path, month: str) -> None:
    """Marca un mes APS como consolidado tras obtener su acumulado final."""
    with connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO oee_month_closures (selected_month)
            VALUES (?)
            ON CONFLICT(selected_month) DO UPDATE SET closed_at = datetime('now')
            """,
            (month,),
        )


def list_open_sap_orders_by_author(database_path: str | Path, month: str) -> list[dict]:
    """Agrupa las órdenes exportadas con el filtro Concluido desmarcado."""
    orders = list_open_sap_orders(database_path, month)
    counts: dict[str, int] = {}
    for order in orders:
        author = order["author"]
        counts[author] = counts.get(author, 0) + 1
    return [
        {"author": author, "count": count}
        for author, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def list_open_sap_orders(database_path: str | Path, month: str) -> list[dict]:
    """Devuelve el detalle mensual de órdenes exportadas sin Concluido."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT sap_order, occurred_at, detail
            FROM sap_open_orders
            WHERE substr(occurred_at, 7, 4) || '-' || substr(occurred_at, 4, 2) = ?
            ORDER BY occurred_at DESC, sap_order
            """,
            (month,),
        ).fetchall()
        aliases = {
            row["alias"]: row["user_id"]
            for row in connection.execute("SELECT alias, user_id FROM sap_user_aliases").fetchall()
        }
    return [{**dict(row), "author": _canonical_sap_author(row["detail"], aliases)} for row in rows]


def list_open_sap_orders_annual(database_path: str | Path, year: str) -> dict:
    """Agrupa por autor las abiertas y conserva los meses aún no exportados."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT sap_order, occurred_at, detail
            FROM sap_open_orders
            WHERE substr(occurred_at, 7, 4) = ?
            """,
            (year,),
        ).fetchall()
        exported_months = {
            row["selected_month"]
            for row in connection.execute(
                "SELECT selected_month FROM sap_open_order_exports WHERE substr(selected_month, 1, 4) = ?",
                (year,),
            ).fetchall()
        }
        aliases = {
            row["alias"]: row["user_id"]
            for row in connection.execute("SELECT alias, user_id FROM sap_user_aliases").fetchall()
        }
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        month = f"{row['occurred_at'][6:10]}-{row['occurred_at'][3:5]}"
        author = _canonical_sap_author(row["detail"], aliases)
        counts.setdefault(author, {})[month] = counts.setdefault(author, {}).get(month, 0) + 1
    months = [f"{year}-{month:02d}" for month in range(1, 13)]
    authors = [
        {
            "author": author,
            "total": sum(month_counts.values()),
            "months": [
                {"month": month, "count": month_counts.get(month, 0), "available": month in exported_months}
                for month in months
            ],
        }
        for author, month_counts in counts.items()
    ]
    return {"authors": sorted(authors, key=lambda item: (-item["total"], item["author"])), "exported_months": sorted(exported_months)}


def _sap_author(detail: object) -> str:
    """Extrae el ID corporativo que Semáforo registra entre paréntesis."""
    text = " ".join(str(detail or "").split())
    match = re.search(r"\(([A-Z]{2}\d{4,8})\)", text, flags=re.IGNORECASE)
    return match.group(1).upper() if match else (text or "No identificado")


def _canonical_sap_author(detail: object, aliases: dict[str, str]) -> str:
    """Convierte abreviaturas del Semáforo al usuario SAP del catálogo de integrantes."""
    author = _sap_author(detail)
    if re.fullmatch(r"(?:AC|AA)\d{4,8}", author):
        return author
    key = _author_key(author)
    if key in aliases:
        return aliases[key]
    matches = {user_id for alias, user_id in aliases.items() if alias.startswith(key)}
    return matches.pop() if len(matches) == 1 else author


def _roster_aliases(user_id: str, name: str) -> set[str]:
    """Crea las variantes habituales nombre.apellido usadas en Semáforo."""
    words = [_author_key(word) for word in name.split() if _author_key(word)]
    if not words:
        return {_author_key(user_id)}
    first_name = words[0]
    last_name = words[-1]
    return {
        _author_key(user_id),
        _author_key(name),
        f"{first_name[0]}{last_name}",
        f"{first_name}{last_name}",
    }


def _author_key(value: object) -> str:
    """Normaliza letras para comparar nombres con o sin puntos, espacios o tildes."""
    normalized = unicodedata.normalize("NFD", str(value or ""))
    return "".join(character for character in normalized.upper() if character.isascii() and character.isalnum())


def has_open_sap_order_export(database_path: str | Path, month: str) -> bool:
    """Indica si ya se exportó Semáforo con Concluido desmarcado para el mes."""
    with connect(database_path) as connection:
        return connection.execute(
            "SELECT 1 FROM sap_open_order_exports WHERE selected_month = ?", (month,)
        ).fetchone() is not None


def list_open_sap_order_export_months(database_path: str | Path, year: str) -> list[str]:
    """Lista meses con exportación Semáforo de órdenes no concluidas."""
    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT selected_month FROM sap_open_order_exports
            WHERE substr(selected_month, 1, 4) = ?
            ORDER BY selected_month
            """,
            (year,),
        ).fetchall()
    return [row["selected_month"] for row in rows]