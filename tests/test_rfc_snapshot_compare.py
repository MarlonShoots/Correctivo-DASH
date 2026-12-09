from datetime import date
import sys
from types import SimpleNamespace

import pytest

import backfill_rfc_machine_locations
import database
import rfc_export_pm_probe
import rfc_snapshot_compare


def test_rfc_table_reads_all_pages():
    class Connection:
        def call(self, name, **kwargs):
            start = kwargs["ROWSKIPS"]
            return {"DATA": [{"WA": str(number)} for number in range(start, min(start + kwargs["ROWCOUNT"], 501))]}

    rows = rfc_export_pm_probe.read_table_complete(Connection(), "QMEL", ("QMNUM",), [], 500)

    assert len(rows) == 501
    assert rows[-1]["QMNUM"] == "500"


def test_assignments_use_bounded_ranges_and_discard_other_notices(monkeypatch):
    calls = []

    def read_assignments(connection, table, fields, options, page_size):
        calls.append(options[0])
        if len(calls) == 1:
            return [
                {"QMNUM": "001001974277", "AUFNR": "000007455675"},
                {"QMNUM": "001001974278", "AUFNR": "000009999999"},
            ]
        return [{"QMNUM": "001001988911", "AUFNR": "000007478621"}]

    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", read_assignments)
    rows = rfc_snapshot_compare._load_assignments(
        object(), [{"QMNUM": "001001974277"}, {"QMNUM": "001001988911"}]
    )

    assert len(calls) == 2
    assert [row["AUFNR"] for row in rows] == ["000007455675", "000007478621"]


def test_rfc_source_reports_missing_work_as_partial(monkeypatch):
    class Connection:
        def __init__(self, **kwargs):
            pass

        def close(self):
            pass

    error = type("RfcError", (Exception,), {})
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(
        Connection=Connection, ABAPApplicationError=error, ABAPRuntimeError=error,
        CommunicationError=error, LogonError=error,
    ))
    monkeypatch.setattr(rfc_snapshot_compare, "connection_parameters", lambda: {})
    monkeypatch.setattr(rfc_snapshot_compare, "fetch_orders", lambda *args: [{"work_reported": False}])

    orders, source = rfc_snapshot_compare.load_rfc_orders(date(2026, 11, 5))

    assert len(orders) == 1
    assert source["status"] == "partial"


def test_confirmed_work_converts_minutes_to_hours(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(
        ABAPApplicationError=type("ABAPApplicationError", (Exception,), {}),
        ABAPRuntimeError=type("ABAPRuntimeError", (Exception,), {}),
        CommunicationError=type("CommunicationError", (Exception,), {}),
    ))

    class Connection:
        def call(self, name, **kwargs):
            return {"ET_OPERATIONS": [
                {"WORK_ACTUAL": 120, "UN_WORK_ISO": "MIN"},
                {"WORK_ACTUAL": 1.5, "UN_WORK_ISO": "HUR"},
            ]}

    assert rfc_snapshot_compare._load_confirmed_work(Connection(), {"7637782": {}}) == {"7637782": 3.5}


def test_confirmed_work_does_not_guess_unknown_units(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(
        ABAPApplicationError=type("ABAPApplicationError", (Exception,), {}),
        ABAPRuntimeError=type("ABAPRuntimeError", (Exception,), {}),
        CommunicationError=type("CommunicationError", (Exception,), {}),
    ))

    class Connection:
        def call(self, name, **kwargs):
            return {"ET_OPERATIONS": [{"WORK_ACTUAL": 10, "UN_WORK": "UNKNOWN"}]}

    assert rfc_snapshot_compare._load_confirmed_work(Connection(), {"7637782": {}}) == {}


def test_unmatched_sap_data_reports_failed_notices_and_keeps_confirmed_work(monkeypatch):
    class Connection:
        def __init__(self, **kwargs):
            pass

        def call(self, name, **kwargs):
            if name == "BAPI_ALM_ORDER_GET_DETAIL":
                return {"ET_OPERATIONS": [{"WORK_ACTUAL": 30, "UN_WORK_ISO": "MIN"}]}
            return {"RETURN": [{"TYPE": "E"}]}

        def close(self):
            pass

    error = type("RfcError", (Exception,), {})
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(
        Connection=Connection, ABAPApplicationError=error, ABAPRuntimeError=error,
        CommunicationError=error, LogonError=error,
    ))
    monkeypatch.setattr(rfc_snapshot_compare, "connection_parameters", lambda: {})
    work, details, failed = rfc_snapshot_compare.load_unmatched_sap_data(
        [{"sap_order": "7634050"}], [{"notification": "1002083539"}]
    )
    assert work == {"000007634050": 0.5}
    assert details == []
    assert failed == 1


def test_fetch_orders_uses_technical_location_as_equipment(monkeypatch):
    responses = iter((
        [{"QMNUM": "1002051562", "QMART": "N1", "STRMN": "20260824", "STRUR": "050010", "QMTXT": "Falla lateral", "QMNAM": "TURNO A"}],
        [{"QMNUM": "1002051562", "AUFNR": "000007580291", "IWERK": "L504", "ILOAN": "000021306046"}],
        [{"AUFNR": "000007580291", "WERKS": "L504", "STORT": "AREA-BUILD", "AUART": "ZM01", "KTEXT": "", "OBJNR": ""}],
    ))
    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(rfc_snapshot_compare, "_load_iw41_confirmed_orders", lambda *args: set())
    monkeypatch.setattr(rfc_snapshot_compare, "_load_confirmed_work", lambda *args: {})
    monkeypatch.setattr(
        rfc_snapshot_compare, "_load_functional_locations", lambda *args: {"000021306046": "L504-HF406"}
    )

    orders = rfc_snapshot_compare.fetch_orders(object(), date(2026, 8, 24))

    assert orders[0]["equipment"] == "HF406"
    assert orders[0]["status"] == "Pendiente"


def test_fetch_orders_marks_confirmed_work_as_reported(monkeypatch):
    responses = iter((
        [{"QMNUM": "1002051562", "QMART": "N1", "STRMN": "20260824", "STRUR": "050010", "QMTXT": "Falla lateral", "QMNAM": "TURNO A"}],
        [{"QMNUM": "1002051562", "AUFNR": "000007580291", "IWERK": "L504", "ILOAN": "000021306046"}],
        [{"AUFNR": "000007580291", "WERKS": "L504", "STORT": "AREA-BUILD", "AUART": "ZM01", "KTEXT": "", "OBJNR": ""}],
    ))
    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(rfc_snapshot_compare, "_load_iw41_confirmed_orders", lambda *args: {"000007580291"})
    monkeypatch.setattr(rfc_snapshot_compare, "_load_confirmed_work", lambda *args: {"000007580291": 2.5})
    monkeypatch.setattr(
        rfc_snapshot_compare,
        "_load_functional_locations",
        lambda *args: {"000021306046": "L504-HF406"},
    )

    orders = rfc_snapshot_compare.fetch_orders(object(), date(2026, 8, 24))

    assert orders[0]["work"] == 2.5
    assert orders[0]["work_reported"] is True


def test_area_build_keys_are_limited_to_the_requested_date(tmp_path, monkeypatch):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    database.save_sap_orders(database_path, [
        {
            "area": "TBM", "equipment": "AREA-BUILD", "description": "Falla",
            "detail": "", "sap_order": "7580291", "occurred_at": "20/09/2026 05:00",
            "status": "Pendiente", "downtime": 0, "notification": "1002051562",
        },
        {
            "area": "TBM", "equipment": "AREA-BUILD", "description": "Falla",
            "detail": "", "sap_order": "7580292", "occurred_at": "21/09/2026 05:00",
            "status": "Pendiente", "downtime": 0, "notification": "1002051563",
        },
    ])
    monkeypatch.setattr(backfill_rfc_machine_locations, "DATABASE_PATH", database_path)

    keys = backfill_rfc_machine_locations.area_build_notification_keys(date(2026, 9, 20))

    assert keys == {"1002051562"}


def test_fast_rfc_fetch_skips_per_order_enrichment(monkeypatch):
    responses = iter((
        [{"QMNUM": "1002051562", "QMART": "N1", "STRMN": "20260824", "STRUR": "050010", "QMTXT": "Falla lateral", "QMNAM": "TURNO A"}],
        [{"QMNUM": "1002051562", "AUFNR": "000007580291", "IWERK": "L504", "ILOAN": "000021306046"}],
        [{"AUFNR": "000007580291", "WERKS": "L504", "STORT": "AREA-BUILD", "AUART": "ZM01", "KTEXT": "", "OBJNR": ""}],
    ))
    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(
        rfc_snapshot_compare,
        "_load_iw41_confirmed_orders",
        lambda *_args: (_ for _ in ()).throw(AssertionError("No debe consultarse AFRU")),
    )
    monkeypatch.setattr(
        rfc_snapshot_compare,
        "_load_functional_locations",
        lambda *_args: (_ for _ in ()).throw(AssertionError("No debe consultarse ILOA")),
    )

    orders = rfc_snapshot_compare.fetch_orders(
        object(), date(2026, 8, 24), include_work=False, include_related_details=False
    )

    assert orders[0]["equipment"] == "AREA-BUILD"
    assert orders[0]["status"] == "Pendiente"


def test_fast_rfc_fetch_can_keep_iw41_confirmations(monkeypatch):
    responses = iter((
        [{"QMNUM": "1002051562", "QMART": "N1", "STRMN": "20260824", "STRUR": "050010", "QMTXT": "Falla lateral", "QMNAM": "TURNO A"}],
        [{"QMNUM": "1002051562", "AUFNR": "000007580291", "IWERK": "L504", "ILOAN": "000021306046"}],
        [{"AUFNR": "000007580291", "WERKS": "L504", "STORT": "AREA-BUILD", "AUART": "ZM01", "KTEXT": "", "OBJNR": ""}],
    ))
    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(rfc_snapshot_compare, "_load_iw41_confirmed_orders", lambda *_args: {"000007580291"})
    monkeypatch.setattr(
        rfc_snapshot_compare,
        "_load_functional_locations",
        lambda *_args: (_ for _ in ()).throw(AssertionError("No debe consultarse ILOA")),
    )

    orders = rfc_snapshot_compare.fetch_orders(
        object(),
        date(2026, 8, 24),
        include_work=False,
        include_related_details=False,
        include_confirmations=True,
    )

    assert orders[0]["status"] == "Orden notificada"


def test_iw41_confirmation_loader_uses_active_afru_confirmation_numbers(monkeypatch):
    calls = []

    def read_confirmations(connection, table, fields, options, rowcount):
        calls.append((table, fields, options, rowcount))
        return [
            {"AUFNR": "7580291", "RUECK": "0011103838", "STOKZ": ""},
            {"AUFNR": "7580292", "RUECK": "0011103839", "STOKZ": "X"},
        ]

    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", read_confirmations)

    confirmed_orders = rfc_snapshot_compare._load_iw41_confirmed_orders(
        object(), {"7580291": {}, "7580292": {}}
    )

    assert confirmed_orders == {"7580291"}
    assert calls[0][0:2] == ("AFRU", ("AUFNR", "RUECK", "STOKZ"))


def test_confirmation_and_location_failures_are_not_silently_discarded(monkeypatch):
    def failed(*args, **kwargs):
        raise RuntimeError("RFC no disponible")

    monkeypatch.setattr(rfc_snapshot_compare, "read_table_complete", failed)
    monkeypatch.setattr(rfc_snapshot_compare, "read_table", failed)
    with pytest.raises(RuntimeError, match="RFC no disponible"):
        rfc_snapshot_compare._load_iw41_confirmed_orders(object(), {"7580291": {}})
    with pytest.raises(RuntimeError, match="RFC no disponible"):
        rfc_snapshot_compare._load_functional_locations(object(), [{"ILOAN": "1"}])


def test_functional_location_loader_queries_iloa_in_small_batches(monkeypatch):
    calls = []

    def read_locations(connection, table, fields, options, rowcount):
        calls.append((table, options, rowcount))
        return [{"ILOAN": "000021306046", "TPLNR": "L504-HF406"}]

    monkeypatch.setattr(rfc_snapshot_compare, "read_table", read_locations)
    locations = rfc_snapshot_compare._load_functional_locations(
        object(),
        [
            {"ILOAN": "000021306046"}, {"ILOAN": "000021306047"},
            {"ILOAN": "000021306048"}, {"ILOAN": "000021306049"},
        ],
    )

    assert len(calls) == 2
    assert locations == {"000021306046": "L504-HF406"}


def test_rfc_save_updates_existing_equipment_with_technical_location(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    legacy_order = {
        "area": "TBM", "equipment": "AREA-BUILD", "description": "Falla lateral",
        "detail": "", "sap_order": "7580291", "occurred_at": "24/08/2026 05:00",
        "status": "ZM01", "downtime": 0, "notification": "1002051562",
    }
    rfc_order = {**legacy_order, "equipment": "L504-HF406"}
    database.save_sap_orders(database_path, [legacy_order], source_kind="legacy")
    database.save_sap_orders(database_path, [rfc_order], source_kind="rfc")

    with database.connect(database_path) as connection:
        equipment = connection.execute("SELECT equipment FROM sap_orders").fetchone()["equipment"]

    assert equipment == "HF406"


def test_initialize_does_not_mark_rfc_notification_as_notified_without_iw41(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    database.save_sap_orders(
        database_path,
        [{
            "area": "TBM", "equipment": "L504-HF406", "description": "Falla lateral",
            "detail": "", "sap_order": "7580291", "occurred_at": "24/08/2026 05:00",
            "status": "ZM01", "downtime": 0, "notification": "1002051562",
        }],
        source_kind="rfc",
    )

    database.initialize(database_path)

    order = database.list_sap_orders(database_path, "2026-08-24")[0]
    assert order["status"] == "Orden notificada"
    assert order["traffic_light_color"] == 2


def test_initialize_preserves_rfc_notification_confirmed_by_iw41(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    database.save_sap_orders(
        database_path,
        [{
            "area": "TBM", "equipment": "L504-HF406", "description": "Falla lateral",
            "detail": "", "sap_order": "7580291", "occurred_at": "24/08/2026 05:00",
            "status": "Orden notificada", "downtime": 0, "notification": "1002051562",
        }],
        source_kind="rfc",
    )

    database.initialize(database_path)

    order = database.list_sap_orders(database_path, "2026-08-24")[0]
    assert order["status"] == "Orden notificada"
    assert order["traffic_light_color"] == 2


def test_compare_orders_matches_notifications_with_leading_zeroes(monkeypatch):
    semaforo_orders = [
        {
            "notification": "1002046576",
            "sap_order": "70000001",
            "occurred_at": "12/08/2026 08:00",
            "description": "Falla",
            "status": "ZM01",
        }
    ]
    rfc_orders = [
        {
            "notification": "001002046576",
            "sap_order": "70000001",
            "occurred_at": "12/08/2026 08:00",
            "description": "Falla",
            "status": "ZM01",
        },
        {
            "notification": "001002046765",
            "sap_order": "70000002",
            "occurred_at": "12/08/2026 09:00",
            "description": "Otra falla",
            "status": "ZM01",
        },
    ]
    monkeypatch.setattr(
        rfc_snapshot_compare.database,
        "list_sap_orders",
        lambda database_path, report_date: semaforo_orders,
    )

    result = rfc_snapshot_compare.compare_orders(date(2026, 8, 12), rfc_orders)

    assert result["shared_notifications"] == 1
    assert result["only_semaforo"] == []
    assert result["only_rfc"] == ["001002046765"]


def test_compare_orders_limits_rfc_to_night_shift(monkeypatch):
    semaforo_orders = [
        {
            "notification": "1002046576",
            "sap_order": "70000001",
            "occurred_at": "12/08/2026 02:21",
            "description": "Falla nocturna",
            "status": "ZM01",
        }
    ]
    rfc_orders = [
        {
            "notification": "001002046576",
            "sap_order": "70000001",
            "occurred_at": "12/08/2026 02:21",
            "description": "Falla nocturna",
            "status": "ZM01",
        },
        {
            "notification": "001002046765",
            "sap_order": "70000002",
            "occurred_at": "12/08/2026 17:02",
            "description": "Falla de tarde",
            "status": "ZM01",
        },
    ]
    monkeypatch.setattr(
        rfc_snapshot_compare.database,
        "list_sap_orders",
        lambda database_path, report_date: semaforo_orders,
    )

    result = rfc_snapshot_compare.compare_orders(date(2026, 8, 12), rfc_orders, "noche")

    assert result["shift"] == "noche"
    assert result["shared_notifications"] == 1
    assert result["only_rfc"] == []


def test_compare_orders_ignores_sap_order_padding_and_status_semantics(monkeypatch):
    semaforo_orders = [{
        "notification": "1002046576",
        "sap_order": "7572033",
        "occurred_at": "12/08/2026 02:21",
        "description": "Falla nocturna",
        "status": "Falla eléctrica Máquina detenida Orden Notificada",
    }]
    rfc_orders = [{
        "notification": "001002046576",
        "sap_order": "000007572033",
        "occurred_at": "12/08/2026 02:21",
        "description": "Falla nocturna",
        "status": "ZM01",
    }]
    monkeypatch.setattr(
        rfc_snapshot_compare.database,
        "list_sap_orders",
        lambda database_path, report_date: semaforo_orders,
    )

    result = rfc_snapshot_compare.compare_orders(date(2026, 8, 12), rfc_orders)

    assert result["field_mismatches"] == []


def test_rfc_save_replaces_vbs_record_with_the_same_notification(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    vbs_order = {
        "area": "TBM", "equipment": "L504-HF101", "description": "VBS",
        "detail": "TURNO C", "sap_order": "7572033", "occurred_at": "12/08/2026 02:21",
        "status": "ZM01", "downtime": 0, "notification": "1002046576",
    }
    rfc_order = {
        **vbs_order,
        "description": "RFC", "sap_order": "000007572033", "notification": "001002046576",
    }

    database.save_sap_orders(database_path, [vbs_order], source_kind="vbs")
    database.save_sap_orders(database_path, [rfc_order], source_kind="rfc")

    with database.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT sap_order, notification, notification_key, source_kind FROM sap_orders"
        ).fetchall()

    assert [tuple(row) for row in rows] == [
        ("7572033", "1002046576", "1002046576", "rfc")
    ]


def test_rfc_save_promotes_matching_web_order_without_notification(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    web_order = {
        "area": "TBM", "equipment": "L504-HF101", "description": "Web",
        "detail": "", "sap_order": "7572033", "occurred_at": "12/08/2026 02:21",
        "status": "Pendiente", "downtime": 0, "notification": "",
    }
    rfc_order = {**web_order, "description": "RFC", "notification": "1002046576"}

    database.save_sap_orders(database_path, [web_order], source_kind="web")
    database.save_sap_orders(database_path, [rfc_order], source_kind="rfc")

    with database.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT description, notification, notification_key, source_kind FROM sap_orders"
        ).fetchall()

    assert [tuple(row) for row in rows] == [
        ("RFC", "1002046576", "1002046576", "rfc")
    ]


def test_rfc_promotes_web_order_with_different_timestamp_without_losing_downtime(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    web_order = {
        "area": "TBM", "equipment": "HF101", "description": "Web",
        "detail": "", "sap_order": "7572033", "occurred_at": "12/08/2026 02:00",
        "status": "Orden notificada", "downtime": 40, "work": 0,
        "work_reported": False, "notification": "",
    }
    rfc_order = {**web_order, "occurred_at": "12/08/2026 02:21",
                 "notification": "1002046576", "downtime": 0, "work": 0.5,
                 "work_reported": True}

    database.save_sap_orders(database_path, [web_order], source_kind="web")
    database.save_sap_orders(database_path, [rfc_order], source_kind="rfc")

    with database.connect(database_path) as connection:
        rows = connection.execute("SELECT downtime, work, notification_key FROM sap_orders").fetchall()
    assert [tuple(row) for row in rows] == [(40, 0.5, "1002046576")]


def test_rfc_save_preserves_existing_notified_status(tmp_path):
    database_path = tmp_path / "correctivo.sqlite3"
    database.initialize(database_path)
    semaforo_order = {
        "area": "TBM", "equipment": "L504-HF406", "description": "Falla",
        "detail": "TURNO A", "sap_order": "7580291", "occurred_at": "24/08/2026 05:00",
        "status": "Falla eléctrica - Orden Notificada", "downtime": 10,
        "notification": "1002051562",
    }
    database.save_sap_orders(database_path, [semaforo_order], source_kind="web")
    database.save_sap_orders(database_path, [{**semaforo_order, "status": "ZM01"}], source_kind="rfc")

    with database.connect(database_path) as connection:
        status = connection.execute("SELECT status FROM sap_orders").fetchone()["status"]

    assert status == "Falla eléctrica - Orden Notificada"