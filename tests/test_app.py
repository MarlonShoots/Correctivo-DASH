from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
import sqlite3

import pytest

import database
import oee_source
import sync_sources
from app import _map_aps_breakdown_to_sap_turns, create_app
from oee_source import (
    parse_breakdown_lost_production,
    parse_breakdown_target,
    parse_machine_breakdown_details,
    parse_oee_breakdown,
    parse_oee_breakdown_details,
    summarize_spec_cycle_times,
)
from phone_directory import _DirectoryResultsParser
from redtag_source import parse_closed_redtags, parse_redtag_assignment_cards
from sources import extract_sap_author, load_sap_export, parse_sap_report, sap_shift_for_timestamp, shift_for_timestamp


ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("snapshot, expected", [
    ("2026-11-11 17:00:00", True),
    ("2026-11-12 01:00:00", False),
])
def test_previous_day_requires_post_close_snapshots(tmp_path, monkeypatch, snapshot, expected):
    database_path = tmp_path / "snapshots.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE sap_backup_runs (selected_date TEXT, status TEXT, synced_at TEXT)")
        connection.execute("CREATE TABLE oee_breakdown_cache (selected_date TEXT, selected_month TEXT, period_key TEXT, period_error TEXT, updated_at TEXT)")
        connection.execute("INSERT INTO sap_backup_runs VALUES (?, 'ok', datetime(?, 'utc'))", ("2026-11-11", snapshot))
        connection.executemany(
            "INSERT INTO oee_breakdown_cache VALUES ('2026-11-11', '2026-11', ?, NULL, datetime(?, 'utc'))",
            [(period, snapshot) for period in ("Noche", "Mañana", "Tarde", "all")],
        )
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)

    assert sync_sources.needs_post_close_sync(date(2026, 11, 11)) is expected


@pytest.fixture()
def client(tmp_path):
    application = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "test.sqlite3"),
            "REPORT_DIRECTORY": str(ROOT),
            "OEE_BREAKDOWN_URL": "",
            "BREAKDOWN_TARGET_URL": "",
            "HYPERDRIVE_URL": "",
            "REDTAG_DETAIL_URL": "",
            "REDTAG_ASSIGNMENT_URL": "",
        }
    )
    return application.test_client()


def authenticate_admin(client):
    response = client.post(
        "/api/admin/setup",
        json={"username": "AC14790", "password": "a-secure-test-password"},
    )
    assert response.status_code == 201


def seed_closed_redtag(client, *, tag_number, closed_at, technician, subsystem_code, description=""):
    subsystem = client.get(f"/api/subsystems/{subsystem_code}?machine=HF203")
    assert subsystem.status_code == 200
    subsystem_data = subsystem.get_json()
    return database.save_closed_redtag(
        client.application.config["DATABASE"],
        {
            "tag_number": tag_number,
            "division": "Div-B",
            "department": "HVA",
            "machine": "HF203",
            "technician": technician.upper() if technician.lower().startswith(("ac", "aa")) else technician,
            "closed_at": closed_at,
            "description": description,
            "subsystem_code": subsystem_data["code"],
            "subsystem_path": subsystem_data["path"],
        },
    )


def test_parser_reads_enabled_orders_from_report_table():
    content = """
    <table id="tablaOfensoresDia">
        <tr data-b-enabled="1">
            <td>TBM</td><td>HF203</td><td>Falla de prueba</td><td>Detalle</td>
            <td>7556471</td><td>22/07/2026 08:30</td><td>ZM01</td><td>12</td>
        </tr>
    </table>
    """
    orders = parse_sap_report(content)

    assert orders
    assert all(set(order) == {"area", "equipment", "description", "detail", "sap_order", "occurred_at", "status", "downtime", "work", "work_reported", "notification", "shift_definition", "gmct", "technician"} for order in orders)
    assert any(order["sap_order"] == "7556471" for order in orders)
    assert orders[0]["status"] == "Orden notificada"
    assert all(isinstance(order["downtime"], int) for order in orders)
    assert all(order["work_reported"] is False for order in orders)


def test_sap_export_reads_night_shift_rows(tmp_path):
    from openpyxl import Workbook

    export_directory = tmp_path / "sap_exports"
    export_directory.mkdir()
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Fecha de aviso", "Turno", "Hora", "Aviso", "Orden", "Tipo Orden", "Descripción de notificación", "Ubic.técn.", "Autor aviso", "PstoTbjo", "Técnico imputado", "Trabajo"])
    worksheet.append(["27.07.2026", "3", "03:12:22", "1002039510", "7559774", "ZM01", "Ajuste corte breaker A", "L504-HF205", "TURNO B", "GMCT_051", "Ana Pérez", 10])
    workbook.save(export_directory / "semaforo_20260727_070000.xlsx")
    (export_directory / "semaforo_20260727_070000.colors.tsv").write_text(
        "notification\torder\ttraffic_light_color\n1002039510\t7559774\t2\n",
        encoding="utf-8",
    )

    orders = load_sap_export(export_directory, "2026-07-27")

    assert orders == [{
        "area": "TBM", "equipment": "HF205", "description": "Ajuste corte breaker A",
        "detail": "TURNO B", "sap_order": "7559774", "occurred_at": "27/07/2026 03:12",
        "status": "Orden notificada", "downtime": 0, "work": 10.0, "notification": "1002039510", "shift_definition": "3", "traffic_light_color": 2, "gmct": "GMCT_051", "technician": "Ana Pérez",
    }]


def test_sap_export_consolidates_turn_files_for_same_date(tmp_path):
    from openpyxl import Workbook

    export_directory = tmp_path / "sap_exports"
    export_directory.mkdir()
    headings = ["Fecha de aviso", "Hora del aviso", "Aviso", "Orden", "Tipo Orden", "Descripción de notificación", "Ubicación técnica", "Autor del aviso", "Puesto de trabajo", "Trabajo"]
    for filename, hour, order, gmct in (
        ("semaforo_noche_20260727_070000.xlsx", "03:12:22", "7559774", "GMCT_051"),
        ("semaforo_manana_20260727_150000.xlsx", "08:12:22", "7559775", "GMCT_052"),
    ):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.append(headings)
        worksheet.append(["27.07.2026", hour, "1002039510", order, "ZM01", "Ajuste", "L504-HF205", "TURNO B", gmct, 10])
        workbook.save(export_directory / filename)

    orders = load_sap_export(export_directory, "2026-07-27")

    assert [(order["sap_order"], order["gmct"]) for order in orders] == [
        ("7559774", "GMCT_051"),
        ("7559775", "GMCT_052"),
    ]


def test_sync_api_starts_rfc_refresh(client, monkeypatch):
    calls = []

    class Process:
        def poll(self):
            return 0

        def communicate(self):
            return "2026-07-22: SAP=4, REDTAG mes=0, OEE=cached\n", ""

    def start_process(command, **kwargs):
        calls.append((command, kwargs))
        return Process()

    monkeypatch.setattr("app.subprocess.Popen", start_process)

    response = client.post("/api/sync", json={"date": "2026-07-22", "sap_shift": "manana"})

    assert response.status_code == 202
    assert calls[0][0][-2:] == ["--date", "2026-07-22"]
    status = client.get("/api/sync/status").get_json()
    assert status["running"] is False
    assert status["status"] == "succeeded"


def test_redtag_parser_selects_closed_hva_fields_without_sensitive_columns():
    row = [None] * 52
    row[1] = "2026-07-24 07:57:51"
    row[3:10] = ["D", "Div-B", "HVA", "HF103", "Breaker B", "12900", "Anomalía"]
    row[21:26] = ["2", "7558232", "Condición normalizada", "AC93439", "007000106819"]
    row[35:37] = ["Abiel", "Espinoza"]
    payload = [[] for _ in range(17)]
    payload[14] = [row]

    records = parse_closed_redtags(__import__("json").dumps(payload).encode())

    assert records == [{
        "tag_number": "12900", "division": "Div-B", "department": "HVA",
        "machine": "HF103", "technician": "Abiel Espinoza", "technician_id": "AC93439",
        "closed_at": "2026-07-24T07:57:51", "description": "Condición normalizada",
        "subsystem_code": "", "subsystem_path": "Breaker B", "sap_order": "7558232",
        "sap_notification": "007000106819", "registered_shift": "D",
    }]


def test_dashboard_hides_excluded_order_but_preserves_sqlite(client, monkeypatch):
    monkeypatch.setattr(database, "TBM_EXCLUDED_ORDERS", frozenset({"900011"}))
    common = {
        "area": "TBM", "equipment": "HF101", "description": "Falla", "detail": "",
        "occurred_at": "22/07/2026 08:00", "status": "Orden notificada",
        "downtime": 20, "work": 1, "notification": "",
    }
    database_path = client.application.config["DATABASE"]
    database.save_sap_orders(database_path, [
        {**common, "sap_order": "000000900011"},
        {**common, "sap_order": "900012"},
    ])

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    assert [order["sap_order"] for order in payload["sap_orders"]] == ["900012"]
    assert payload["metrics"]["sap_orders"] == 1
    assert len(database.list_sap_orders(database_path, "2026-07-22")) == 2


def test_redtag_keeps_card_but_hides_excluded_order(monkeypatch):
    from app import _redtag_for_dashboard

    monkeypatch.setattr(database, "TBM_EXCLUDED_ORDERS", frozenset({"900011"}))
    redtag = {"tag_number": "R1", "sap_order": "000000900011", "sap_notification": "42"}
    displayed = _redtag_for_dashboard(redtag)
    assert displayed == {**redtag, "sap_order": "", "sap_order_excluded": True}
    assert redtag["sap_order"] == "000000900011"


def test_dashboard_returns_empty_local_state_when_no_sap_snapshot_exists(client):
    response = client.get("/api/dashboard?date=2026-07-22")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["metrics"]["sap_orders"] == 0
    assert payload["sources"]["sap"]["kind"] == "sqlite"
    assert {shift["name"] for shift in payload["shifts"]} == {"A", "B", "C", "D", "PM"}
    assert payload["sap_orders"] == []
    assert payload["oee_breakdown"]["status"] == "unavailable"
    assert payload["hyperdrive"]["status"] == "unavailable"


def test_dashboard_hyperdrive_uses_last_nonempty_cache_when_current_day_missing(client):
    db_path = client.application.config["DATABASE"]
    database.save_hyperdrive_status(db_path, "2000-01-01-tarde", {
        "status": "ok", "detail": "Lecturas APS", "rows": [
            {"machine": "HF101", "motor": "Motor A", "value": "1", "enabled": True},
        ],
    })
    database.save_hyperdrive_status(db_path, "2000-01-02", {
        "status": "ok", "detail": "Sin lecturas", "rows": [],
    })
    payload = client.get("/api/dashboard?date=2026-07-22").get_json()["hyperdrive"]
    assert payload["snapshot_key"] == "2000-01-01-tarde"
    assert len(payload["rows"]) == 1
    assert "no actualizada hoy" in payload["detail"]


def test_hyperdrive_daily_sync_preserves_last_reading_and_skips_duplicate(tmp_path, monkeypatch):
    import sync_hyperdrive

    db_path = tmp_path / "hyperdrive.sqlite3"
    monkeypatch.setattr(sync_hyperdrive, "DATABASE_PATH", db_path)
    rows = [{"machine": "HF101", "motor": "Motor A", "value": "1", "enabled": True}]
    monkeypatch.setattr(sync_hyperdrive, "load_hyperdrive_status", lambda url: {"status": "ok", "detail": "APS", "rows": rows})
    sync_hyperdrive.main()
    monkeypatch.setattr(sync_hyperdrive, "load_hyperdrive_status", lambda url: pytest.fail("No debe consultar APS dos veces"))
    sync_hyperdrive.main()
    assert database.load_hyperdrive_status(db_path)["rows"] == rows
    with database.connect(db_path) as db:
        assert db.execute("SELECT count(*) FROM hyperdrive_cache").fetchone()[0] == 1


def test_hyperdrive_empty_response_preserves_previous_snapshot(tmp_path, monkeypatch):
    import sync_hyperdrive

    db_path = tmp_path / "hyperdrive.sqlite3"
    database.initialize_hyperdrive(db_path)
    database.save_hyperdrive_status(db_path, "2000-01-01", {"status": "ok", "detail": "APS", "rows": [{"value": "1"}]})
    monkeypatch.setattr(sync_hyperdrive, "DATABASE_PATH", db_path)
    monkeypatch.setattr(sync_hyperdrive, "load_hyperdrive_status", lambda url: {"status": "ok", "detail": "Vacío", "rows": []})
    with pytest.raises(SystemExit):
        sync_hyperdrive.main()
    assert database.load_hyperdrive_status(db_path)["snapshot_key"] == "2000-01-01"


def test_report_notified_status_requires_an_iw41_confirmation():
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    assert 'const isNotifiedOrder = order => /orden\\s+notificada/i.test(String(order.status || ""));' in source


def test_initialize_marks_explicitly_notified_historical_order(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7560002", "area": "TBM", "equipment": "HF201",
            "description": "Falla", "detail": "TURNO A", "occurred_at": "27/08/2026 08:00",
            "status": "Falla eléctrica - Orden Notificada", "downtime": 0,
            "traffic_light_color": 0,
        }],
    )

    database.initialize(client.application.config["DATABASE"])
    order = database.list_sap_orders(client.application.config["DATABASE"], "2026-08-27")[0]

    assert order["traffic_light_color"] == 2


def test_semaforo_refresh_clears_stale_notified_flag(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7560003", "area": "TBM", "equipment": "HF201",
            "description": "Falla", "detail": "TURNO A", "occurred_at": "27/08/2026 08:00",
            "status": "Orden Notificada", "downtime": 0, "traffic_light_color": 2,
        }],
    )

    database.enrich_sap_downtime(
        client.application.config["DATABASE"],
        [{"sap_order": "7560003", "status": "ZM01", "downtime": 0}],
    )
    order = database.list_sap_orders(client.application.config["DATABASE"], "2026-08-27")[0]

    assert order["traffic_light_color"] == 0


def test_current_shift_report_uses_loaded_dashboard_data_without_refreshing_sources():
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    assert "showShiftReportLoading();" in source
    assert "const reportData = state.data;" in source
    assert 'postJson("/api/sync"' not in source
    assert "loadNativeProductionLoss" not in source
    assert "setShiftReportLoading(false);" in source


def test_current_shift_sync_only_refreshes_sap(monkeypatch):
    orders = [{"sap_order": "7560001"}]
    source = {"status": "ok", "kind": "rfc"}
    monkeypatch.setattr(sync_sources.database, "initialize", lambda database_path: None)
    monkeypatch.setattr(sync_sources, "load_rfc_operational_day", lambda sync_date, current_shift_only: (orders, source))
    monkeypatch.setattr(sync_sources.database, "save_sap_orders", lambda *args, **kwargs: None)
    monkeypatch.setattr(sync_sources.database, "record_sap_backup_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (orders, source))
    monkeypatch.setattr(sync_sources.database, "enrich_sap_downtime", lambda *args, **kwargs: 1)
    monkeypatch.setattr(sync_sources, "load_closed_redtags", lambda *args: pytest.fail("No debe consultar REDTAG"))
    monkeypatch.setattr(sync_sources, "load_redtag_assignment_cards", lambda *args: pytest.fail("No debe consultar tarjetas REDTAG"))
    monkeypatch.setattr(sync_sources, "load_oee_breakdowns", lambda *args: pytest.fail("No debe consultar APS"))

    result = sync_sources.sync_day(date(2026, 8, 27), current_shift_only=True)

    assert result == (1, 0, "cached")


def test_hyperdrive_parser_reads_motor_states():
    content = b"""<Results>
        <Row><MACH_NAME>HF101</MACH_NAME><DESCRIPTION>Motor A</DESCRIPTION><PARM_VALUE>1</PARM_VALUE></Row>
        <Row><MACH_NAME>HF102</MACH_NAME><DESCRIPTION>Motor A</DESCRIPTION><PARM_VALUE>0</PARM_VALUE></Row>
        <Row><MACH_NAME>HF101</MACH_NAME><DESCRIPTION>03431 - SMS 2 HiperDrive Camera 1 Installed - CONSTANT</DESCRIPTION><PARM_VALUE>0</PARM_VALUE></Row>
    </Results>"""

    assert oee_source.parse_hyperdrive_status(content) == [
        {"machine": "HF101", "motor": "Motor A", "enabled": True, "value": "1"},
        {"machine": "HF102", "motor": "Motor A", "enabled": False, "value": "0"},
    ]


def test_hyperdrive_enrichment_groups_bead_setter_inboard_and_outboard():
    rows = oee_source.enrich_hyperdrive_status([
        {"machine": "HF101", "motor": "03395 - Bead Setter Gripper Adjustment", "enabled": True, "value": "1"},
    ])

    assert rows[0]["side"] == "Lado carcasa"
    assert rows[0]["address"] == "AA / AB"
    assert rows[0]["display_name"] == "Bead Setter Gripper OUTBOARD / INBOARD Adjustment"


def test_hyperdrive_enrichment_marks_sidewall_intake_not_installed_machines_as_na():
    rows = oee_source.enrich_hyperdrive_status([
        {"machine": "HF101", "motor": "03330 - Sidewall Intake", "enabled": False, "value": "0"},
        {"machine": "HF102", "motor": "03330 - Sidewall Intake", "enabled": False, "value": "0"},
    ])

    assert rows[0]["value"] == "N/A"
    assert rows[0]["enabled"] is False
    assert rows[1]["value"] == "0"


def test_hyperdrive_parser_preserves_not_installed_sidewall_intake_as_na():
    content = b"""<Results>
        <Row><MACH_NAME>HF101</MACH_NAME><DESCRIPTION>03330 - Sidewall Intake</DESCRIPTION><PARM_VALUE>0</PARM_VALUE></Row>
        <Row><MACH_NAME>HF102</MACH_NAME><DESCRIPTION>03330 - Sidewall Intake</DESCRIPTION><PARM_VALUE>0</PARM_VALUE></Row>
    </Results>"""

    rows = oee_source.parse_hyperdrive_status(content)

    assert rows[0]["value"] == "N/A"
    assert rows[1]["value"] == "0"


def test_hyperdrive_parser_preserves_not_installed_bead_setter_as_na():
    content = b"""<Results>
        <Row><MACH_NAME>HF104</MACH_NAME><DESCRIPTION>03395 - Bead Setter Gripper Adjustment</DESCRIPTION><PARM_VALUE>1</PARM_VALUE></Row>
        <Row><MACH_NAME>HF101</MACH_NAME><DESCRIPTION>03395 - Bead Setter Gripper Adjustment</DESCRIPTION><PARM_VALUE>1</PARM_VALUE></Row>
    </Results>"""

    rows = oee_source.parse_hyperdrive_status(content)

    values_by_machine = {row["machine"]: row["value"] for row in rows}
    assert values_by_machine["HF104"] == "N/A"
    assert values_by_machine["HF101"] == "1"


def test_dashboard_uses_cached_sap_orders_when_source_is_unavailable(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559999", "area": "TBM", "equipment": "HF201",
            "description": "Orden almacenada", "detail": "Falla (AC16729)",
            "occurred_at": "27/07/2026 01:00", "status": "Abierta", "downtime": 45,
        }],
    )
    client.application.config["SAP_REPORT_URL"] = "http://127.0.0.1:1/reporte/{date}"

    response = client.get("/api/dashboard?date=2026-07-27")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["sources"]["sap"]["kind"] == "sqlite"
    assert payload["metrics"]["sap_orders"] == 1
    assert payload["sap_orders"][0]["sap_shift"] == "Noche"


def test_sap_export_does_not_replace_existing_downtime_with_zero(client):
    database_path = client.application.config["DATABASE"]
    stored_order = {
        "sap_order": "7559996", "area": "TBM", "equipment": "HF201",
        "description": "Orden almacenada", "detail": "Falla (AC16729)",
        "occurred_at": "27/07/2026 01:00", "status": "ZM01", "downtime": 45,
    }
    export_order = {**stored_order, "downtime": 0, "work": 10}

    database.save_sap_orders(database_path, [stored_order])
    database.save_sap_orders(database_path, [export_order])

    order = database.list_sap_orders(database_path, "2026-07-27")[0]
    assert order["downtime"] == 45
    assert order["work"] == 10


def test_semaforo_zero_does_not_erase_existing_sap_downtime(client):
    database_path = client.application.config["DATABASE"]
    stored_order = {
        "sap_order": "7559996", "area": "TBM", "equipment": "HF201",
        "description": "Orden almacenada", "detail": "",
        "occurred_at": "27/07/2026 01:00", "status": "Pendiente", "downtime": 45,
    }
    database.save_sap_orders(database_path, [stored_order], source_kind="rfc")
    database.enrich_sap_downtime(database_path, [{**stored_order, "downtime": 0}])
    assert database.list_sap_orders(database_path, "2026-07-27")[0]["downtime"] == 45


def test_sap_order_without_notification_does_not_duplicate_rfc_order(client):
    database_path = client.application.config["DATABASE"]
    fallback_order = {
        "sap_order": "7559995", "area": "TBM", "equipment": "HF201",
        "description": "Orden histórica", "detail": "Falla (AC16729)",
        "occurred_at": "27/07/2026 00:00", "status": "ZM01", "downtime": 45,
        "work": 10,
    }
    rfc_order = {
        **fallback_order, "description": "Orden RFC", "occurred_at": "27/07/2026 01:15",
        "notification": "1002000095",
    }

    database.save_sap_orders(database_path, [fallback_order], source_kind="legacy")
    database.save_sap_orders(database_path, [rfc_order], source_kind="rfc")

    orders = database.list_sap_orders(database_path, "2026-07-27")
    assert len(orders) == 1
    assert orders[0]["notification"] == "1002000095"


def test_sap_work_export_enriches_rfc_order_with_zero_work(client):
    database_path = client.application.config["DATABASE"]
    rfc_order = {
        "sap_order": "7559997", "area": "TBM", "equipment": "HF201",
        "description": "Orden RFC", "detail": "Falla (AC16729)",
        "occurred_at": "27/07/2026 01:00", "status": "ZM01", "downtime": 0,
        "work": 0, "notification": "1002000097",
    }

    database.save_sap_orders(database_path, [rfc_order], source_kind="rfc")
    assert database.enrich_sap_work(database_path, [{**rfc_order, "work": 10}]) == 1

    order = database.list_sap_orders(database_path, "2026-07-27")[0]
    assert order["work"] == 10


def test_dashboard_uses_explicit_turno_from_sap_detail(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559998", "area": "TBM", "equipment": "HF201",
            "description": "Orden de turno", "detail": "Reportado por Turno C",
            "occurred_at": "27/07/2026 01:00", "status": "Abierta", "downtime": 0,
        }],
    )
    client.application.config["SAP_REPORT_URL"] = "http://127.0.0.1:1/reporte/{date}"

    payload = client.get("/api/dashboard?date=2026-07-27").get_json()

    assert payload["sap_orders"][0]["assigned_shift"] == "C"
    assert payload["sap_orders"][0]["sap_shift"] == "Noche"


def test_dashboard_prioritizes_semaforo_shift_definition_over_timestamp(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559997", "area": "TBM", "equipment": "HF201",
            "description": "Definición técnica", "detail": "TURNO C",
            "occurred_at": "26/07/2026 23:15", "status": "ZM01", "downtime": 0,
            "shift_definition": "2", "notification": "1002000001",
        }],
    )
    client.application.config["SAP_REPORT_URL"] = "http://127.0.0.1:1/reporte/{date}"

    payload = client.get("/api/dashboard?date=2026-07-27").get_json()

    assert payload["sap_orders"][0]["sap_shift"] == "Tarde"


def test_aps_breakdown_is_assigned_to_the_majority_sap_turno():
    shifts = [
        {"name": "A", "enabled": True},
        {"name": "B", "enabled": True},
        {"name": "C", "enabled": True},
        {"name": "D", "enabled": True},
    ]
    orders = [
        {"sap_shift": "Noche", "assigned_shift": "A"},
        {"sap_shift": "Noche", "assigned_shift": "A"},
        {"sap_shift": "Noche", "assigned_shift": "B"},
    ]
    breakdown = {
        "daily_by_shift": {
            "Noche": {"percent": 2.4, "minutes": 31, "frequency": 7},
            "Mañana": {}, "Tarde": {},
        }
    }

    mapped = _map_aps_breakdown_to_sap_turns(orders, breakdown, shifts)

    assert mapped["A"] == {
        "status": "ok", "source_shift": "Noche", "order_count": 2,
        "total_orders": 3, "percent": 2.4, "minutes": 31, "frequency": 7,
        "detail": "APS Noche, asociado por mayoría de autores SAP.",
    }
    assert mapped["B"]["status"] == "unassigned"


def test_sap_backup_status_lists_missing_dates_and_latest_success(client):
    database_path = client.application.config["DATABASE"]
    database.record_sap_backup_run(
        database_path,
        "2026-07-25",
        {"status": "ok", "kind": "sap-export", "detail": "Exportación local"},
        0,
    )
    database.record_sap_backup_run(
        database_path,
        "2026-07-26",
        {"status": "unavailable", "kind": "live", "detail": "Sin conexión"},
        0,
    )

    status = database.sap_backup_status(
        database_path, date(2026, 7, 25), date(2026, 7, 27)
    )

    assert status["last_success"]["selected_date"] == "2026-07-25"
    assert status["last_success"]["order_count"] == 0
    assert status["pending_dates"] == ["2026-07-26", "2026-07-27"]


def test_dashboard_export_date_is_for_selected_day_and_requires_complete_backup(client):
    database_path = client.application.config["DATABASE"]
    source = {"status": "ok", "kind": "rfc", "detail": "Completo", "started_at": "2026-07-27T02:25:00Z"}
    database.record_sap_backup_run(database_path, "2026-07-25", source, 1)
    database.record_sap_backup_run(database_path, "2026-07-26", source, 1)
    with database.connect(database_path) as connection:
        connection.execute(
            "UPDATE sap_backup_runs SET synced_at = ? WHERE selected_date = ?",
            ("2026-07-27 02:30:00", "2026-07-25"),
        )
    payload = client.get("/api/dashboard?date=2026-07-25").get_json()
    assert payload["sap_export"] == {
        "status": "ok", "started_at": "2026-07-27T02:25:00Z", "synced_at": "2026-07-27T02:30:00Z",
    }

    database.record_sap_backup_run(database_path, "2026-07-25", {**source, "status": "partial"}, 1)
    assert database.sap_export_status_for_day(database_path, "2026-07-25") == {"status": "failed", "started_at": None, "synced_at": None}
    assert database.sap_export_status_for_day(database_path, "2026-07-24") == {"status": "unavailable", "started_at": None, "synced_at": None}


def test_sync_records_timestamp_before_loading_sources(tmp_path, monkeypatch):
    from datetime import timezone

    database_path = tmp_path / "sync.sqlite3"
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)

    class FixedClock:
        @staticmethod
        def now(tz):
            assert tz == timezone.utc
            return datetime(2026, 7, 25, 12, 34, tzinfo=timezone.utc)

    monkeypatch.setattr(sync_sources, "datetime", FixedClock)
    monkeypatch.setattr(sync_sources, "load_rfc_operational_day", lambda *args: (
        [], {"status": "ok", "kind": "rfc", "detail": "RFC"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [], {"status": "ok", "kind": "live", "detail": "Web"}
    ))
    sync_sources.sync_day(date(2026, 7, 25), current_shift_only=True)
    assert database.sap_export_status_for_day(database_path, "2026-07-25")["started_at"] == "2026-07-25T12:34:00Z"


def test_existing_backup_without_start_time_remains_available_after_migration(tmp_path):
    database_path = tmp_path / "old.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("""CREATE TABLE sap_backup_runs (
            selected_date TEXT PRIMARY KEY, status TEXT NOT NULL, order_count INTEGER NOT NULL,
            source_kind TEXT NOT NULL, source_detail TEXT NOT NULL, synced_at TEXT NOT NULL
        )""")
        connection.execute(
            "INSERT INTO sap_backup_runs VALUES (?, ?, ?, ?, ?, ?)",
            ("2026-07-25", "ok", 1, "rfc", "Completo", "2026-07-27 02:30:00"),
        )
    database.initialize(database_path)
    assert database.sap_export_status_for_day(database_path, "2026-07-25") == {
        "status": "ok", "started_at": None, "synced_at": "2026-07-27T02:30:00Z",
    }


def test_redtag_sync_reports_source_failures_and_preserves_cached_assignments(tmp_path, monkeypatch, capsys):
    database_path = tmp_path / "sync.sqlite3"
    database.initialize(database_path)
    card = {
        "tag_number": "RT-1", "notification": "123", "assigned_to": "USER1",
        "machine": "HF203", "created_at": "2026-08-01T10:00:00",
        "status": "Abierto", "description": "",
    }
    database.save_redtag_assignment_cards(database_path, [card])
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    monkeypatch.setattr(sync_sources, "load_rfc_operational_day", lambda *args: (
        [], {"status": "ok", "kind": "rfc", "detail": "RFC"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [], {"status": "ok", "kind": "live", "detail": "Web"}
    ))
    monkeypatch.setattr(sync_sources, "load_unmatched_sap_data", lambda *args: ({}, [], 0))
    monkeypatch.setattr(sync_sources, "load_closed_redtags", lambda *args: (
        [], {"status": "unavailable", "detail": "Error de cierres"}
    ))
    monkeypatch.setattr(sync_sources, "load_redtag_assignment_cards", lambda *args: (
        [], {"status": "unavailable", "detail": "Error de asignaciones"}
    ))
    monkeypatch.setattr(sync_sources, "load_oee_breakdowns", lambda *args: {"status": "unavailable"})

    sync_sources.sync_day(date(2026, 8, 20))

    output = capsys.readouterr().out
    assert "Error de cierres" in output
    assert "Error de asignaciones" in output
    assert database.list_redtag_assignment_cards(database_path) == [card]


def test_rfc_sync_enriches_zero_downtime_from_web_report(tmp_path, monkeypatch):
    import sync_sources

    database_path = tmp_path / "sync.sqlite3"
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    rfc_order = {
        "sap_order": "7577710", "area": "TBM", "equipment": "L504-HF205",
        "description": "RFC", "detail": "", "occurred_at": "20/08/2026 01:15",
        "status": "ZM01", "downtime": 0, "work": 0, "notification": "1002040001",
    }
    web_order = {**rfc_order, "description": "Reporte web", "downtime": 98}
    monkeypatch.setattr(sync_sources, "load_rfc_orders", lambda selected_date, **kwargs: (
        [rfc_order], {"status": "ok", "kind": "rfc", "detail": "RFC"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [web_order], {"status": "ok", "kind": "live", "detail": "Web"}
    ))
    monkeypatch.setattr(sync_sources, "load_closed_redtags", lambda *args: ([], {"status": "unavailable"}))
    monkeypatch.setattr(sync_sources, "load_redtag_assignment_cards", lambda *args: ([], {"status": "unavailable"}))
    monkeypatch.setattr(sync_sources, "load_oee_breakdowns", lambda *args: {"status": "unavailable"})

    sync_sources.sync_day(date(2026, 8, 20))

    orders = database.list_sap_orders(database_path, "2026-08-20")
    assert orders[0]["downtime"] == 98
    assert orders[0]["description"] == "Reporte web"


def test_rfc_sync_saves_web_orders_missing_from_rfc(tmp_path, monkeypatch):
    import sync_sources

    database_path = tmp_path / "sync.sqlite3"
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    web_order = {
        "sap_order": "7577711", "area": "TBM", "equipment": "L504-HF205",
        "description": "Reporte web", "detail": "", "occurred_at": "20/08/2026 01:15",
        "status": "Orden Notificada", "downtime": 25, "work": 0, "notification": "",
    }
    monkeypatch.setattr(sync_sources, "load_rfc_orders", lambda selected_date, **kwargs: (
        [], {"status": "ok", "kind": "rfc", "detail": "RFC"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [web_order], {"status": "ok", "kind": "live", "detail": "Web"}
    ))
    monkeypatch.setattr(sync_sources, "load_closed_redtags", lambda *args: ([], {"status": "unavailable"}))
    monkeypatch.setattr(sync_sources, "load_redtag_assignment_cards", lambda *args: ([], {"status": "unavailable"}))
    monkeypatch.setattr(sync_sources, "load_oee_breakdowns", lambda *args: {"status": "unavailable"})

    sync_sources.sync_day(date(2026, 8, 20))

    orders = database.list_sap_orders(database_path, "2026-08-20")
    assert [(order["sap_order"], order["downtime"], order["status"]) for order in orders] == [
        ("7577711", 25, "Orden Notificada")
    ]


def test_sync_completes_unmatched_web_work_and_rfc_downtime(tmp_path, monkeypatch):
    database_path = tmp_path / "sync.sqlite3"
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    common = {
        "area": "TBM", "equipment": "HF205", "description": "Falla", "detail": "",
        "occurred_at": "20/08/2026 01:15", "status": "Pendiente", "downtime": 0,
        "work": 0, "work_reported": False, "notification": "",
    }
    rfc_order = {**common, "sap_order": "7577710", "notification": "1002040001", "work_reported": True}
    web_order = {**common, "sap_order": "7577711"}
    monkeypatch.setattr(sync_sources, "load_rfc_operational_day", lambda *args: (
        [rfc_order], {"status": "ok", "kind": "rfc", "detail": "RFC"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [web_order], {"status": "ok", "kind": "live", "detail": "Web"}
    ))
    detail = {"notification_key": "1002040001", "equipment": "Equipo", "stop_confirmed": 1,
              "minutes": 25, "defect_type": "unknown"}
    monkeypatch.setattr(sync_sources, "load_unmatched_sap_data", lambda web, rfc: (
        {"000007577711": 0.5}, [detail], 0
    ))

    sync_sources.sync_day(date(2026, 8, 20), current_shift_only=True)

    orders = {order["sap_order"]: order for order in database.list_sap_orders(database_path, "2026-08-20")}
    assert orders["7577710"]["downtime"] == 25
    assert orders["7577711"]["work"] == 0.5
    assert orders["7577711"]["work_reported"] == 1
    with database.connect(database_path) as connection:
        assert connection.execute("SELECT minutes FROM sap_damage_details WHERE notification_key = ?", ("1002040001",)).fetchone()[0] == 25


def test_rfc_operational_day_includes_previous_day_night_orders(monkeypatch):
    import sync_sources

    previous_night_order = {
        "sap_order": "7577701", "area": "TBM", "equipment": "L504-HF205",
        "description": "Inicio turno noche", "detail": "", "occurred_at": "19/08/2026 23:15",
        "status": "ZM01", "downtime": 0, "work": 0, "notification": "1002039991",
    }
    current_day_order = {
        "sap_order": "7577710", "area": "TBM", "equipment": "L504-HF205",
        "description": "Madrugada", "detail": "", "occurred_at": "20/08/2026 01:15",
        "status": "ZM01", "downtime": 0, "work": 0, "notification": "1002040001",
    }

    def load_orders(report_date, **kwargs):
        orders = [previous_night_order] if report_date.isoformat() == "2026-08-19" else [current_day_order]
        return orders, {"status": "ok", "kind": "rfc", "detail": "RFC"}

    monkeypatch.setattr(sync_sources, "load_rfc_orders", load_orders)

    orders, source = sync_sources.load_rfc_operational_day(date(2026, 8, 20))

    assert [order["sap_order"] for order in orders] == ["7577701", "7577710"]
    assert source["status"] == "ok"


def test_rfc_operational_day_marks_missing_calendar_day_as_partial(monkeypatch):
    def load_orders(report_date, **kwargs):
        if report_date.day == 19:
            return [], {"status": "unavailable", "kind": "rfc", "detail": "Sin conexión"}
        return [], {"status": "ok", "kind": "rfc", "detail": "RFC"}

    monkeypatch.setattr(sync_sources, "load_rfc_orders", load_orders)
    _, source = sync_sources.load_rfc_operational_day(date(2026, 8, 20))

    assert source["status"] == "partial"


def test_incomplete_rfc_work_is_saved_and_backup_remains_pending(tmp_path, monkeypatch):
    database_path = tmp_path / "sync.sqlite3"
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    order = {
        "sap_order": "7577711", "area": "TBM", "equipment": "HF205",
        "description": "Falla", "detail": "", "occurred_at": "20/08/2026 01:15",
        "status": "Pendiente", "downtime": 0, "work": 0, "work_reported": False,
        "notification": "1002040001",
    }
    monkeypatch.setattr(sync_sources, "load_rfc_operational_day", lambda *args: (
        [order], {"status": "partial", "kind": "rfc", "detail": "Work incompleto"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [], {"status": "unavailable", "kind": "live", "detail": "Sin conexión"}
    ))

    sync_sources.sync_day(date(2026, 8, 20), current_shift_only=True)

    assert len(database.list_sap_orders(database_path, "2026-08-20")) == 1
    assert database.sap_backup_status(database_path, date(2026, 8, 20), date(2026, 8, 20))["pending_dates"] == ["2026-08-20"]


def test_missing_semaforo_keeps_sap_backup_pending_even_with_complete_rfc(tmp_path, monkeypatch):
    database_path = tmp_path / "sync.sqlite3"
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    monkeypatch.setattr(sync_sources, "load_rfc_operational_day", lambda *args: (
        [], {"status": "ok", "kind": "rfc", "detail": "RFC"}
    ))
    monkeypatch.setattr(sync_sources, "load_sap_operational_day", lambda *args, **kwargs: (
        [], {"status": "unavailable", "kind": "live", "detail": "Sin conexión"}
    ))

    sync_sources.sync_day(date(2026, 8, 20), current_shift_only=True)

    status = database.sap_backup_status(database_path, date(2026, 8, 20), date(2026, 8, 20))
    assert status["pending_dates"] == ["2026-08-20"]


def test_current_shift_rfc_sync_keeps_previous_night_start(monkeypatch):
    import sync_sources

    calls = []

    def load_orders(report_date, include_work=True, **kwargs):
        calls.append((report_date.isoformat(), include_work))
        return [], {"status": "ok", "kind": "rfc", "detail": "RFC"}

    monkeypatch.setattr(sync_sources, "load_rfc_orders", load_orders)

    sync_sources.load_rfc_operational_day(date(2026, 8, 20), current_shift_only=True)

    assert calls == [("2026-08-19", True), ("2026-08-20", True)]


def test_operational_day_orders_supports_three_day_lookback_without_duplicates():
    from sources import operational_day_orders

    orders = [
        {"sap_order": "7577701", "notification": "1002039991", "occurred_at": "18/08/2026 23:15"},
        {"sap_order": "7577701", "notification": "1002039991", "occurred_at": "19/08/2026 00:15"},
        {"sap_order": "7577710", "notification": "1002040001", "occurred_at": "20/08/2026 06:00"},
        {"sap_order": "7577711", "notification": "1002040002", "occurred_at": "20/08/2026 21:00"},
    ]

    result = operational_day_orders(orders, "2026-08-20", lookback_days=3)

    assert [order["sap_order"] for order in result] == ["7577701", "7577710", "7577711"]


def test_sync_day_saves_semaforo_orders_when_rfc_is_unavailable(monkeypatch, tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    web_order = {
        "sap_order": "7577712", "area": "TBM", "equipment": "L504-HF205",
        "description": "Orden Semáforo", "detail": "Turno A",
        "occurred_at": "20/08/2026 16:00", "status": "ZM01", "downtime": 0,
        "work": 12, "notification": "1002040002",
    }
    monkeypatch.setattr(sync_sources, "DATABASE_PATH", database_path)
    monkeypatch.setattr(
        sync_sources, "load_rfc_operational_day",
        lambda *args: ([], {"status": "unavailable", "kind": "rfc", "detail": "RFC caído"}),
    )
    monkeypatch.setattr(
        sync_sources, "load_sap_operational_day",
        lambda *args, **kwargs: ([web_order], {"status": "ok", "kind": "live", "detail": "Semáforo"}),
    )
    monkeypatch.setattr(sync_sources, "load_closed_redtags", lambda *args: ([], {"status": "unavailable"}))
    monkeypatch.setattr(sync_sources, "load_redtag_assignment_cards", lambda *args: ([], {"status": "unavailable"}))
    monkeypatch.setattr(sync_sources, "load_oee_breakdowns", lambda *args: {"status": "unavailable"})

    sync_sources.sync_day(date(2026, 8, 20))

    assert database.list_sap_orders(database_path, "2026-08-20")[0]["work"] == 12


def test_dashboard_includes_previous_day_night_shift_orders(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559001", "area": "TBM", "equipment": "HF201",
            "description": "Inicio de turno noche", "detail": "Falla (AC16729)",
            "occurred_at": "26/07/2026 23:15", "status": "Abierta", "downtime": 15,
        }, {
            "sap_order": "7559002", "area": "TBM", "equipment": "HF202",
            "description": "Madrugada", "detail": "Falla (AC16729)",
            "occurred_at": "27/07/2026 03:00", "status": "Abierta", "downtime": 10,
        }],
    )
    client.application.config["SAP_REPORT_URL"] = "http://127.0.0.1:1/reporte/{date}"

    payload = client.get("/api/dashboard?date=2026-07-27").get_json()

    assert payload["metrics"]["sap_orders"] == 2
    assert [order["sap_order"] for order in payload["sap_orders"]] == ["7559001", "7559002"]
    assert {order["sap_shift"] for order in payload["sap_orders"]} == {"Noche"}


def test_oee_breakdown_parser_reads_minutes_and_frequency():
    content = b"""<Results><Row><OEE_GROUP_UID>E83EE9F00D3836DAE0436682660A89C3</OEE_GROUP_UID>
        <DOWN_TIME_MINUTES>157.39</DOWN_TIME_MINUTES><DOWNTIME_PERCENT>1.87</DOWNTIME_PERCENT>
        <FREQUENCY>75</FREQUENCY><TOTAL_PRODUCT_COUNT>410</TOTAL_PRODUCT_COUNT></Row></Results>"""

    assert parse_oee_breakdown(content) == {
        "percent": 1.87,
        "minutes": 157.39,
        "frequency": 75,
        "total_product_count": 410,
    }


def test_aps_range_queries_operational_days_across_years(monkeypatch):
    observed = {}
    def fake_fetch(url, parameters, timeout):
        observed.update(parameters)
        assert timeout == 5
        return b"<Results><Row><OEE_GROUP_UID>E83EE9F00D3836DAE0436682660A89C3</OEE_GROUP_UID><DOWN_TIME_MINUTES>120</DOWN_TIME_MINUTES><DOWNTIME_PERCENT>2.5</DOWNTIME_PERCENT></Row></Results>"
    monkeypatch.setattr(oee_source, "_fetch", fake_fetch)
    result = oee_source.load_oee_breakdown_range("http://example.test", date(2025, 12, 31), date(2026, 1, 2))
    assert observed["ARG_TRANS_START_DATE"] == "2025/12/30 23:00:00"
    assert observed["ARG_TRANS_END_DATE"] == "2026/01/02 23:00:00"
    assert (result["percent"], result["minutes"]) == (2.5, 120)


def test_aps_range_distinguishes_empty_and_invalid_results(monkeypatch):
    monkeypatch.setattr(oee_source, "_fetch", lambda *args, **kwargs: b"<Results/>")
    assert oee_source.load_oee_breakdown_range("http://example.test", date(2026, 1, 1), date(2026, 1, 1)) is None
    monkeypatch.setattr(oee_source, "_fetch", lambda *args, **kwargs: b"<Results><Row><OEE_GROUP_UID>E83EE9F00D3836DAE0436682660A89C3</OEE_GROUP_UID><DOWN_TIME_MINUTES>12</DOWN_TIME_MINUTES></Row></Results>")
    assert oee_source.load_oee_breakdown_range("http://example.test", date(2026, 1, 1), date(2026, 1, 1)) is None
    monkeypatch.setattr(oee_source, "_fetch", lambda *args, **kwargs: b"<Results><Row><OEE_GROUP_UID>E83EE9F00D3836DAE0436682660A89C3</OEE_GROUP_UID><DOWN_TIME_MINUTES>12</DOWN_TIME_MINUTES><DOWNTIME_PERCENT>NaN</DOWNTIME_PERCENT></Row></Results>")
    with pytest.raises(ValueError):
        oee_source.load_oee_breakdown_range("http://example.test", date(2026, 1, 1), date(2026, 1, 1))


def test_kpis_aps_breakdown_returns_range_and_reports_failures(client, monkeypatch):
    application = client.application
    application.config["OEE_BREAKDOWN_URL"] = "http://example.test"
    calls = []
    def load_range(url, start, end):
        calls.append((start, end))
        return {"percent": 2.5, "minutes": 120}
    monkeypatch.setattr("app.load_oee_breakdown_range", load_range)
    today = date.today()
    yesterday = today - timedelta(days=1)
    start = yesterday - timedelta(days=1)
    url = f"/api/kpis/aps-breakdown?start_date={start}&end_date={yesterday}"
    response = client.get(url)
    assert response.status_code == 200
    assert response.get_json()["source"] == "aps_guardado"
    assert response.get_json()["updated_at"]
    assert response.get_json()["percent"] == 2.5
    assert calls == [(start, yesterday)]
    response = client.get(url)
    assert response.get_json()["source"] == "sqlite"
    assert len(calls) == 1
    live_url = f"/api/kpis/aps-breakdown?start_date={start}&end_date={today}"
    assert client.get(live_url).get_json()["source"] == "aps"
    assert calls[-1] == (start, today)
    assert client.get("/api/kpis/aps-breakdown?start_date=2026-01-02&end_date=2026-01-01").status_code == 400
    monkeypatch.setattr("app.load_oee_breakdown_range", lambda *args: None)
    assert client.get(live_url).status_code == 503
    assert client.get(url).get_json()["source"] == "sqlite"
    def fail(*args):
        raise TimeoutError("detalle interno")
    monkeypatch.setattr("app.load_oee_breakdown_range", fail)
    response = client.get(live_url)
    assert response.status_code == 502
    assert "detalle interno" not in response.get_data(as_text=True)
    missing_url = f"/api/kpis/aps-breakdown?start_date={yesterday}&end_date={yesterday}"
    assert client.get(missing_url).status_code == 502


def test_aps_daily_sync_refreshes_exact_ranges_and_retains_failed_snapshot(client, monkeypatch):
    import sync_aps_ranges

    db_path = client.application.config["DATABASE"]
    database.save_aps_breakdown_range(db_path, "2026-01-01", "2026-01-02", {"percent": 1, "minutes": 10})
    calls = []

    def load_range(url, start, end):
        calls.append((start.isoformat(), end.isoformat()))
        if start == date(2026, 1, 1) and end == date(2026, 1, 2):
            raise TimeoutError("APS")
        return {"percent": 2, "minutes": 20}

    monkeypatch.setattr(sync_aps_ranges, "load_oee_breakdown_range", load_range)
    with pytest.raises(RuntimeError, match="1 rangos"):
        sync_aps_ranges.refresh_aps_history(db_path, "http://example.test", date(2026, 2, 1))
    assert set(calls) == {("2026-01-01", "2026-01-02"), ("2026-01-01", "2026-01-31"), ("2026-01-31", "2026-01-31")}
    assert database.get_aps_breakdown_range(db_path, "2026-01-01", "2026-01-02")["percent"] == 1
    assert database.get_aps_breakdown_range(db_path, "2026-01-01", "2026-01-31")["percent"] == 2


def test_sap_export_version_changes_after_orders_and_work(client, monkeypatch):
    db_path = client.application.config["DATABASE"]
    before = client.get("/api/kpis/sap-version").get_json()["version"]
    order = {"sap_order": "123", "area": "TBM", "equipment": "HF101", "description": "",
             "detail": "", "occurred_at": "2026-01-01 10:00:00", "status": "Orden notificada",
             "downtime": 0, "work": 0, "work_reported": False, "notification": ""}
    database.save_sap_orders(db_path, [order], source_kind="web")
    after_order = client.get("/api/kpis/sap-version").get_json()["version"]
    assert after_order > before
    database.enrich_sap_work(db_path, [{**order, "work": 2, "work_reported": True}])
    latest = client.get("/api/kpis/sap-version").get_json()["version"]
    assert latest > after_order
    monkeypatch.setattr("reliability.compute_kpis", lambda *args: {})
    assert client.get("/api/kpis?start_date=2026-01-01&end_date=2026-01-01").get_json()["sap_export_version"] == latest
    def unexpected_kpis(*args):
        raise AssertionError("Breakdown no debe recalcular MTTR")
    monkeypatch.setattr("reliability.compute_kpis", unexpected_kpis)
    result = client.get("/api/kpis/sap-breakdown?start_date=2026-01-01&end_date=2026-01-01")
    assert result.status_code == 200
    assert "sap_offenders_coverage" in result.get_json()


def test_oee_breakdown_parser_reads_product_count_when_total_is_not_present():
    content = b"""<Results><Row><OEE_GROUP_UID>E83EE9F00D3836DAE0436682660A89C3</OEE_GROUP_UID>
        <DOWN_TIME_MINUTES>12</DOWN_TIME_MINUTES><DOWNTIME_PERCENT>1.5</DOWNTIME_PERCENT>
        <FREQUENCY>3</FREQUENCY><PRODUCT_COUNT>250</PRODUCT_COUNT></Row></Results>"""

    assert parse_oee_breakdown(content)["total_product_count"] == 250


def test_oee_breakdown_parser_reads_product_count_from_aps_total_row():
    content = b"""<Results>
        <Row><GROUPING_ID>0</GROUPING_ID><OEE_GROUP_UID>E83EE9F00D3836DAE0436682660A89C3</OEE_GROUP_UID>
        <DOWN_TIME_MINUTES>102.19</DOWN_TIME_MINUTES><DOWNTIME_PERCENT>2.03</DOWNTIME_PERCENT>
        <FREQUENCY>29</FREQUENCY><PRODUCT_COUNT/></Row>
        <Row><GROUPING_ID>127</GROUPING_ID><PRODUCT_COUNT>1850</PRODUCT_COUNT></Row>
        </Results>"""

    assert parse_oee_breakdown(content)["total_product_count"] == 1850


def test_oee_monthly_window_uses_selected_month(monkeypatch):
    windows = []

    def load_period(summary_url, detail_url, user, start, end, include_details):
        windows.append((start, end, include_details))
        return {
            "percent": 0,
            "minutes": 0,
            "frequency": 0,
            "total_product_count": 0,
            "top_reasons": [],
            "error": None,
        }

    monkeypatch.setattr(oee_source, "_load_period", load_period)
    monkeypatch.setattr(
        oee_source,
        "_load_breakdown_target",
        lambda target_url, month: {"percent": 3.18, "status": "ok", "detail": "Objetivo fijo"},
    )

    result = oee_source.load_oee_breakdowns(
        "2026-07-30", "summary", selected_month="2026-06"
    )

    monthly_window = next(window for window in windows if window[0].date().isoformat() == "2026-05-31")
    night_window = next(
        window
        for window in windows
        if window[2] and window[0].hour == 23
    )
    assert night_window[0].isoformat() == "2026-07-29T23:00:00"
    assert night_window[1].isoformat() == "2026-07-30T07:00:00"
    assert monthly_window[0].isoformat() == "2026-05-31T23:00:00"
    assert monthly_window[1].isoformat() == "2026-06-30T23:00:00"
    assert monthly_window[2] is False
    assert result["month"] == "2026-06"


def test_oee_breakdowns_enriches_each_shift_before_persisting(monkeypatch):
    enriched_windows = []

    monkeypatch.setattr(oee_source, "_load_period", lambda *args: {
        "percent": 1, "minutes": 10, "frequency": 1, "total_product_count": 1,
        "top_reasons": [{"machine": "HF101", "reason": "Falla", "minutes": 10, "frequency": 1}],
        "error": None,
    })
    monkeypatch.setattr(oee_source, "_load_breakdown_target", lambda *args: {
        "percent": 3.18, "status": "ok", "detail": "Objetivo fijo",
    })

    def enrich(period, start, end):
        enriched_windows.append((start, end))
        return {**period, "top_reasons": [{**period["top_reasons"][0], "lost_production": 8.5}]}

    monkeypatch.setattr(oee_source, "_enrich_period_machine_details", enrich)

    result = oee_source.load_oee_breakdowns("2026-07-30", "summary")

    assert len(enriched_windows) == 3
    assert all(
        result["daily_by_shift"][shift]["top_reasons"][0]["lost_production"] == 8.5
        for shift in ("Noche", "Mañana", "Tarde")
    )


def test_breakdown_target_parser_converts_build_hours_to_percent():
    payload = [[0] * 12 for _ in range(11)]
    payload[1][6] = 30.77
    payload[10][6] = 366

    target = parse_breakdown_target(__import__("json").dumps(payload).encode(), 7)

    assert target == {"percent": 2.07, "status": "ok", "detail": "Ingeniería · AREA-BUILD"}


def test_oee_crosstab_parser_sorts_all_breakdown_reasons_for_comparison():
    rows = "".join(
        f"<Row><OEE_GROUP>Breakdown Maintenance</OEE_GROUP><MACH_PART_NAME>HF20{index}</MACH_PART_NAME>"
        f"<DOWNTIME_DESCRIPTION>Falla {index}</DOWNTIME_DESCRIPTION><DOWNTIME_MINUTES>{index}</DOWNTIME_MINUTES>"
        f"<FREQUENCY>{index}</FREQUENCY></Row>" for index in range(1, 5)
    )

    result = parse_oee_breakdown_details(f"<Results>{rows}</Results>".encode())

    assert [row["machine"] for row in result] == ["HF204", "HF203", "HF202", "HF201"]


def test_oee_crosstab_parser_keeps_aps_crew_shift_and_blank_frequency():
    content = b"""<Results><Row><OEE_GROUP>Breakdown Maintenance</OEE_GROUP>
        <MACH_PART_NAME>HF305</MACH_PART_NAME><DOWNTIME_DESCRIPTION>HMI BOT</DOWNTIME_DESCRIPTION>
        <DOWNTIME_MINUTES>48.77</DOWNTIME_MINUTES><FREQUENCY/><CREW>A</CREW><SHIFT_NUM>1</SHIFT_NUM>
        </Row></Results>"""

    result = parse_oee_breakdown_details(content)

    assert result == [{
        "machine": "HF305", "reason": "HMI BOT", "minutes": 48.77, "frequency": 0,
        "crew": "A", "shift_num": "1",
    }]


def test_machine_breakdown_detail_parser_reads_percentage_metrics():
    content = b"""<Results><Row><MACH_PART_NAME>HF103</MACH_PART_NAME>
        <DOWNTIME_DESCRIPTION>Engineering/Main Tread Knife</DOWNTIME_DESCRIPTION>
        <DOWNTIME_PERCENT>19.37</DOWNTIME_PERCENT><FREQ_CNT_PERCENT>1.92</FREQ_CNT_PERCENT>
        <LOST_PRODUCTION>59.2</LOST_PRODUCTION><AVG_SPEC_CYCLE_TIME>00:01:10</AVG_SPEC_CYCLE_TIME>
        </Row></Results>"""

    assert parse_machine_breakdown_details(content) == [{
        "machine": "HF103", "reason": "Engineering/Main Tread Knife",
        "minutes": 0.0, "frequency": 0,
        "breakdown_percent": 19.37, "frequency_percent": 1.92,
        "lost_production": 59.2, "average_spec_cycle_time": "00:01:10",
    }]


def test_breakdown_lost_production_parser_sums_aps_units():
    content = b"""<Results>
        <Row><LOST_PRODUCTION>39.4</LOST_PRODUCTION></Row>
        <Row><LOST_PRODUCTION>12.9</LOST_PRODUCTION></Row>
        <Row><LOST_PRODUCTION/></Row>
        </Results>"""

    assert parse_breakdown_lost_production(content) == 52.3


def test_spec_cycle_time_summary_uses_observed_production_rate():
    content = b"""<Results>
        <Row><MACH_PART_NAME>HF101</MACH_PART_NAME><SPEC_NAME>SPEC-A</SPEC_NAME><SPEC_CYCLE_TIME>60</SPEC_CYCLE_TIME></Row>
        <Row><MACH_PART_NAME>HF101</MACH_PART_NAME><SPEC_NAME>SPEC-A</SPEC_NAME><SPEC_CYCLE_TIME>00:02:00</SPEC_CYCLE_TIME></Row>
        <Row><MACH_PART_NAME>HF202</MACH_PART_NAME><SPEC_NAME>SPEC-B</SPEC_NAME><SPEC_CYCLE_TIME>30</SPEC_CYCLE_TIME></Row>
        <Row><MACH_PART_NAME>HF202</MACH_PART_NAME><SPEC_NAME/><SPEC_CYCLE_TIME>45</SPEC_CYCLE_TIME></Row>
        <Row><MACH_PART_NAME>HF202</MACH_PART_NAME><SPEC_NAME>SPEC-C</SPEC_NAME><SPEC_CYCLE_TIME>0</SPEC_CYCLE_TIME></Row>
        </Results>"""

    assert summarize_spec_cycle_times(content) == {
        "rows": 5, "valid_rows": 3, "invalid_rows": 2, "unique_specs": 2, "unique_machines": 2,
        "tires_per_minute": 1.1667, "effective_cycle_seconds": 51.429,
        "arithmetic_cycle_seconds": 70.0, "median_cycle_seconds": 60.0,
    }


def test_daily_breakdown_enrichment_preserves_all_reasons_when_detail_fails(monkeypatch):
    period = {
        "top_reasons": [
            {"machine": "HF101", "reason": "Falla A", "minutes": 12.0, "frequency": 2},
            {"machine": "HF201", "reason": "Falla B", "minutes": 8.0, "frequency": 1},
        ],
    }
    monkeypatch.setattr(
        oee_source,
        "_load_machine_breakdown_details",
        lambda machine, start, end: [{
            "machine": "HF101", "reason": "Falla A", "minutes": 12.0, "frequency": 2,
            "breakdown_percent": 4.5,
        }] if machine == "HF101" else [],
    )

    enriched = oee_source._enrich_period_machine_details(
        period, datetime(2026, 9, 2, 23), datetime(2026, 9, 3, 23)
    )

    assert enriched["top_reasons"] == [
        {"machine": "HF101", "reason": "Falla A", "minutes": 12.0, "frequency": 2, "breakdown_percent": 4.5},
        {"machine": "HF201", "reason": "Falla B", "minutes": 8.0, "frequency": 1},
    ]


def test_oee_details_use_native_aps_shift_number():
    periods = {
        shift: {"top_reasons": [], "minutes": 0, "frequency": 0}
        for shift in ("Noche", "Mañana", "Tarde")
    }
    periods["Noche"]["top_reasons"] = [{
        "machine": "HF305", "reason": "HMI BOT", "minutes": 48.77, "frequency": 0,
        "crew": "A", "shift_num": "1",
    }]

    result = oee_source._assign_aps_details_to_native_shift(periods)

    assert result["Noche"]["top_reasons"] == []
    assert result["Mañana"]["top_reasons"][0]["machine"] == "HF305"


def test_dashboard_uses_cached_oee_breakdown_with_total_product_count(client):
    database.save_oee_breakdown(
        client.application.config["DATABASE"],
        "2026-07-22",
        "2026-07",
        {
            "status": "ok",
            "detail": "Breakdown Maintenance · APS",
            "daily_by_shift": {
                "Noche": {"percent": 2.1, "minutes": 15.0, "frequency": 3, "total_product_count": 120, "top_reasons": [], "error": None},
                "Mañana": {"percent": 2.7, "minutes": 36.0, "frequency": 17, "total_product_count": 410, "top_reasons": [], "error": None},
                "Tarde": {"percent": 1.4, "minutes": 11.0, "frequency": 5, "total_product_count": 205, "top_reasons": [], "error": None},
                "all": {"percent": 2.2, "minutes": 62.0, "frequency": 25, "total_product_count": 735, "top_reasons": [], "error": None},
            },
            "monthly": {"percent": 2.0, "minutes": 850.0, "frequency": 320, "total_product_count": 11200, "top_reasons": [], "error": None},
            "month": "2026-07",
            "target": {"percent": 3.18, "status": "ok", "detail": "Objetivo fijo"},
        },
    )

    payload = client.get("/api/dashboard?date=2026-07-22&redtag_month=2026-07").get_json()

    assert payload["oee_breakdown"]["status"] == "local"
    assert payload["oee_breakdown"]["daily_by_shift"]["Mañana"]["percent"] == 2.7
    assert payload["oee_breakdown"]["daily_by_shift"]["Mañana"]["total_product_count"] == 410
    assert payload["metrics"]["oee_total_product_count_by_shift"] == {
        "Noche": 120,
        "Mañana": 410,
        "Tarde": 205,
        "all": 735,
    }


def test_dashboard_does_not_refresh_aps_from_request_parameters(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559011", "area": "TBM", "equipment": "HF201",
            "description": "SAP en caché", "detail": "TURNO A", "occurred_at": "22/07/2026 08:00",
            "status": "ZM01", "downtime": 10,
        }],
    )
    payload = client.get("/api/dashboard?date=2026-07-22&refresh_aps=1").get_json()

    assert payload["sources"]["oee"]["status"] == "unavailable"
    assert payload["sap_orders"][0]["sap_order"] == "7559011"


def test_dashboard_api_preserves_sap_circumstance_work_and_aps_details(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559010", "area": "TBM", "equipment": "HF201",
            "description": "Falla de prueba", "detail": "TURNO A (AC16729)",
            "occurred_at": "22/07/2026 08:00", "status": "ZM01", "downtime": 12,
            "work": 8.5, "notification": "1002000010", "shift_definition": "1",
            "traffic_light_color": 3, "circumstance": "Detalle IW23", "gmct": "GMCT_001",
            "technician": "AC16729",
        }],
    )
    database.save_oee_breakdown(
        client.application.config["DATABASE"],
        "2026-07-22", "2026-07",
        {
            "status": "ok", "detail": "APS disponible",
            "daily_by_shift": {
                "Noche": {"percent": 0, "minutes": 0, "frequency": 0, "total_product_count": 0, "top_reasons": [], "error": None},
                "Mañana": {"percent": 1.5, "minutes": 12, "frequency": 1, "total_product_count": 100, "top_reasons": [], "error": None},
                "Tarde": {"percent": 0, "minutes": 0, "frequency": 0, "total_product_count": 0, "top_reasons": [], "error": None},
                "all": {"percent": 1.5, "minutes": 12, "frequency": 1, "total_product_count": 100, "top_reasons": [], "error": None},
            },
            "monthly": {"percent": 1.5, "minutes": 12, "frequency": 1, "total_product_count": 100, "top_reasons": [], "error": None},
            "month": "2026-07", "target": {"percent": 3.18, "status": "ok", "detail": "Objetivo"},
        },
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    order = next(item for item in payload["sap_orders"] if item["sap_order"] == "7559010")

    assert order["circumstance"] == "Detalle IW23"
    assert order["work"] == 8.5
    assert order["traffic_light_color"] == 3
    assert payload["oee_breakdown"]["daily_by_shift"]["Mañana"]["minutes"] == 12


def test_dashboard_omits_unused_historical_sap_payloads(client):
    database.save_sap_orders(
        client.application.config["DATABASE"],
        [{
            "sap_order": "7559012", "area": "TBM", "equipment": "HF201",
            "description": "Orden diaria", "detail": "TURNO A",
            "occurred_at": "22/07/2026 08:00", "status": "ZM01", "downtime": 12,
        }],
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()

    assert payload["sap_orders"][0]["sap_order"] == "7559012"
    assert "sap_orders_by_period" not in payload
    assert "sap_shift_breakdown_by_period" not in payload


def test_cached_daily_oee_breakdowns_build_monthly_fallback(monkeypatch):
    monkeypatch.setattr(
        database,
        "list_oee_daily_breakdowns",
        lambda *_: {
            "2026-08-01": {
                "Noche": {
                    "percent": 2.0, "minutes": 100.0, "frequency": 5,
                    "total_product_count": 10,
                    "top_reasons": [{"machine": "HF101", "reason": "Falla", "minutes": 100.0, "frequency": 5}],
                },
            },
            "2026-08-02": {
                "Tarde": {
                    "percent": 1.0, "minutes": 50.0, "frequency": 3,
                    "total_product_count": 20,
                    "top_reasons": [{"machine": "HF101", "reason": "Falla", "minutes": 50.0, "frequency": 3}],
                },
            },
        },
    )

    result = database.aggregate_oee_daily_breakdowns("unused", "2026-08-01", "2026-08-02")

    assert result["percent"] == 1.5
    assert result["minutes"] == 150.0
    assert result["frequency"] == 8
    assert result["top_reasons"] == [{"machine": "HF101", "reason": "Falla", "minutes": 150.0, "frequency": 8}]


def test_cached_daily_oee_breakdowns_recalculates_reason_percentage_metrics(monkeypatch):
    monkeypatch.setattr(
        database,
        "list_oee_daily_breakdowns",
        lambda *_: {
            "2026-08-01": {"all": {"percent": 0, "minutes": 0, "frequency": 0, "total_product_count": 0,
                "top_reasons": [{"machine": "HF101", "reason": "Falla", "minutes": 10.0, "frequency": 2,
                    "breakdown_percent": 5.0, "frequency_percent": 10.0, "lost_production": 4.0}]}},
            "2026-08-02": {"all": {"percent": 0, "minutes": 0, "frequency": 0, "total_product_count": 0,
                "top_reasons": [{"machine": "HF101", "reason": "Falla", "minutes": 20.0, "frequency": 3,
                    "breakdown_percent": 10.0, "frequency_percent": 15.0, "lost_production": 6.0}]}},
        },
    )

    result = database.aggregate_oee_daily_breakdowns("unused", "2026-08-01", "2026-08-02")

    assert result["top_reasons"] == [{
        "machine": "HF101", "reason": "Falla", "minutes": 30.0, "frequency": 5,
        "breakdown_percent": 7.5, "frequency_percent": 12.5, "lost_production": 10.0,
    }]


def test_cached_daily_oee_breakdowns_handles_mixed_lost_production_history(monkeypatch):
    monkeypatch.setattr(
        database,
        "list_oee_daily_breakdowns",
        lambda *_: {
            "2026-08-01": {"Noche": {"percent": 0, "minutes": 10, "frequency": 1,
                "total_product_count": 0, "top_reasons": [{
                    "machine": "HF101", "reason": "Falla", "minutes": 10, "frequency": 1,
                }]}},
            "2026-08-02": {"Noche": {"percent": 0, "minutes": 20, "frequency": 2,
                "total_product_count": 0, "top_reasons": [{
                    "machine": "HF101", "reason": "Falla", "minutes": 20, "frequency": 2,
                    "lost_production": 8.5,
                }]}},
        },
    )

    result = database.aggregate_oee_daily_breakdowns("unused", "2026-08-01", "2026-08-02")

    assert result["top_reasons"][0]["lost_production"] == 8.5


def test_oee_cache_keeps_previous_offenders_when_detail_refresh_times_out(client):
    database_path = client.application.config["DATABASE"]
    success = {
        "status": "ok", "detail": "APS",
        "daily_by_shift": {
            shift: {"percent": 1, "minutes": 5, "frequency": 1, "total_product_count": 10, "top_reasons": [{"machine": "HF201", "reason": "Falla", "minutes": 5, "frequency": 1}], "error": None}
            for shift in ("Noche", "Mañana", "Tarde", "all")
        },
        "monthly": {"percent": 1, "minutes": 5, "frequency": 1, "total_product_count": 10, "top_reasons": [], "error": None},
        "month": "2026-07", "target": {},
    }
    timeout = {
        **success,
        "status": "partial",
        "daily_by_shift": {
            shift: {**period, "top_reasons": [], "error": "Detalle APS no disponible: timed out"}
            for shift, period in success["daily_by_shift"].items()
        },
    }
    database.save_oee_breakdown(database_path, "2026-07-22", "2026-07", success)
    database.save_oee_breakdown(database_path, "2026-07-22", "2026-07", timeout)

    cached = database.load_oee_breakdown(database_path, "2026-07-22", "2026-07")

    assert cached["daily_by_shift"]["Noche"]["top_reasons"][0]["machine"] == "HF201"
    assert cached["daily_by_shift"]["Noche"]["minutes"] == 5
    assert cached["daily_by_shift"]["Noche"]["error"] is None


def test_closed_redtag_is_grouped_by_operational_shift_and_technician(client):
    seed_closed_redtag(
        client,
        tag_number="RT-1001",
        technician="AC01397",
        closed_at="2026-07-22T07:30:00",
        description="Sensor reemplazado",
        subsystem_code="15000",
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    assert payload["metrics"]["redtags_by_shift"] == {"D": 1}
    assert payload["metrics"]["redtags_daily_by_shift"] == {"D": 1}
    assert payload["metrics"]["redtags_closed_daily"] == 1
    assert payload["metrics"]["closures_by_technician"] == {"Darwin Sanchez": 1}
    assert payload["redtags"][0]["shift"] == "D"
    assert payload["redtags"][0]["subsystem_code"] == "015000"
    assert payload["redtags"][0]["subsystem_path"] == "ELECTRICAL PANELS"


def test_closed_redtag_from_unconfigured_technician_is_grouped_as_pm(client):
    seed_closed_redtag(
        client,
        tag_number="RT-PM-UNCONFIGURED",
        technician="EXTERNAL.USER",
        closed_at="2026-07-22T07:30:00",
        description="Cierre externo",
        subsystem_code="6100",
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()

    assert payload["metrics"]["redtags_by_shift"] == {"PM": 1}
    assert payload["redtags"][0]["shift"] == "PM"


def test_redtag_shift_counts_include_the_selected_month_not_only_the_day(client):
    for tag_number, closed_at in (("RT-MONTH-1", "2026-07-03T07:30:00"), ("RT-MONTH-2", "2026-07-22T07:30:00")):
        seed_closed_redtag(
            client,
            tag_number=tag_number,
            technician="AC01397",
            closed_at=closed_at,
            subsystem_code="6100",
        )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    assert len(payload["redtags"]) == 2
    assert payload["metrics"]["redtags_closed"] == 2
    assert payload["metrics"]["redtags_by_shift"] == {"C": 1, "D": 1}
    assert payload["metrics"]["redtags_closed_daily"] == 1
    assert payload["metrics"]["redtags_daily_by_shift"] == {"D": 1}


def test_redtag_month_filter_is_independent_from_sap_date(client):
    seed_closed_redtag(
        client,
        tag_number="RT-JUNE",
        technician="AC01397",
        closed_at="2026-06-12T07:30:00",
        subsystem_code="6100",
    )

    payload = client.get("/api/dashboard?date=2026-07-22&redtag_month=2026-06").get_json()
    assert payload["metrics"]["redtag_month"] == "2026-06"
    assert payload["metrics"]["redtags_closed"] == 1
    assert payload["metrics"]["redtags_by_shift"] == {"C": 1}


def test_redtag_month_filter_does_not_hide_selected_date_aps(client):
    database.save_oee_breakdown(
        client.application.config["DATABASE"],
        "2026-07-22",
        "2026-07",
        {
            "status": "ok", "detail": "APS", "month": "2026-07",
            "daily_by_shift": {
                shift: {"percent": 1, "minutes": 10, "frequency": 1, "total_product_count": 100, "top_reasons": [], "error": None}
                for shift in ("Noche", "Mañana", "Tarde", "all")
            },
            "monthly": {"percent": 1, "minutes": 10, "frequency": 1, "total_product_count": 100, "top_reasons": [], "error": None},
            "target": {"percent": 3.18, "status": "ok", "detail": "Objetivo"},
        },
    )

    payload = client.get("/api/dashboard?date=2026-07-22&redtag_month=2026-06").get_json()

    assert payload["oee_breakdown"]["status"] == "local"
    assert payload["oee_breakdown"]["daily_by_shift"]["all"]["minutes"] == 10


def test_assignment_is_hidden_when_closed_on_selected_date(client):
    database.save_redtag_assignment_cards(
        client.application.config["DATABASE"],
        [{
            "tag_number": "RT-ASSIGNED", "notification": "1002000001", "assigned_to": "AC01397",
            "machine": "HF203", "created_at": "2026-07-20T08:00:00", "status": "1", "description": "Pendiente",
        }],
    )
    database.save_closed_redtag(
        client.application.config["DATABASE"],
        {
            "tag_number": "RT-ASSIGNED", "division": "Div-B", "department": "HVA", "machine": "HF203",
            "technician": "AC01397", "closed_at": "2026-07-22T07:30:00", "description": "Cerrada",
            "subsystem_code": "006100", "subsystem_path": "HF203-006100", "sap_order": "7559000",
            "sap_notification": "1002000001",
        },
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    performance = next(
        item for item in payload["metrics"]["redtag_technician_performance"]
        if item["technician"] == "Darwin Sanchez"
    )

    assert performance["assigned"] == 0
    assert performance["closed"] == 1
    assert payload["redtag_assignment_cards"] == []


def test_open_redtag_assignment_from_another_day_remains_visible(client):
    database.save_redtag_assignment_cards(
        client.application.config["DATABASE"],
        [{
            "tag_number": "RT-OPEN", "notification": "1002000002", "assigned_to": "AC01397",
            "machine": "HF101", "created_at": "2026-08-25T16:07:15", "status": "1",
            "description": "Pendiente desde agosto",
        }],
    )

    payload = client.get("/api/dashboard?date=2026-09-14&redtag_month=2026-09").get_json()

    assert [card["tag_number"] for card in payload["redtag_assignment_cards"]] == ["RT-OPEN"]


def test_redtag_assignment_uses_cached_directory_name_for_unlisted_user(client):
    database.save_redtag_assignment_cards(
        client.application.config["DATABASE"],
        [{
            "tag_number": "RT-DIRECTORY", "notification": "1002050003", "assigned_to": "AA90000",
            "machine": "HF101", "created_at": "2026-09-01T08:00:00", "status": "Abierto",
            "description": "Pendiente",
        }],
    )
    database.save_redtag_directory_users(
        client.application.config["DATABASE"], [{"user_id": "AA90000", "name": "Nombre Directorio"}]
    )

    payload = client.get("/api/dashboard?date=2026-09-01&redtag_month=2026-09").get_json()

    assert payload["redtag_assignment_cards"][0]["technician"] == "Nombre Directorio"


def test_directory_result_parser_keeps_only_user_id_and_name():
    parser = _DirectoryResultsParser()
    parser.feed(
        "<table><tr><td>AA90000</td><td>Apellido</td><td>Nombre</td>"
        "<td>nombre.apellido@goodyear.com</td><td>Cargo</td></tr></table>"
    )

    assert parser.user("AA90000") == {"user_id": "AA90000", "name": "Nombre Apellido"}


def test_redtag_assignment_parser_uses_export_headers_and_excludes_closed_cards():
    headers = [
        "OpenName", "OpenLastname", "Creado", "Cerrado", "UserOpen", "Turno", "Área", "Máquina",
        "Subsist", "Etiqueta", "Descrip", "Derram", "Fuga", "Ruido", "Roto", "Dific", "Cont",
        "Riesgo", "Falla_Maq", "Repetitiva", "Propues", "Prioridad", "Orden", "Coment", "UserClose",
        "Aviso", "UserAssigned", "Sap-Máquina", "Presión", "Decibeles",
    ]
    open_card = [
        "ENRIQUE", "RODRIGUEZ", "2026-08-25 16:07:15", "", "AA07000", "D", "HVA", "HF101",
        "Transfer Ring", "13342", "perdida de aceite", "1", "ACE", "0", "1", "LI", "1", "1", "1",
        "", "1", "", "", "", "", "1002050001", "AA01171", "HF101", "0", "0",
    ]
    closed_card = [*open_card]
    closed_card[3] = "2026-09-01 10:00:00"
    closed_card[9] = "13343"

    cards = parse_redtag_assignment_cards(__import__("json").dumps([headers, headers, open_card, closed_card]).encode())

    assert cards == [{
        "tag_number": "13342", "notification": "1002050001", "assigned_to": "AA01171", "machine": "HF101",
        "created_at": "2026-08-25T16:07:15", "status": "Abierto", "description": "perdida de aceite",
    }]


def test_redtag_assignment_parser_ignores_non_open_status_without_headers():
    open_card = ["2026-08-25 16:07:15", "", "AA01171", "HF101", "", "13342", "1002050001", "Pendiente", "", "1", ""]
    closed_card = [*open_card]
    closed_card[5] = "13343"
    closed_card[9] = "2"

    cards = parse_redtag_assignment_cards(__import__("json").dumps([open_card, closed_card]).encode())

    assert [card["tag_number"] for card in cards] == ["13342"]


def test_redtag_assignment_snapshot_removes_cards_missing_from_source(client):
    database_path = client.application.config["DATABASE"]
    current_card = {
        "tag_number": "RT-CURRENT", "notification": "1002050101", "assigned_to": "AC01397",
        "machine": "HF101", "created_at": "2026-09-01T08:00:00", "status": "Abierto", "description": "Vigente",
    }
    stale_card = {
        "tag_number": "RT-STALE", "notification": "1002050102", "assigned_to": "AC01397",
        "machine": "HF102", "created_at": "2026-08-01T08:00:00", "status": "Abierto", "description": "Antigua",
    }
    database.save_redtag_assignment_cards(database_path, [current_card, stale_card])

    database.save_redtag_assignment_cards(database_path, [current_card], replace_snapshot=True)

    assert database.list_redtag_assignment_cards(database_path) == [current_card]


def test_redtag_http_api_is_read_only(client):
    response = client.post("/api/redtags/closed", json={})

    assert response.status_code == 404


def test_subsystem_number_resolves_hf203_sap_tree(client):
    response = client.get("/api/subsystems/6100?machine=HF203")

    assert response.status_code == 200
    assert response.get_json() == {
        "machine": "HF203",
        "code": "006100",
        "technical_location": "L504-HF203-006100",
        "hierarchy": ["HF203-006100"],
        "path": "HF203-006100",
    }


def test_asrs_cannot_resolve_hf_subsystem(client):
    response = client.get("/api/subsystems/6100?machine=ASRS")

    assert response.status_code == 400


def test_shift_can_be_updated(client):
    authenticate_admin(client)
    response = client.post(
        "/api/shifts",
        json={"name": "A", "start_time": "01:00", "end_time": "07:00", "color": "#123456", "enabled": True},
    )

    assert response.status_code == 201
    assert response.get_json()["start_time"] == "01:00"


def test_breakdown_target_can_be_updated_by_administrator(client):
    authenticate_admin(client)

    response = client.post("/api/breakdown-target", json={"target_percent": 2.75})
    dashboard = client.get("/api/dashboard?date=2026-07-22")

    assert response.status_code == 200
    assert response.get_json() == {"target_percent": 2.75}
    assert dashboard.get_json()["breakdown_target_percent"] == 2.75


def test_operational_schedule_overrides_configured_technician_shift(client):
    authenticate_admin(client)
    technician = client.post(
        "/api/technicians",
        json={"employee_id": "AC14790", "name": "Técnico prueba", "shift_name": "C"},
    )
    assert technician.status_code == 201

    seed_closed_redtag(
        client,
        tag_number="RT-TECH-SHIFT",
        technician="AC14790",
        closed_at="2026-07-22T07:30:00",
        description="Prueba",
        subsystem_code="6100",
    )
    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    assert payload["redtags"][0]["shift"] == "D"


def test_operational_schedule_matches_pdf_for_august_night_and_free_shift(client):
    database_path = client.application.config["DATABASE"]
    schedule = database.list_operational_turns_for_aps_dates(
        database_path, "2026-08-10", "2026-08-10"
    )
    with database.connect(database_path) as connection:
        row = connection.execute(
            """
            SELECT free_shift FROM operational_shift_schedule
            WHERE schedule_date = ? AND sap_shift = 'Noche'
            """,
            ("2026-08-09",),
        ).fetchone()

    assert schedule["2026-08-10"]["Noche"] == "D"
    assert row["free_shift"] == "C"


def test_operational_schedule_preserves_manual_confirmation(client):
    database_path = client.application.config["DATABASE"]
    with database.connect(database_path) as connection:
        connection.execute(
            """
            UPDATE operational_shift_schedule
            SET shift_name = 'A', free_shift = 'D', source = 'Calendario operativo confirmado'
            WHERE schedule_date = '2026-08-10' AND sap_shift = 'Noche'
            """
        )

    database.initialize(database_path)
    schedule = database.list_operational_turns_for_aps_dates(
        database_path, "2026-08-10", "2026-08-10"
    )
    assert schedule["2026-08-10"]["Noche"] == "A"


def test_administrator_can_import_operational_schedule_workbook(client):
    from openpyxl import Workbook

    authenticate_admin(client)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Calendario"
    worksheet.cell(1, 1, 2027)
    worksheet.cell(2, 1, "ENERO")
    worksheet.cell(4, 1, 1)
    worksheet.cell(5, 1, "A")
    worksheet.cell(6, 1, "B")
    worksheet.cell(7, 1, "C")
    worksheet.cell(8, 1, "D")
    content = BytesIO()
    workbook.save(content)

    response = client.post(
        "/api/operational-schedule/import",
        data={"calendar": (BytesIO(content.getvalue()), "calendario-2027.xlsx")},
    )

    assert response.status_code == 201
    assert response.get_json() == {"year": 2027, "days": 1}
    schedule = database.list_operational_turns_for_aps_dates(
        client.application.config["DATABASE"], "2027-01-01", "2027-01-01"
    )
    assert schedule["2027-01-01"] == {"Noche": "A", "Mañana": "B", "Tarde": "C"}


def test_operational_schedule_resolves_new_year_night_on_its_end_date(client):
    database_path = client.application.config["DATABASE"]
    with database.connect(database_path) as connection:
        connection.executemany(
            """
            INSERT INTO operational_shift_schedule (schedule_date, sap_shift, shift_name, free_shift, source)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                ("2031-01-01", "Noche", "B", "A", "Prueba cambio de año"),
                ("2031-01-01", "Mañana", "C", "A", "Prueba cambio de año"),
                ("2031-01-01", "Tarde", "D", "A", "Prueba cambio de año"),
            ),
        )

    schedule = database.list_operational_turns_for_aps_dates(
        database_path, "2031-01-01", "2031-01-01"
    )

    assert schedule["2031-01-01"] == {"Noche": "B", "Mañana": "C", "Tarde": "D"}


def test_unlisted_technician_is_grouped_as_pm(client):
    seed_closed_redtag(
        client,
        tag_number="RT-UNLISTED",
        technician="AC99999",
        closed_at="2026-07-22T07:30:00",
        description="Prueba",
        subsystem_code="6100",
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    assert payload["redtags"][0]["shift"] == "PM"
    assert payload["redtags"][0]["user_close"] == "AC99999"
    assert payload["other_redtags"] == []
    assert payload["metrics"]["closures_by_technician"] == {"AC99999": 1}
    assert payload["metrics"]["closures_by_technician_by_shift"]["PM"] == {"AC99999": 1}


def test_sap_fixed_shift_boundaries_and_author():
    assert sap_shift_for_timestamp("2026-07-22T06:59:59") == "Noche"
    assert sap_shift_for_timestamp("2026-07-22T07:00:00") == "Mañana"
    assert sap_shift_for_timestamp("2026-07-22T15:00:00") == "Tarde"
    assert sap_shift_for_timestamp("2026-07-22T23:00:00") == "Noche"
    assert extract_sap_author("22.07.2026 09:30:38 EST (AC13424) detalle") == "AC13424"
    assert extract_sap_author("22.07.2026 02:30:12 EST (NSAH639) detalle") == "NSAH639"
    assert extract_sap_author("M.ACUÑA") == "M.ACUÑA"


def test_mutation_rejects_wrong_content_type(client):
    authenticate_admin(client)
    response = client.post("/api/shifts", data="not-json", content_type="text/plain")

    assert response.status_code == 415


def test_default_technicians_include_operational_and_pm_groups(client):
    technicians = client.get("/api/technicians").get_json()

    assert len(technicians) == 29
    assert {item["employee_id"] for item in technicians} == {
        "AC16729", "AC13447", "AC32566", "AC75751",
        "AC01397", "AC13515", "AC71055", "AC83429",
        "AC17042", "AA68759", "AC28340", "AC63423",
        "AC13720", "AC43025", "AC17156", "AC81800",
        "AA01171", "AA06598", "AC14790", "AC44144", "AC93439", "AC98979",
        "AC17924", "AC33465", "AC38797", "AC42647", "AA86346", "AC13455", "AC22815",
    }
    assert {shift: sum(item["shift_name"] == shift for item in technicians) for shift in "ABCD"} == {
        "A": 4,
        "B": 4,
        "C": 4,
        "D": 4,
    }
    assert sum(item["shift_name"] == "PM" for item in technicians) == 13


def test_default_technician_name_uses_operational_shift(client):
    seed_closed_redtag(
        client,
        tag_number="RT-JONATHAN",
        technician="Jonathan Castro",
        closed_at="2026-07-22T07:30:00",
        description="Prueba por nombre",
        subsystem_code="6100",
    )

    payload = client.get("/api/dashboard?date=2026-07-22").get_json()
    assert payload["redtags"][0]["shift"] == "D"


def test_administrator_can_remove_pm_technician_without_deleting_history(client):
    authenticate_admin(client)
    database.save_technician(
        client.application.config["DATABASE"],
        {"employee_id": "AC90000", "name": "PM de prueba", "shift_name": "PM", "enabled": 1},
    )

    response = client.delete("/api/technicians/AC90000")

    assert response.status_code == 204
    assert all(item["employee_id"] != "AC90000" for item in database.list_technicians(client.application.config["DATABASE"]))


def test_shift_and_technician_mutations_require_admin(client):
    shift_response = client.post(
        "/api/shifts",
        json={"name": "A", "start_time": "01:00", "end_time": "07:00", "color": "#123456"},
    )
    technician_response = client.post(
        "/api/technicians",
        json={"employee_id": "TEST.USER", "name": "Test User", "shift_name": "A"},
    )

    assert shift_response.status_code == 401
    assert technician_response.status_code == 401


def test_only_allowed_administrator_can_login(client):
    authenticate_admin(client)
    client.post("/api/admin/logout")

    rejected = client.post(
        "/api/admin/login",
        json={"username": "OTHER", "password": "a-secure-test-password"},
    )
    accepted = client.post(
        "/api/admin/login",
        json={"username": "AC14790", "password": "a-secure-test-password"},
    )

    assert rejected.status_code == 401
    assert accepted.status_code == 200


def test_overnight_shift_assignment():
    shifts = [{"name": "D", "start_time": "18:00", "end_time": "00:00", "enabled": 1}]

    assert shift_for_timestamp("2026-07-22T23:15:00", shifts) == "D"
    assert shift_for_timestamp("2026-07-22T12:00:00", shifts) is None


def test_dashboard_exposes_all_aps_machines(client):
    payload = client.get("/api/dashboard?date=2026-08-03&redtag_month=2026-08").get_json()

    assert payload["aps_machines"] == [
        f"HF{series}{number:02d}"
        for series, numbers in [(1, range(1, 7)), (2, range(1, 7)), (3, range(3, 7)), (4, range(3, 7)), (5, range(3, 7))]
        for number in numbers
    ]


def test_dashboard_exposes_sap_user_names_without_assigning_a_shift(client):
    payload = client.get("/api/dashboard?date=2026-08-03&redtag_month=2026-08").get_json()

    assert payload["sap_user_names"]["AC38797"] == "Joaquin Martinez"
    assert payload["sap_user_names"]["AC98979"] == "Fabian Cumsille"
    assert payload["sap_user_names"]["AC16729"] == "Deny Diaz"
    assert payload["sap_user_names"]["AC93439"] == "Abiel Espinoza"


def test_dashboard_resolves_author_from_cached_names_without_changing_user_id(client):
    database_path = client.application.config["DATABASE"]
    database.save_sap_orders(database_path, [
        {"sap_order": "710101", "area": "TBM", "equipment": "HF201", "description": "Prueba", "detail": "Falla (AC16729)", "occurred_at": "03/08/2026 08:00", "status": "ZM01", "downtime": 10},
        {"sap_order": "710102", "area": "TBM", "equipment": "HF201", "description": "Prueba", "detail": "Falla (AC99999)", "occurred_at": "03/08/2026 09:00", "status": "ZM01", "downtime": 10},
    ])
    with database.connect(database_path) as connection:
        connection.execute("INSERT INTO sap_author_directory_cache (user_id, name) VALUES (?, ?)", ("AC16729", "Nombre actualizado"))

    payload = client.get("/api/dashboard?date=2026-08-03&redtag_month=2026-08").get_json()
    orders = {order["sap_order"]: order for order in payload["sap_orders"]}
    assert (orders["710101"]["author"], orders["710101"]["author_name"]) == ("AC16729", "Nombre actualizado")
    assert (orders["710102"]["author"], orders["710102"]["author_name"]) == ("AC99999", "")


def test_author_directory_refreshes_only_stale_users_and_preserves_failed_results(client, monkeypatch):
    import sync_sap_authors

    database_path = client.application.config["DATABASE"]
    database.save_sap_orders(database_path, [
        {"sap_order": "710111", "area": "TBM", "equipment": "HF201", "description": "Prueba", "detail": "Falla (AC12345)", "occurred_at": "03/08/2026 08:00", "status": "ZM01", "downtime": 10},
        {"sap_order": "710112", "area": "TBM", "equipment": "HF201", "description": "Prueba", "detail": "Falla (AC67890)", "occurred_at": "03/08/2026 09:00", "status": "ZM01", "downtime": 10},
    ])
    with database.connect(database_path) as connection:
        connection.execute("INSERT INTO sap_author_directory_cache (user_id, name, checked_at) VALUES (?, ?, datetime('now', '-30 days'))", ("AC67890", "Nombre anterior"))
    calls = []
    def lookup(user_id):
        calls.append(user_id)
        return {"user_id": user_id, "name": "Nombre nuevo"} if user_id == "AC12345" else None
    monkeypatch.setattr(sync_sap_authors, "load_directory_user", lookup)

    assert sync_sap_authors.sync_authors(database_path) == (1, 1)
    assert database.list_sap_author_directory_names(database_path) == {"AC12345": "Nombre nuevo", "AC67890": "Nombre anterior"}
    calls.clear()
    assert sync_sap_authors.sync_authors(database_path) == (0, 1)
    assert calls == ["AC67890"]


def test_dashboard_uses_marked_sap_history_and_exposes_monthly_maximum(client):
    database_path = client.application.config["DATABASE"]
    database.save_sap_orders(
        database_path,
        [
            {"sap_order": "710001", "area": "TBM", "equipment": "HF201", "description": "Menor", "detail": "Falla (AC16729)", "occurred_at": "03/07/2026 08:00", "status": "ZM01", "downtime": 25},
            {"sap_order": "710002", "area": "TBM", "equipment": "HF202", "description": "Mayor", "detail": "Falla (AC16729)", "occurred_at": "04/07/2026 08:00", "status": "ZM01", "downtime": 75},
        ],
    )
    database.mark_sap_history_month(database_path, "2026-07")

    payload = client.get("/api/dashboard?date=2026-07-04&redtag_month=2026-07").get_json()
    maximum = {item["month"]: item["order"] for item in payload["sap_monthly_max_downtime"]}

    assert payload["sources"]["sap"]["kind"] == "sqlite-history"
    assert maximum["2026-07"]["sap_order"] == "710002"
    assert maximum["2026-07"]["downtime"] == 75