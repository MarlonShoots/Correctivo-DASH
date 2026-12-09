from datetime import date

import database
import pm_source
import pytest
import sync_pm_sources


def test_pm_orders_round_trip_and_machine_filter(tmp_path):
    database_path = tmp_path / "pm.sqlite3"
    database.initialize(database_path)
    database.save_pm_orders(database_path, [
        {"sap_order": "0001", "notification": "N2-1", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 08:00", "machine": "HF204", "description": "Plan", "observation": "Técnico", "owner": "AC1", "work_center": "MANT-HF", "cost_center": "L504"},
        {"sap_order": "0002", "notification": "N2-2", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 09:00", "machine": "HF205"},
    ])

    rows = database.list_pm_orders(database_path, "2026-09-01", "2026-09-01", "HF204")

    assert rows == [{"sap_order": "1", "notification": "N2-1", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 08:00", "machine": "HF204", "description": "Plan", "observation": "Técnico", "owner": "AC1", "work_center": "MANT-HF", "cost_center": "L504", "status": "Pendiente", "notification_type": "N2", "order_type": "ZM03", "created_date": "", "checked_at": "", "due_date": "", "overdue": False}]


def test_initialize_preserves_notified_pm_orders(tmp_path):
    database_path = tmp_path / "pm.sqlite3"
    database.initialize(database_path)
    database.save_pm_orders(database_path, [{
        "sap_order": "0001", "notification": "N2-1", "selected_date": "2026-09-01",
        "occurred_at": "01/09/2026 08:00", "machine": "HF204", "status": "Notificada",
    }])

    database.initialize(database_path)

    rows = database.list_pm_orders(database_path, "2026-09-01", "2026-09-01")
    assert rows[0]["status"] == "Notificada"


def test_pm_owner_stays_empty_when_work_center_has_no_name(tmp_path):
    database_path = tmp_path / "pm.sqlite3"
    database.initialize(database_path)
    database.save_pm_orders(database_path, [{
        "sap_order": "0001", "notification": "N2-1", "selected_date": "2026-09-01",
        "occurred_at": "01/09/2026", "machine": "HF204", "owner": "",
        "work_center": "LOG_B", "cost_center": "L504",
    }])

    row = database.list_pm_orders(database_path, "2026-09-01", "2026-09-01")[0]

    assert row["owner"] == ""
    assert row["work_center"] == "LOG_B"
    assert row["cost_center"] == "L504"


def test_pm_export_upsert_preserves_orders_absent_from_new_export(tmp_path):
    database_path = tmp_path / "pm.sqlite3"
    database.initialize(database_path)
    database.save_pm_orders(database_path, [
        {"sap_order": "0001", "notification": "N2-1", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 08:00", "machine": "HF204"},
        {"sap_order": "0002", "notification": "N2-2", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 09:00", "machine": "HF205"},
    ])

    database.save_pm_orders(database_path, [
        {"sap_order": "0001", "notification": "N2-1", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 08:30", "machine": "HF204"},
    ])

    rows = database.list_pm_orders(database_path, "2026-09-01", "2026-09-01")

    assert [(row["sap_order"], row["occurred_at"]) for row in rows] == [
        ("1", "01/09/2026 08:30"),
        ("2", "01/09/2026 09:00"),
    ]


def test_pm_snapshot_replacement_removes_stale_orders(tmp_path):
    database_path = tmp_path / "pm.sqlite3"
    database.initialize(database_path)
    database.save_pm_orders(database_path, [
        {"sap_order": "0001", "notification": "N2-1", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 08:00", "machine": "HF204"},
        {"sap_order": "0002", "notification": "N2-2", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 09:00", "machine": "HF205"},
    ])

    database.save_pm_orders(database_path, [
        {"sap_order": "0003", "notification": "N2-3", "selected_date": "2026-09-01", "occurred_at": "01/09/2026 10:00", "machine": "HF206"},
    ], replace_snapshot=True)

    rows = database.list_pm_orders(database_path, "2026-09-01", "2026-09-01")

    assert [row["sap_order"] for row in rows] == ["3"]


def test_notification_circumstances_reads_sap_long_text(monkeypatch):
    class Connection:
        def __init__(self):
            self.calls = []

        def call(self, name, **arguments):
            self.calls.append((name, arguments))
            return {"NOTIFHDTEXT": [{"TEXT_LINE": "Primera circunstancia"}, {"TEXT_LINE": "Segunda circunstancia"}]}

    connection = Connection()

    circumstances = pm_source._notification_circumstances(connection, "2001319235")

    assert circumstances == "Primera circunstancia Segunda circunstancia"
    assert connection.calls == [("BAPI_ALM_NOTIF_GET_DETAIL", {"NUMBER": "002001319235"})]


def test_notification_circumstances_accepts_single_sap_text_line():
    class Connection:
        def call(self, *_args, **_kwargs):
            return {"NOTIFHDTEXT": {"TEXT_LINE": "Circunstancia única"}}

    assert pm_source._notification_circumstances(Connection(), "2001319235") == "Circunstancia única"


def test_notification_circumstances_does_not_hide_rfc_failure():
    class Connection:
        def call(self, *_args, **_kwargs):
            raise RuntimeError("SAP no disponible")

    with pytest.raises(RuntimeError, match="SAP no disponible"):
        pm_source._notification_circumstances(Connection(), "2001319235")


def test_pm_rfc_extractor_keeps_only_n2_zm03_hf(monkeypatch):
    responses = iter((
        [{"QMNUM": "100", "QMART": "N2", "QMDAT": "20260901", "STRUR": "080000", "QMTXT": "Aviso", "ARBPL": "10002653", "QMNAM": "AC1"}],
        [{"QMNUM": "100", "AUFNR": "0007", "IWERK": "L504", "ILOAN": "1", "GEWRK": "10009999"}],
        [{"AUFNR": "0007", "WERKS": "L504", "STORT": "AREA-BUILD", "AUART": "ZM03", "KTEXT": "Plan PM", "KOSTV": "L504"}],
        [{"OBJID": "10002653", "OBJTY": "A", "ARBPL": "LOG_B"}],
    ))
    monkeypatch.setattr(pm_source, "read_table", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(pm_source, "_load_iw41_confirmed_orders", lambda *args: set())
    monkeypatch.setattr(pm_source, "_load_functional_locations", lambda *args: {"1": "L504-HF204"})
    monkeypatch.setattr(pm_source, "_notification_circumstances", lambda *args: "Circunstancias del aviso")
    monkeypatch.setattr(pm_source, "read_table_complete", lambda *args: [{"OBJID": "10002653", "KTEXT": "Nombre del puesto"}])

    orders = pm_source.fetch_pm_orders(object(), date(2026, 9, 1))

    assert orders[0]["machine"] == "HF204"
    assert orders[0]["notification_type"] == "N2"
    assert orders[0]["order_type"] == "ZM03"
    assert orders[0]["occurred_at"] == "01/09/2026"
    assert orders[0]["observation"] == "Circunstancias del aviso"
    assert orders[0]["work_center"] == "LOG_B"
    assert orders[0]["owner"] == "Nombre del puesto"
    assert orders[0]["cost_center"] == "L504"
    assert orders[0]["status"] == "Pendiente"


def test_pm_work_center_details_leave_missing_spanish_description_empty(monkeypatch):
    monkeypatch.setattr(pm_source, "_read_rows_by_ids", lambda *args: [
        {"OBJID": "10002653", "OBJTY": "A", "ARBPL": "LOG_B"},
    ])
    monkeypatch.setattr(pm_source, "read_table_complete", lambda *args: [])

    details = pm_source._load_work_center_details(object(), [{"ARBPL": "10002653"}])

    assert details["10002653"] == {"code": "LOG_B", "name": ""}


def test_pm_work_center_read_failure_is_not_hidden(monkeypatch):
    def fail(*args):
        raise RuntimeError("SAP no disponible")

    monkeypatch.setattr(pm_source, "_read_rows_by_ids", fail)
    with pytest.raises(RuntimeError, match="SAP no disponible"):
        pm_source._load_work_center_details(object(), [{"ARBPL": "10002653"}])


def test_pm_rfc_extractor_marks_active_iw41_confirmation_as_notified(monkeypatch):
    responses = iter((
        [{"QMNUM": "100", "QMART": "N2", "QMDAT": "20260901", "STRUR": "080000", "QMTXT": "Aviso", "QMNAM": "AC1"}],
        [{"QMNUM": "100", "AUFNR": "0007", "IWERK": "L504", "ILOAN": "1"}],
        [{"AUFNR": "0007", "WERKS": "L504", "STORT": "AREA-BUILD", "AUART": "ZM03", "KTEXT": "Plan PM"}],
    ))
    monkeypatch.setattr(pm_source, "read_table", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(pm_source, "_load_iw41_confirmed_orders", lambda *args: {"0007"})
    monkeypatch.setattr(pm_source, "_load_functional_locations", lambda *args: {"1": "L504-HF204"})
    monkeypatch.setattr(pm_source, "_notification_circumstances", lambda *args: "")

    orders = pm_source.fetch_pm_orders(object(), date(2026, 9, 1))

    assert orders[0]["status"] == "Notificada"


@pytest.mark.parametrize(("created", "due"), [
    (date(2026, 11, 30), date(2026, 12, 3)),
    (date(2026, 11, 27), date(2026, 12, 1)),
    (date(2026, 11, 28), date(2026, 12, 2)),
    (date(2026, 11, 29), date(2026, 12, 3)),
])
def test_pm_due_date_counts_saturday_but_not_sunday(created, due):
    assert database.pm_due_date(created) == due


def test_pm_import_updates_same_order_without_duplicate_across_dates(tmp_path):
    path = tmp_path / "pm.sqlite3"
    database.initialize(path)
    order = {"sap_order": "0001", "notification": "10", "selected_date": "2026-11-27",
             "occurred_at": "27/11/2026", "machine": "HF204", "status": "Pendiente"}
    database.save_pm_orders(path, [order])
    database.save_pm_orders(path, [{**order, "selected_date": "2026-11-28", "status": "Cerrada"}])
    rows = database.list_pm_orders(path, "2026-11-01", "2026-11-30")
    assert len(rows) == 1
    assert rows[0]["status"] == "Cerrada"


def test_pm_sap_checks_prefer_closure_over_confirmation(monkeypatch):
    orders = [
        {"AUFNR": "000000000001", "AUART": "ZM03", "ERDAT": "20261127", "OBJNR": "OR000000000001"},
        {"AUFNR": "000000000002", "AUART": "ZM03", "ERDAT": "20261128", "OBJNR": "OR000000000002"},
        {"AUFNR": "000000000003", "AUART": "ZM03", "ERDAT": "20261129", "OBJNR": "OR000000000003"},
    ]
    monkeypatch.setattr(pm_source, "_read_complete_by_ids", lambda *args: orders)
    monkeypatch.setattr(pm_source, "read_table_complete", lambda *args: [
        {"OBJNR": "OR000000000001", "STAT": "I0045"},
        {"OBJNR": "OR000000000002", "STAT": "I0001"},
        {"OBJNR": "OR000000000003", "STAT": "I0001"},
    ])
    monkeypatch.setattr(pm_source, "_load_iw41_confirmed_orders", lambda *args: {"000000000001", "000000000002"})
    checks = pm_source.fetch_pm_checks(object(), ["1", "2", "3"])
    assert [row["status"] for row in checks] == ["Cerrada", "Notificada", "Pendiente"]
    assert checks[0]["created_date"] == "2026-11-27"


def test_pm_import_uses_order_creation_date_not_notification_date(monkeypatch):
    monkeypatch.setattr(pm_source, "read_table_complete", lambda *args: [
        {"AUFNR": "000000000001", "AUART": "ZM03", "ERDAT": "20261127", "WERKS": "L504"}
    ])
    def rows(_connection, table, *_args):
        if table == "AFIH":
            return [{"AUFNR": "000000000001", "QMNUM": "000000000002", "ILOAN": "1"}]
        return [{"QMNUM": "000000000002", "QMART": "N2", "QMDAT": "20261120", "QMTXT": "PM"}]
    monkeypatch.setattr(pm_source, "_read_complete_by_ids", rows)
    monkeypatch.setattr(pm_source, "_load_functional_locations", lambda *args: {"1": "L504-HF204"})
    monkeypatch.setattr(pm_source, "_load_work_center_details", lambda *args: {})
    monkeypatch.setattr(pm_source, "_notification_circumstances", lambda *args: "")
    orders = pm_source.fetch_pm_created_orders(object(), date(2026, 11, 27))
    assert [(row["selected_date"], row["occurred_at"]) for row in orders] == [("2026-11-27", "20/11/2026")]


def test_pm_sap_checks_reject_missing_system_status(monkeypatch):
    monkeypatch.setattr(pm_source, "_read_complete_by_ids", lambda *args: [
        {"AUFNR": "000000000001", "AUART": "ZM03", "ERDAT": "20261127", "OBJNR": "OR000000000001"}
    ])
    monkeypatch.setattr(pm_source, "read_table_complete", lambda *args: [])
    monkeypatch.setattr(pm_source, "_load_iw41_confirmed_orders", lambda *args: set())
    with pytest.raises(ValueError, match="sin estados"):
        pm_source.fetch_pm_checks(object(), ["1"])


def test_pm_refresh_continues_after_an_unverifiable_order(monkeypatch, capsys):
    saved = []

    def fetch(_connection, numbers):
        if "2" in numbers:
            raise ValueError("No disponible")
        return [{"sap_order": number, "created_date": "2026-11-27", "status": "Pendiente"} for number in numbers]

    monkeypatch.setattr(sync_pm_sources, "fetch_pm_checks", fetch)
    monkeypatch.setattr(database, "update_pm_checks", lambda _path, checks: saved.extend(checks))
    with pytest.raises(RuntimeError, match="1 órdenes"):
        sync_pm_sources.refresh_open_orders(object(), [{"sap_order": str(n)} for n in (1, 2, 3)])
    assert [row["sap_order"] for row in saved] == ["1", "3"]
    assert "Orden 2 sin verificar" in capsys.readouterr().err


def test_pm_overdue_preserves_sap_status_and_closed_is_not_overdue(tmp_path, monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 1, 10)

    monkeypatch.setattr(database, "date", FixedDate)
    path = tmp_path / "pm.sqlite3"
    database.initialize(path)
    orders = [
        {"sap_order": str(n), "notification": str(n), "selected_date": "2026-01-01",
         "occurred_at": "01/01/2026", "machine": "HF204"}
        for n in (1, 2)
    ]
    database.save_pm_orders(path, orders)
    database.update_pm_checks(path, [
        {"sap_order": "1", "created_date": "2026-01-01", "status": "Notificada"},
        {"sap_order": "2", "created_date": "2026-01-01", "status": "Cerrada"},
    ])
    rows = database.list_pm_orders(path, "2026-01-01", "2026-01-01")
    assert [(row["status"], row["overdue"]) for row in rows] == [("Notificada", True), ("Cerrada", False)]