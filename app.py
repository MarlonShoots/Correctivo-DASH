"""Aplicación web del dashboard de mantenimiento correctivo de Área Build.

Este módulo configura Flask, expone la API consumida por el navegador y
coordina las fuentes SAP, OEE, REDTAG y el catálogo de subsistemas GDM.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time
from collections import Counter
from datetime import date, datetime, time as clock_time, timedelta
from functools import wraps
from pathlib import Path
from threading import Lock
from urllib.error import URLError
from xml.etree import ElementTree

from flask import Flask, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

try:
    from waitress import serve as waitress_serve
except ImportError:  # pragma: no cover - fallback for local environments without waitress
    waitress_serve = None

import database
from oee_source import (
    SHIFT_WINDOWS,
    enrich_hyperdrive_status,
    load_breakdown_lost_production,
    load_hyperdrive_status,
    load_oee_breakdown_range,
    load_oee_breakdowns,
)
from redtag_source import DEFAULT_REDTAG_ASSIGNMENT_URL, DEFAULT_REDTAG_DETAIL_URL
from sources import extract_sap_author, sap_shift_for_timestamp
from subsystems import load_hf_asset_tree, load_subsystem_catalog, normalize_hf_machine, normalize_subsystem_code
import reliability


TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
SAP_ALLOWED_AREAS = frozenset({"TBM"})


def create_app(test_config: dict | None = None) -> Flask:
    """Construye y configura la aplicación Flask y todos sus endpoints.

    ``test_config`` permite sustituir rutas y servicios durante las pruebas sin
    modificar la configuración usada en producción.
    """
    app = Flask(__name__, instance_relative_config=True)
    secret_key_path = Path(app.instance_path) / "session.key"
    # Las URL corporativas pueden reemplazarse mediante variables de entorno.
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path) / "correctivo_hf.sqlite3"),
        REPORT_DIRECTORY=str(Path(__file__).parent),
        SAP_REPORT_URL=os.getenv("SAP_REPORT_URL", "http://cl01sv34a:8050/reporte/{date}"),
        OEE_BREAKDOWN_URL=os.getenv(
            "OEE_BREAKDOWN_URL",
            "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
            "DowntimeSummaryByReportGroup/DowntimeSummaryByReportGroup.EditGrid/EditGrid/DataSource/loadDataId",
        ),
        OEE_BREAKDOWN_DETAIL_URL=os.getenv(
            "OEE_BREAKDOWN_DETAIL_URL",
            "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/all_areas/counts/Reports/"
            "DowntimeReasonAndMachineCrosstab/Downtime_Reason_and_Machine_Crosstab.Crosstab/"
            "CrossTab/DataSource/DS1",
        ),
        BREAKDOWN_TARGET_URL=os.getenv(
            "BREAKDOWN_TARGET_URL",
            "http://10.107.194.72/ingenieria/static/phpscripts/mysql/Eng_Dashboard/zfdata_targets.php",
        ),
        HYPERDRIVE_URL=os.getenv(
            "HYPERDRIVE_URL",
            "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/MachineSpecSystem/Reports/"
            "PLC_Param_Vals_In_Use_Comparison/PLC_Param_Vals_In_Use_Comparison.CrossTab/"
            "CrossTab/DataSource/DS1?ARG_ROW=DESCRIPTION;&ARG_PARAM_TYPE=ACTIVE_ALL&"
            "ARG_COLUMN=MACH_NAME;&ARG_SPEC_TYPE=HFPLT4&ARG_DATA=PARM_VALUE;MAX_VALUE;MIN_VALUE;&"
            "ARG_PARAM_GROUP=Hiperdrive&ARG_LANG=ENG&ARG_LANGUAGE_CD=en&ARG_UNIT_TYPE=DISPLAY",
        ),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        SAP_BACKUP_LOOKBACK_DAYS=max(1, int(os.getenv("SAP_BACKUP_LOOKBACK_DAYS", "7"))),
        SAP_BACKUP_ALERT_HOURS=max(1, int(os.getenv("SAP_BACKUP_ALERT_HOURS", "30"))),
        REDTAG_DETAIL_URL=os.getenv(
            "REDTAG_DETAIL_URL",
            DEFAULT_REDTAG_DETAIL_URL,
        ),
        REDTAG_ASSIGNMENT_URL=os.getenv(
            "REDTAG_ASSIGNMENT_URL",
            DEFAULT_REDTAG_ASSIGNMENT_URL,
        ),
        ESTIMATED_TIRES_PER_MINUTE=0.7959,
        ESTIMATED_TIRE_CYCLE_TIME_SECONDS=75.389,
        ESTIMATED_TIRE_SOURCE="APS · Agosto 2026 · 405,375 ciclos válidos",
        GREEN_TIRE_GT_UNIT_COST_USD=44.22,
        SUBSYSTEM_WORKBOOK=str(Path(__file__).parent / "Base de datos GDM.xlsx"),
        SECRET_KEY=_load_or_create_secret(secret_key_path),
        ADMIN_USERNAME=os.getenv("ADMIN_USERNAME", "AC14790"),
        SYNC_PROCESS_TIMEOUT_SECONDS=max(60, int(os.getenv("SYNC_PROCESS_TIMEOUT_SECONDS", "900"))),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
    )
    if test_config:
        app.config.update(test_config)

    database.initialize(app.config["DATABASE"])
    # El catálogo se carga una sola vez al iniciar porque el Excel es estático.
    hf_asset_tree = load_hf_asset_tree(app.config["SUBSYSTEM_WORKBOOK"])
    sap_stations = sorted({hierarchy[0] for hierarchy in load_subsystem_catalog(app.config["SUBSYSTEM_WORKBOOK"]).values()})
    # Guarda únicamente marcas de tiempo recientes por dirección IP.
    login_attempts: dict[str, list[float]] = {}
    sync_process: subprocess.Popen | None = None
    sync_state = {"status": "idle", "detail": "Aún no se ha solicitado una sincronización RFC."}
    damage_sync_process: subprocess.Popen | None = None
    damage_sync_started = 0.0
    damage_sync_lock = Lock()

    def admin_required(view):
        """Protege una vista para que solo acepte la sesión administrativa."""
        @wraps(view)
        def protected(*args, **kwargs):
            """Comprueba la identidad guardada en la cookie de sesión."""
            if session.get("admin_username") != app.config["ADMIN_USERNAME"]:
                return _error("Se requiere una sesión de administración."), 401
            return view(*args, **kwargs)

        return protected

    @app.get("/")
    def index():
        """Entrega la plantilla principal del dashboard."""
        return render_template("index.html")

    @app.get("/favicon.ico")
    def favicon():
        """Evita 404 cuando el navegador solicita favicon en entorno local."""
        return "", 204

    @app.post("/api/sync")
    def sync_cached_sources():
        """Inicia una sincronización RFC que actualiza SQLite sin bloquear el dashboard."""
        nonlocal sync_process, sync_state
        if sync_process and sync_process.poll() is None:
            return _error("Ya hay una sincronización en curso."), 409
        payload, error = _json_payload()
        if error:
            return error
        selected_date = str(payload.get("date", date.today().isoformat()))
        current_shift_only = bool(payload.get("current_shift_only", False))
        if not _valid_date(selected_date):
            return _error("La fecha debe usar el formato YYYY-MM-DD."), 400
        if date.fromisoformat(selected_date) > date.today():
            return _error("No se puede exportar una fecha futura."), 400
        rfc_python = Path(__file__).parent / ".venv-rfc" / "Scripts" / "python.exe"
        if not rfc_python.is_file():
            return _error("No se encontró el intérprete RFC para actualizar SAP."), 500
        try:
            sync_process = subprocess.Popen(
                [
                    str(rfc_python), str(Path(__file__).parent / "sync_sources.py"), "--date", selected_date,
                    *( ["--current-shift-only"] if current_shift_only else [] ),
                ],
                cwd=Path(__file__).parent,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except OSError as error:
            return _error(f"No se pudo iniciar la sincronización: {error}"), 500
        sync_state = {
            "status": "running",
            "date": selected_date,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "detail": "Actualizando órdenes SAP mediante RFC.",
        }
        return jsonify(status="started", detail="Sincronización RFC iniciada; los datos se guardarán en SQLite."), 202

    @app.get("/api/sync/status")
    def sync_status():
        """Expone el resultado verificable de la última sincronización RFC."""
        nonlocal sync_state
        if not sync_process:
            return jsonify(running=False, **sync_state)
        return_code = sync_process.poll()
        if return_code is None:
            started_at = datetime.fromisoformat(sync_state["started_at"])
            elapsed_seconds = (datetime.now() - started_at).total_seconds()
            if elapsed_seconds >= app.config["SYNC_PROCESS_TIMEOUT_SECONDS"]:
                sync_process.kill()
                sync_process.communicate()
                sync_state = {
                    **sync_state,
                    "status": "failed",
                    "finished_at": datetime.now().isoformat(timespec="seconds"),
                    "detail": "La actualización RFC superó el tiempo máximo permitido.",
                }
                return jsonify(running=False, **sync_state)
            return jsonify(running=True, **sync_state)
        if sync_state["status"] == "running":
            sync_process.communicate()
            sync_state = {
                **sync_state,
                "status": "succeeded" if return_code == 0 else "failed",
                "finished_at": datetime.now().isoformat(timespec="seconds"),
                "detail": "RFC actualizó SQLite correctamente." if return_code == 0 else "La actualización RFC finalizó con error.",
            }
        return jsonify(running=False, **sync_state)

    @app.get("/api/dashboard")
    def dashboard():
        """Reúne los snapshots locales de SAP, OEE y REDTAG solicitados."""
        selected_date = request.args.get("date", date.today().isoformat())
        if not _valid_date(selected_date):
            return _error("La fecha debe usar el formato YYYY-MM-DD."), 400
        redtag_month = request.args.get("redtag_month", selected_date[:7])
        if not _valid_month(redtag_month, allow_year=True):
            return _error("El período REDTAG debe usar YYYY-MM o YYYY y no puede ser futuro."), 400
        shifts = database.list_shifts(app.config["DATABASE"])
        technicians = database.list_technicians(app.config["DATABASE"])
        daily_schedule = database.list_operational_turns_for_aps_dates(
            app.config["DATABASE"], selected_date, selected_date
        )[selected_date]
        # Permite asociar cierres tanto por ID SAP como por nombre histórico.
        technician_shifts = {}
        technician_names = {}
        for technician in technicians:
            if technician["enabled"]:
                technician_shifts[_technician_key(technician["employee_id"])] = technician["shift_name"]
                technician_shifts[_technician_key(technician["name"])] = technician["shift_name"]
            technician_names[_technician_key(technician["employee_id"])] = technician["name"]
        is_redtag_year = len(redtag_month) == 4
        monthly_redtags = database.list_closed_redtags_month(app.config["DATABASE"], redtag_month)
        if is_redtag_year:
            redtag_source = {
                "status": "local",
                "kind": "sqlite-history",
                "detail": "Histórico SQLite anual REDTAG.",
            }
        else:
            redtag_source = {
                "status": "local" if monthly_redtags else "unavailable",
                "kind": "sqlite",
                "detail": "Cache SQLite mensual REDTAG.",
            }
        redtag_dates = [redtag["closed_at"][:10] for redtag in monthly_redtags]
        redtag_schedule = (
            database.list_operational_turns_for_aps_dates(
                app.config["DATABASE"], min(redtag_dates), max(redtag_dates)
            )
            if redtag_dates else {}
        )
        for redtag in monthly_redtags:
            technician_key = _technician_key(redtag.get("technician_id") or redtag["technician"])
            redtag["user_close"] = redtag.get("technician_id") or redtag["technician"]
            redtag["technician"] = technician_names.get(technician_key, redtag["technician"])
            sap_shift = sap_shift_for_timestamp(redtag["closed_at"])
            configured_shift = technician_shifts.get(technician_key, "PM")
            redtag["shift"] = (
                redtag_schedule.get(redtag["closed_at"][:10], {}).get(sap_shift, "Sin asignar")
                if configured_shift in {"A", "B", "C", "D"} else "PM"
            )
        assignment_cards = database.list_redtag_assignment_cards(
            app.config["DATABASE"], selected_date
        )
        directory_user_names = database.list_redtag_directory_user_names(app.config["DATABASE"])
        assignment_source = {
            "status": "local" if assignment_cards else "unavailable",
            "kind": "sqlite",
            "detail": "Cache SQLite de asignaciones REDTAG activas.",
        }
        for card in assignment_cards:
            technician_key = _technician_key(card["assigned_to"])
            card["technician"] = technician_names.get(
                technician_key, directory_user_names.get(technician_key, card["assigned_to"])
            )
            card["shift"] = technician_shifts.get(technician_key, "PM")
        # ``tabla_dash.php`` ya excluye las tarjetas cerradas en el snapshot vigente.
        active_assignment_cards = assignment_cards
        assigned_redtags = [redtag for redtag in monthly_redtags if redtag["shift"] != "Sin asignar"]
        other_redtags = [redtag for redtag in monthly_redtags if redtag["shift"] == "Sin asignar"]
        redtags = [redtag for redtag in assigned_redtags if redtag["closed_at"][:10] == selected_date]
        open_redtags = [
            redtag for redtag in assigned_redtags
            if not redtag.get("sap_notification") and not redtag.get("sap_order")
        ]

        orders = database.list_sap_orders(app.config["DATABASE"], selected_date)
        historical_month = database.has_sap_history_month(app.config["DATABASE"], selected_date[:7])
        if historical_month:
            sap_source = {
                "status": "local",
                "kind": "sqlite-history",
                "detail": "Histórico SAP consolidado en SQLite.",
            }
        elif orders:
            sap_source = {
                "status": "local",
                "kind": "sqlite",
                "detail": "Cache SQLite diario SAP.",
            }
        else:
            sap_source = {
                "status": "unavailable",
                "kind": "sqlite",
                "detail": "Aún no hay snapshot SAP local para esta fecha.",
            }
        # El reporte SAP usa fecha chilena; la API devuelve el turno ya resuelto.
        orders = [
            order for order in orders
            if order["area"] in SAP_ALLOWED_AREAS and not database.is_excluded_tbm_order(order.get("sap_order"))
        ]
        sap_user_names = database.list_sap_user_names(app.config["DATABASE"])
        sap_user_names.update(database.list_sap_author_directory_names(app.config["DATABASE"]))
        for order in orders:
            try:
                occurred_at = datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M").isoformat()
                order["sap_shift"] = _sap_shift_from_definition(order.get("shift_definition")) or sap_shift_for_timestamp(occurred_at) or "Sin asignar"
            except ValueError:
                occurred_at = ""
                order["sap_shift"] = "Sin asignar"
            order["author"] = extract_sap_author(order["detail"])
            order["author_name"] = sap_user_names.get(order["author"].upper(), "")
            order["assigned_shift"] = _extract_sap_turno(order["detail"]) or daily_schedule.get(order["sap_shift"])
            order["redtag_shift"] = order["assigned_shift"] or "Sin asignar"
        shift_counts = Counter(redtag["shift"] for redtag in assigned_redtags)
        daily_shift_counts = Counter(redtag["shift"] for redtag in redtags)
        technician_counts = Counter(redtag["technician"] for redtag in assigned_redtags)
        technician_counts_by_shift = {
            shift["name"]: dict(
                Counter(
                    redtag["technician"]
                    for redtag in assigned_redtags
                    if redtag["shift"] == shift["name"]
                )
            )
            for shift in shifts
        }
        performance_by_technician = {
            technician["employee_id"]: {
                "technician": technician["name"],
                "shift": technician["shift_name"],
                "assigned": 0,
                "closed": 0,
            }
            for technician in technicians
            if technician["enabled"]
        }
        for card in active_assignment_cards:
            performance = performance_by_technician.get(card["assigned_to"])
            if performance:
                performance["assigned"] += 1
        for redtag in assigned_redtags:
            user_close = _technician_key(redtag.get("user_close"))
            performance = performance_by_technician.get(user_close)
            if (performance and redtag.get("sap_notification") and redtag.get("sap_order")
                    and not database.is_excluded_tbm_order(redtag["sap_order"])):
                performance["closed"] += 1
        technician_performance = sorted(
            performance_by_technician.values(), key=lambda item: (item["shift"], item["technician"])
        )
        # APS siempre pertenece al mes de la fecha del tablero; REDTAG puede filtrarse por otro mes.
        oee_month = selected_date[:7]
        oee_breakdown = database.load_oee_breakdown(app.config["DATABASE"], selected_date, oee_month)
        if oee_breakdown:
            oee_breakdown["status"] = "local"
            oee_breakdown["detail"] = "Cache SQLite OEE/APS diario y mensual."
        else:
            oee_breakdown = _empty_oee_breakdown(oee_month)
        monthly_breakdown = oee_breakdown["monthly"]
        if not monthly_breakdown.get("minutes") and monthly_breakdown.get("error"):
            cached_monthly = database.aggregate_oee_daily_breakdowns(
                app.config["DATABASE"], f"{oee_month}-01", selected_date
            )
            if cached_monthly:
                oee_breakdown["monthly"] = cached_monthly
                oee_breakdown["detail"] = (
                    "APS mensual no disponible; acumulado consolidado desde caché diaria local."
                )
        sap_shift_breakdown = _map_aps_breakdown_to_sap_turns(
            orders, oee_breakdown, shifts, daily_schedule
        )
        oee_total_product_count_by_shift = {
            shift_name: oee_breakdown["daily_by_shift"].get(shift_name, {}).get("total_product_count", 0)
            for shift_name in ("Noche", "Mañana", "Tarde", "all")
        }
        hyperdrive = database.load_hyperdrive_status(app.config["DATABASE"])
        if hyperdrive is None:
            hyperdrive = {
                "status": "unavailable",
                "detail": "Sin lecturas Hiperdrive disponibles en caché.",
                "rows": [],
            }
        else:
            current = hyperdrive["snapshot_key"][:10] == date.today().isoformat()
            detail = "Lectura APS de hoy." if current else "Última lectura disponible; no actualizada hoy."
            hyperdrive = {**hyperdrive, "status": "local", "detail": detail}
        hyperdrive["rows"] = enrich_hyperdrive_status(hyperdrive.get("rows", []))
        sap_backup = _sap_backup_health(
            app.config["DATABASE"],
            date.today(),
            app.config["SAP_BACKUP_LOOKBACK_DAYS"],
            app.config["SAP_BACKUP_ALERT_HOURS"],
        )
        return jsonify(
            date=selected_date,
            shifts=shifts,
            technicians=technicians,
            breakdown_target_percent=database.get_breakdown_target_percent(app.config["DATABASE"]),
            sap_user_names=sap_user_names,
            sap_orders=orders,
            redtags=[_redtag_for_dashboard(redtag) for redtag in assigned_redtags],
            other_redtags=[_redtag_for_dashboard(redtag) for redtag in other_redtags],
            redtag_assignment_cards=active_assignment_cards,
            oee_breakdown=oee_breakdown,
            aps_machines=sorted({machine for machine, _ in hf_asset_tree}),
            hyperdrive=hyperdrive,
            sap_shift_breakdown=sap_shift_breakdown,
            oee_breakdown_history=database.list_oee_monthly_history(
                app.config["DATABASE"], selected_date[:4]
            ),
            sap_monthly_max_downtime=database.list_sap_monthly_max_downtime(
                app.config["DATABASE"], selected_date[:4]
            ),
            production_loss_estimate={
                "tires_per_minute": app.config["ESTIMATED_TIRES_PER_MINUTE"],
                "cycle_time_seconds": app.config["ESTIMATED_TIRE_CYCLE_TIME_SECONDS"],
                "source": app.config["ESTIMATED_TIRE_SOURCE"],
                "tire_unit_cost_usd": app.config["GREEN_TIRE_GT_UNIT_COST_USD"],
            },
            sap_backup=sap_backup,
            sap_export=database.sap_export_status_for_day(app.config["DATABASE"], selected_date),
            metrics={
                "sap_orders": len(orders),
                "sap_downtime": sum(order["downtime"] for order in orders),
                "sap_work": round(sum(order.get("work", 0) for order in orders), 2),
                "redtags_closed": len(assigned_redtags),
                "redtags_closed_unassigned": len(other_redtags),
                "redtags_by_shift": dict(shift_counts),
                "redtags_open": len(open_redtags),
                "redtags_open_by_shift": dict(Counter(redtag["shift"] for redtag in open_redtags)),
                "redtags_closed_daily": len(redtags),
                "redtags_daily_by_shift": dict(daily_shift_counts),
                "closures_by_technician": dict(technician_counts),
                "closures_by_technician_by_shift": technician_counts_by_shift,
                "redtag_technician_performance": technician_performance,
                "redtag_month": redtag_month,
                "oee_total_product_count_by_shift": oee_total_product_count_by_shift,
            },
            sources={
                "sap": sap_source,
                "redtag": redtag_source,
                "redtag_assignments": assignment_source,
                "oee": {"status": oee_breakdown["status"], "detail": oee_breakdown["detail"]},
                "hyperdrive": {"status": hyperdrive["status"], "detail": hyperdrive["detail"]},
            },
        )

    @app.get("/api/shifts")
    def shifts():
        """Devuelve la configuración vigente de turnos REDTAG."""
        return jsonify(database.list_shifts(app.config["DATABASE"]))

    @app.get("/api/production-loss")
    def production_loss():
        """Devuelve unidades perdidas APS para el turno SAP solicitado."""
        selected_date = request.args.get("date", date.today().isoformat())
        shift_name = request.args.get("shift", "")
        if not _valid_date(selected_date):
            return _error("La fecha debe usar el formato YYYY-MM-DD."), 400
        if shift_name not in {"Noche", "Mañana", "Tarde"}:
            return _error("El turno debe ser Noche, Mañana o Tarde."), 400
        start_time, end_time = SHIFT_WINDOWS[shift_name]
        selected_day = date.fromisoformat(selected_date)
        start_day = selected_day - timedelta(days=1) if end_time <= start_time else selected_day
        return jsonify(load_breakdown_lost_production(
            datetime.combine(start_day, start_time), datetime.combine(selected_day, end_time)
        ))

    @app.get("/api/technicians")
    def technicians():
        """Devuelve técnicos y el turno REDTAG asignado a cada uno."""
        return jsonify(database.list_technicians(app.config["DATABASE"]))

    @app.get("/api/admin/status")
    def admin_status():
        """Indica si el administrador existe y si la sesión está autenticada."""
        return jsonify(
            configured=database.administrator_exists(app.config["DATABASE"]),
            authenticated=session.get("admin_username") == app.config["ADMIN_USERNAME"],
            allowed_username=app.config["ADMIN_USERNAME"],
        )

    @app.post("/api/admin/setup")
    def admin_setup():
        """Crea la contraseña del administrador durante el primer acceso."""
        if database.administrator_exists(app.config["DATABASE"]):
            return _error("La administración ya fue configurada."), 409
        payload, error = _json_payload()
        if error:
            return error
        username = str(payload.get("username", "")).strip().upper()
        password = str(payload.get("password", ""))
        if username != app.config["ADMIN_USERNAME"]:
            return _error("Credenciales no válidas."), 401
        if not 12 <= len(password) <= 128:
            return _error("La contraseña debe tener entre 12 y 128 caracteres."), 400
        database.create_administrator(
            app.config["DATABASE"], username, generate_password_hash(password, method="scrypt")
        )
        session.clear()
        session["admin_username"] = username
        return jsonify(authenticated=True, username=username), 201

    @app.post("/api/admin/login")
    def admin_login():
        """Inicia sesión y limita a cinco intentos fallidos cada cinco minutos."""
        client_key = request.remote_addr or "local"
        now = time.monotonic()
        attempts = [attempt for attempt in login_attempts.get(client_key, []) if now - attempt < 300]
        if len(attempts) >= 5:
            return _error("Demasiados intentos. Espere cinco minutos."), 429
        payload, error = _json_payload()
        if error:
            return error
        username = str(payload.get("username", "")).strip().upper()
        password = str(payload.get("password", ""))
        administrator = database.get_administrator(app.config["DATABASE"], username)
        if (
            username != app.config["ADMIN_USERNAME"]
            or not administrator
            or not check_password_hash(administrator["password_hash"], password)
        ):
            attempts.append(now)
            login_attempts[client_key] = attempts
            return _error("Credenciales no válidas."), 401
        login_attempts.pop(client_key, None)
        session.clear()
        session["admin_username"] = username
        return jsonify(authenticated=True, username=username)

    @app.post("/api/admin/logout")
    def admin_logout():
        """Elimina todos los datos de la sesión administrativa actual."""
        session.clear()
        return jsonify(authenticated=False)

    @app.post("/api/operational-schedule/import")
    @admin_required
    def import_operational_schedule():
        """Importa un calendario 6x2 Excel validado desde Administración."""
        uploaded_file = request.files.get("calendar")
        if not uploaded_file or not uploaded_file.filename:
            return _error("Seleccione un archivo Excel de calendario."), 400
        if not uploaded_file.filename.lower().endswith(".xlsx"):
            return _error("El calendario debe ser un archivo .xlsx."), 400
        content = uploaded_file.read()
        if not content:
            return _error("El archivo de calendario está vacío."), 400
        try:
            result = database.import_operational_schedule_workbook(app.config["DATABASE"], content)
        except ValueError as error:
            return _error(str(error)), 400
        return jsonify(result), 201

    @app.post("/api/technicians")
    @admin_required
    def upsert_technician():
        """Crea o actualiza un técnico después de validar ID, nombre y turno."""
        payload, error = _json_payload()
        if error:
            return error
        employee_id = str(payload.get("employee_id", "")).strip().upper()
        name = str(payload.get("name", "")).strip()
        shift_name = str(payload.get("shift_name", "")).strip().upper()
        valid_shifts = {shift["name"] for shift in database.list_shifts(app.config["DATABASE"])}
        if not re.fullmatch(r"[A-Z0-9._-]{2,40}", employee_id):
            return _error("El identificador del técnico no es válido."), 400
        if not name or len(name) > 100:
            return _error("El nombre del técnico es obligatorio y admite hasta 100 caracteres."), 400
        if shift_name not in valid_shifts:
            return _error("El turno del técnico debe corresponder a un turno configurado."), 400
        technician = database.save_technician(
            app.config["DATABASE"],
            {
                "employee_id": employee_id,
                "name": name,
                "shift_name": shift_name,
                "enabled": int(bool(payload.get("enabled", True))),
            },
        )
        return jsonify(technician), 201

    @app.delete("/api/technicians/<employee_id>")
    @admin_required
    def remove_technician(employee_id: str):
        """Elimina una asociación de técnico y conserva los datos REDTAG históricos."""
        normalized_id = employee_id.strip().upper()
        if not re.fullmatch(r"[A-Z0-9._-]{2,40}", normalized_id):
            return _error("El identificador del técnico no es válido."), 400
        if not database.delete_technician(app.config["DATABASE"], normalized_id):
            return _error("El técnico no existe."), 404
        return "", 204

    @app.get("/api/subsystems/<number>")
    def subsystem(number: str):
        """Resuelve un código GDM dentro del árbol SAP de una máquina HF."""
        machine = normalize_hf_machine(request.args.get("machine"))
        code = normalize_subsystem_code(number)
        if not machine:
            return _error("Indique una máquina HF válida, por ejemplo HF203."), 400
        hierarchy = hf_asset_tree.get((machine, code or ""))
        if not code or not hierarchy:
            return _error(f"No existe {machine}-{code or number} en el árbol SAP de Área Build."), 404
        return jsonify(
            machine=machine,
            code=code,
            technical_location=f"L504-{machine}-{code}",
            hierarchy=hierarchy,
            path=" / ".join(hierarchy),
        )

    @app.post("/api/shifts")
    @admin_required
    def upsert_shift():
        """Crea o actualiza los horarios y el color de un turno REDTAG."""
        payload, error = _json_payload()
        if error:
            return error
        name = str(payload.get("name", "")).strip().upper()
        start_time = str(payload.get("start_time", ""))
        end_time = str(payload.get("end_time", ""))
        color = str(payload.get("color", ""))
        if not re.fullmatch(r"[A-Z0-9]{1,8}", name):
            return _error("El nombre del turno debe tener entre 1 y 8 letras o números."), 400
        if not TIME_PATTERN.fullmatch(start_time) or not TIME_PATTERN.fullmatch(end_time):
            return _error("Las horas deben usar el formato HH:MM."), 400
        if start_time == end_time:
            return _error("El inicio y el fin del turno deben ser diferentes."), 400
        if not COLOR_PATTERN.fullmatch(color):
            return _error("El color debe usar el formato hexadecimal #RRGGBB."), 400
        shift = database.save_shift(
            app.config["DATABASE"],
            {
                "name": name,
                "start_time": start_time,
                "end_time": end_time,
                "color": color,
                "enabled": int(bool(payload.get("enabled", True))),
            },
        )
        return jsonify(shift), 201

    @app.post("/api/breakdown-target")
    @admin_required
    def save_breakdown_target():
        """Actualiza la meta porcentual usada para el objetivo Breakdown APS."""
        payload, error = _json_payload()
        if error:
            return error
        try:
            target_percent = float(payload.get("target_percent"))
        except (TypeError, ValueError):
            return _error("La meta de Breakdown debe ser un número."), 400
        if not 0.01 <= target_percent <= 100:
            return _error("La meta de Breakdown debe estar entre 0,01% y 100%."), 400
        return jsonify(target_percent=database.save_breakdown_target_percent(
            app.config["DATABASE"], round(target_percent, 2)
        ))

    @app.get("/kpis")
    def kpis_page():
        """Página independiente de indicadores de confiabilidad (MTTR/Hora Hombre)."""
        return render_template("kpis.html")

    @app.get("/pm")
    def pm_page():
        """Visor de órdenes preventivas N2/ZM03 sincronizadas desde SAP."""
        return render_template("pm.html")

    @app.get("/api/pm")
    def pm_orders():
        """Lista órdenes preventivas locales aplicando período y máquina HF."""
        today = date.today()
        start_date = request.args.get("start_date", f"{today.year:04d}-{today.month:02d}-01")
        end_date = request.args.get("end_date", today.isoformat())
        machine = request.args.get("machine", "").strip().upper()
        if not _valid_date(start_date) or not _valid_date(end_date) or start_date > end_date:
            return _error("El período PM debe usar fechas válidas YYYY-MM-DD."), 400
        pm_machines = sorted({item_machine for item_machine, _ in hf_asset_tree})
        if machine and machine not in pm_machines:
            return _error("La máquina PM debe pertenecer al catálogo HF."), 400
        return jsonify(
            start_date=start_date,
            end_date=end_date,
            machines=pm_machines,
            orders=[
                order for order in database.list_pm_orders(app.config["DATABASE"], start_date, end_date, machine or None)
                if not database.is_excluded_tbm_order(order.get("sap_order"))
            ],
        )

    @app.get("/api/kpis")
    @app.get("/api/kpis/sap-breakdown")
    @app.get("/api/kpis/sap-daily-breakdown")
    @app.get("/api/kpis/sap-excluded-orders")
    def kpis():
        """Calcula KPIs de confiabilidad para un rango de fechas sin tocar el tablero."""
        today = date.today()
        start_date = request.args.get("start_date", f"{today.year:04d}-{today.month:02d}-01")
        end_date = request.args.get("end_date", today.isoformat())
        if not _valid_date(start_date) or not _valid_date(end_date):
            return _error("Las fechas deben usar el formato YYYY-MM-DD."), 400
        if start_date > end_date:
            return _error("La fecha de inicio no puede ser posterior a la fecha de fin."), 400
        if end_date > today.isoformat():
            return _error("No se pueden calcular KPIs para fechas futuras."), 400
        if request.path.endswith("/sap-daily-breakdown"):
            machines = {machine for machine, _ in hf_asset_tree}
            payload = reliability.compute_sap_daily_breakdown(
                app.config["DATABASE"], start_date, end_date, machines
            )
        elif request.path.endswith("/sap-excluded-orders"):
            machines = {machine for machine, _ in hf_asset_tree}
            payload = {
                "start_date": start_date, "end_date": end_date,
                "orders": reliability.list_sap_breakdown_exclusions(app.config["DATABASE"], start_date, end_date, machines),
            }
        elif request.path.endswith("/sap-breakdown"):
            payload = reliability.compute_sap_breakdown(app.config["DATABASE"], start_date, end_date)
        else:
            sap_version = database.sap_data_version(app.config["DATABASE"])
            payload = reliability.compute_kpis(app.config["DATABASE"], start_date, end_date)
            payload["sap_export_version"] = sap_version
        payload["sap_machines"] = sorted({machine for machine, _ in hf_asset_tree})
        payload["sap_stations"] = sap_stations
        return jsonify(payload)

    @app.get("/api/kpis/sap-version")
    def kpis_sap_version():
        """Informa cambios de órdenes SAP sin recalcular los indicadores."""
        return jsonify(version=database.sap_data_version(app.config["DATABASE"]))

    @app.get("/api/kpis/aps-breakdown")
    def kpis_aps_breakdown():
        """Lee rangos históricos de SQLite y consulta APS directamente para hoy."""
        start = request.args.get("start_date", "")
        end = request.args.get("end_date", "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end):
            return _error("Las fechas deben usar el formato YYYY-MM-DD."), 400
        if not _valid_date(start) or not _valid_date(end) or start > end or end > date.today().isoformat() or start == date.min.isoformat():
            return _error("Seleccione un período válido, sin fechas futuras."), 400
        historical = end < date.today().isoformat()
        if historical:
            cached = database.get_aps_breakdown_range(app.config["DATABASE"], start, end)
            if cached is not None:
                return jsonify(start_date=start, end_date=end, source="sqlite", **cached)
        if not app.config["OEE_BREAKDOWN_URL"]:
            return _error("La fuente APS no está configurada."), 503
        try:
            result = load_oee_breakdown_range(app.config["OEE_BREAKDOWN_URL"], date.fromisoformat(start), date.fromisoformat(end))
        except (URLError, TimeoutError, ElementTree.ParseError, ValueError) as error:
            app.logger.warning("No fue posible consultar Breakdown APS: %s", type(error).__name__)
            return _error("No fue posible consultar Breakdown APS."), 502
        if result is None:
            return _error("APS no entregó datos Breakdown para el período."), 503
        if historical:
            cached = database.save_aps_breakdown_range(app.config["DATABASE"], start, end, result)
            return jsonify(start_date=start, end_date=end, source="aps_guardado", **cached)
        return jsonify(start_date=start, end_date=end, source="aps", percent=result["percent"], minutes=result["minutes"])

    @app.post("/api/kpis/sap-offenders/sync")
    def sync_sap_offenders():
        """Inicia una lectura RFC acotada para el indicador SAP."""
        nonlocal damage_sync_process, damage_sync_started
        payload, error = _json_payload()
        if error:
            return error
        start = str(payload.get("start_date", ""))
        end = str(payload.get("end_date", ""))
        if not _valid_date(start) or not _valid_date(end):
            return _error("Las fechas deben usar el formato YYYY-MM-DD."), 400
        start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
        if start_date > end_date or end_date > date.today() or (end_date - start_date).days > 31:
            return _error("El período SAP debe ser válido y no superar 32 días."), 400
        rfc_python = Path(__file__).parent / ".venv-rfc" / "Scripts" / "python.exe"
        if not rfc_python.is_file():
            return _error("No se encontró el intérprete RFC para actualizar SAP."), 503
        with damage_sync_lock:
            if damage_sync_process and damage_sync_process.poll() is None:
                return _error("Ya hay una actualización de ofensores SAP en curso."), 409
            if damage_sync_started and time.monotonic() - damage_sync_started < 5:
                return _error("Espere antes de iniciar otra actualización SAP."), 429
            try:
                damage_sync_process = subprocess.Popen(
                    [str(rfc_python), str(Path(__file__).parent / "sync_sap_damage.py"),
                     "--from-date", start, "--to-date", end, "--database", str(app.config["DATABASE"])],
                    cwd=Path(__file__).parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError:
                app.logger.exception("No se pudo iniciar la actualización de ofensores SAP")
                return _error("No se pudo iniciar la actualización SAP."), 500
            damage_sync_started = time.monotonic()
        return jsonify(status="running"), 202

    @app.get("/api/kpis/sap-offenders/sync/status")
    def sap_offenders_sync_status():
        """Devuelve el estado de la actualización acotada de avisos SAP."""
        with damage_sync_lock:
            if damage_sync_process is None:
                return jsonify(status="idle")
            return_code = damage_sync_process.poll()
            if return_code is None and time.monotonic() - damage_sync_started > 270:
                damage_sync_process.kill()
                damage_sync_process.wait()
                return jsonify(status="failed")
            if return_code is None:
                return jsonify(status="running")
            return jsonify(status="succeeded" if return_code == 0 else "failed")

    return app


def _valid_date(value: str) -> bool:
    """Comprueba que un texto represente una fecha ISO ``YYYY-MM-DD``."""
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _valid_month(value: str, allow_year: bool = False) -> bool:
    """Acepta meses ISO o, cuando se permite, años que no estén en el futuro."""
    try:
        if allow_year and len(value) == 4:
            return date(int(value), 1, 1) <= date.today()
        selected_month = date.fromisoformat(f"{value}-01")
        current_month = date.today().replace(day=1)
        return selected_month <= current_month
    except ValueError:
        return False


def _json_payload() -> tuple[dict, tuple | None]:
    """Obtiene un objeto JSON o prepara una respuesta HTTP de validación."""
    if not request.is_json:
        return {}, (_error("Content-Type debe ser application/json."), 415)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return {}, (_error("El cuerpo JSON debe ser un objeto."), 400)
    return payload, None


def _redtag_for_dashboard(redtag: dict) -> dict:
    """Conserva la tarjeta sin exponer una orden excluida del área TBM."""
    if database.is_excluded_tbm_order(redtag.get("sap_order")):
        return {**redtag, "sap_order": "", "sap_order_excluded": True}
    return redtag


def _sap_backup_health(
    database_path: str, current_date: date, lookback_days: int, alert_hours: int
) -> dict:
    """Calcula pendientes y alerta del respaldo SAP dentro de la ventana operativa."""
    start_date = current_date - timedelta(days=lookback_days - 1)
    backup = database.sap_backup_status(database_path, start_date, current_date)
    last_success = backup["last_success"]
    age_hours = None
    if last_success:
        synced_at = datetime.strptime(last_success["synced_at"], "%Y-%m-%d %H:%M:%S")
        age_hours = max(0, round((datetime.utcnow() - synced_at).total_seconds() / 3600, 1))
    backup["age_hours"] = age_hours
    backup["alert"] = bool(backup["pending_dates"]) or age_hours is None or age_hours > alert_hours
    backup["alert_hours"] = alert_hours
    return backup


def _error(message: str):
    """Construye el formato JSON común de los errores de la API."""
    return jsonify(error=message)


def _empty_oee_breakdown(selected_month: str) -> dict:
    """Devuelve una respuesta local vacía cuando todavía no existe un snapshot APS."""
    empty_period = {"percent": 0, "minutes": 0, "frequency": 0, "total_product_count": 0, "top_reasons": [], "error": "Sin snapshot APS local."}
    return {
        "status": "unavailable", "detail": "Aún no hay snapshot APS local para esta fecha.",
        "daily_by_shift": {shift: empty_period.copy() for shift in ("Noche", "Mañana", "Tarde", "all")},
        "monthly": empty_period.copy(), "month": selected_month,
        "target": {"percent": 0, "status": "unavailable", "detail": "Sin objetivo APS local."},
    }


def _technician_key(value: object) -> str:
    """Normaliza IDs y nombres para compararlos sin diferencias de espacios."""
    return " ".join(str(value or "").split()).upper()


def _hyperdrive_snapshot_key(current_time: datetime) -> str:
    """Identifica el último snapshot Hiperdrive previsto para el turno vigente."""
    checkpoints = ((clock_time(22, 40), "noche"), (clock_time(14, 40), "tarde"), (clock_time(6, 40), "manana"))
    for checkpoint, shift_name in checkpoints:
        if current_time.time() >= checkpoint:
            return f"{current_time.date().isoformat()}-{shift_name}"
    return f"{(current_time - timedelta(days=1)).date().isoformat()}-noche"


def _sap_shift_from_definition(value: object) -> str | None:
    """Convierte la definición de turno técnica de Semáforo a la franja SAP."""
    return {"1": "Mañana", "2": "Tarde", "3": "Noche"}.get(str(value or "").strip())


def _extract_sap_turno(detail: object) -> str | None:
    """Extrae una referencia explícita Turno A, B, C o D desde SAP."""
    match = re.search(r"\bturno\s*([A-D])\b", str(detail or ""), re.IGNORECASE)
    return match.group(1).upper() if match else None


def _map_aps_breakdown_to_sap_turns(
    orders: list[dict], breakdown: dict, shifts: list[dict], schedule: dict[str, str] | None = None
) -> dict:
    """Asigna APS al calendario 6x2 o, si falta, a la mayoría de autores SAP."""
    result = {
        shift["name"]: {"status": "unassigned", "detail": "Sin órdenes SAP asociadas."}
        for shift in shifts
        if shift["enabled"]
    }
    for sap_shift in ("Noche", "Mañana", "Tarde"):
        scheduled_shift = (schedule or {}).get(sap_shift)
        turn_counts = Counter(
            order["assigned_shift"]
            for order in orders
            if order.get("sap_shift") == sap_shift and order.get("assigned_shift") in result
        )
        if scheduled_shift not in result and not turn_counts:
            continue
        highest_count = max(turn_counts.values(), default=0)
        winners = [name for name, count in turn_counts.items() if count == highest_count]
        if scheduled_shift in result:
            assigned_shift = scheduled_shift
            source_detail = "calendario operativo 6x2"
        elif len(winners) == 1:
            assigned_shift = winners[0]
            source_detail = "mayoría de autores SAP"
        else:
            continue
        period = breakdown["daily_by_shift"].get(sap_shift, {})
        result[assigned_shift] = {
            "status": "ok",
            "source_shift": sap_shift,
            "order_count": highest_count,
            "total_orders": sum(turn_counts.values()),
            "percent": period.get("percent", 0),
            "minutes": period.get("minutes", 0),
            "frequency": period.get("frequency", 0),
            "detail": f"APS {sap_shift}, asociado por {source_detail}.",
        }
    return result


def _map_aps_breakdown_history_to_sap_turns(
    orders: list[dict], periods_by_date: dict[str, dict[str, dict]], shifts: list[dict],
    schedule_by_date: dict[str, dict[str, str]]
) -> dict:
    """Consolida APS diario por turno técnico usando la mayoría SAP de cada fecha."""
    result = {
        shift["name"]: {"status": "unassigned", "detail": "Sin órdenes SAP asociadas."}
        for shift in shifts
        if shift["enabled"]
    }
    orders_by_date: dict[str, list[dict]] = {}
    for order in orders:
        try:
            order_date = datetime.strptime(order["occurred_at"], "%d/%m/%Y %H:%M").date().isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        orders_by_date.setdefault(order_date, []).append(order)
    aggregated: dict[str, list[dict]] = {name: [] for name in result}
    for selected_date, periods in periods_by_date.items():
        daily_map = _map_aps_breakdown_to_sap_turns(
            orders_by_date.get(selected_date, []), {"daily_by_shift": periods}, shifts,
            schedule_by_date.get(selected_date),
        )
        for shift_name, period in daily_map.items():
            if period["status"] == "ok":
                aggregated[shift_name].append(period)
    for shift_name, periods in aggregated.items():
        if not periods:
            continue
        minutes = sum(float(period["minutes"]) for period in periods)
        frequency = sum(int(period["frequency"]) for period in periods)
        denominators = [
            float(period["minutes"]) * 100 / float(period["percent"])
            for period in periods if float(period["percent"]) > 0
        ]
        result[shift_name] = {
            "status": "ok",
            "source_shift": "APS diario consolidado",
            "order_count": sum(int(period["order_count"]) for period in periods),
            "total_orders": sum(int(period["total_orders"]) for period in periods),
            "percent": round(minutes * 100 / sum(denominators), 2) if denominators else 0,
            "minutes": round(minutes, 2),
            "frequency": frequency,
            "detail": f"APS consolidado de {len(periods)} franjas diarias, asociado por mayoría de autores SAP.",
        }
    return result


def _load_or_create_secret(path: Path) -> str:
    """Lee la clave de sesión persistente o crea una criptográficamente segura."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text(encoding="ascii").strip()
    secret = secrets.token_hex(32)
    path.write_text(secret, encoding="ascii")
    return secret


app = create_app()


if __name__ == "__main__":
    dashboard_host = os.getenv("DASHBOARD_HOST", "0.0.0.0")
    if waitress_serve is not None:
        waitress_serve(app, host=dashboard_host, port=5050)
    else:
        app.run(host=dashboard_host, port=5050, debug=False)