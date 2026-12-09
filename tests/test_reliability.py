"""Pruebas de los indicadores de confiabilidad y su API."""

from datetime import date, timedelta
from pathlib import Path

import pytest

import database
import reliability
from sap_damage import parse_damage_detail


ROOT = Path(__file__).parents[1]


def _seed_order(db, *, sap_order, machine, occurred_at, downtime, work, status="Orden Notificada", area="TBM", detail="Detalle"):
    database.save_sap_orders(
        db,
        [
            {
                "sap_order": sap_order,
                "notification": sap_order,
                "area": area,
                "equipment": f"L504-{machine}",
                "description": "Falla de prueba",
                "detail": detail,
                "occurred_at": occurred_at,
                "status": status,
                "downtime": downtime,
                "work": work,
                "shift_definition": "",
            }
        ],
        source_kind="legacy",
    )


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    # La inicialización siembra el calendario operativo 6x2 de todo el año, por
    # lo que se ejecuta una sola vez y cada prueba limpia únicamente sap_orders.
    path = tmp_path_factory.mktemp("kpi") / "kpi.sqlite3"
    database.initialize(str(path))
    return str(path)


@pytest.fixture(autouse=True)
def _clear_orders(db_path):
    with database.connect(db_path) as connection:
        connection.execute("DELETE FROM sap_orders")


def test_closed_orders_only(db_path):
    database.save_sap_orders(
        db_path,
        [
            {
                "sap_order": "900001", "notification": "900001", "area": "TBM",
                "equipment": "L504-HF101", "description": "A", "detail": "D",
                "occurred_at": "01/08/2026 08:30", "status": "Orden Notificada",
                "downtime": 60, "work": 2, "shift_definition": "",
            },
            {
                "sap_order": "900002", "notification": "900002", "area": "TBM",
                "equipment": "L504-HF102", "description": "B", "detail": "D",
                "occurred_at": "02/08/2026 08:30", "status": "En curso",
                "downtime": 90, "work": 3, "shift_definition": "",
            },
        ],
        source_kind="legacy",
    )
    orders, _ = reliability.load_period_orders(db_path, "2026-08-01", "2026-08-31")
    assert len(orders) == 1
    assert orders[0]["sap_order"] == "900001"


def test_kpis_include_only_tbm_orders(db_path):
    _seed_order(db_path, sap_order="900011", machine="HF101", occurred_at="01/08/2026 08:30", downtime=60, work=2)
    _seed_order(db_path, sap_order="900012", machine="HF102", occurred_at="01/08/2026 08:30", downtime=600, work=8, area="Curing")

    orders, _ = reliability.load_period_orders(db_path, "2026-08-01", "2026-08-31")

    assert [order["sap_order"] for order in orders] == ["900011"]


def test_excluded_order_does_not_contribute_to_kpis_or_monthly_maximum(db_path, monkeypatch):
    monkeypatch.setattr(database, "TBM_EXCLUDED_ORDERS", frozenset({"900011"}))
    _seed_order(db_path, sap_order="900011", machine="HF101", occurred_at="01/08/2026 08:30", downtime=600, work=8)
    _seed_order(db_path, sap_order="900012", machine="HF102", occurred_at="01/08/2026 08:30", downtime=60, work=2)
    database.save_sap_damage_details(db_path, [
        {"notification_key": "900011", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 600, "defect_type": "unknown"},
        {"notification_key": "900012", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 60, "defect_type": "unknown"},
    ])

    payload = reliability.compute_kpis(db_path, "2026-08-01", "2026-08-01")
    assert [order["sap_order"] for order in payload["orders"]] == ["900012"]
    assert payload["sap_downtime_minutes"] == 60
    assert payload["sap_offenders_coverage"]["total"] == 1
    assert database.list_sap_monthly_max_downtime(db_path, "2026")[7]["order"]["sap_order"] == "900012"
    assert len(database.list_sap_orders(db_path, "2026-08-01")) == 2


def test_mttr_effort_per_shift(db_path):
    _seed_order(db_path, sap_order="1001", machine="HF101", occurred_at="01/08/2026 08:00", downtime=120, work=2)
    _seed_order(db_path, sap_order="1002", machine="HF102", occurred_at="01/08/2026 09:00", downtime=60, work=4)
    _seed_order(db_path, sap_order="1003", machine="HF103", occurred_at="01/08/2026 10:00", downtime=0, work=3)
    _seed_order(db_path, sap_order="1004", machine="HF104", occurred_at="01/08/2026 16:00", downtime=90, work=3)
    orders, _ = reliability.load_period_orders(db_path, "2026-08-01", "2026-08-31")

    result = reliability.summarize_mttr_effort(orders)
    # La orden sin parada no forma parte del divisor de MTTR.
    assert result["A"]["orders_total"] == 3
    assert result["A"]["orders_with_downtime"] == 2
    assert result["A"]["mttr_minutes"] == 90.0
    assert result["A"]["effort_hours"] == 3.0
    assert result["C"]["mttr_minutes"] == 90.0


def test_mttr_orders_include_incident_title_and_only_selected_period(db_path):
    _seed_order(db_path, sap_order="1001", machine="HF101", occurred_at="01/08/2026 08:00", downtime=120, work=2)
    _seed_order(db_path, sap_order="1002", machine="HF102", occurred_at="02/08/2026 08:00", downtime=300, work=2)
    _seed_order(db_path, sap_order="1003", machine="HF103", occurred_at="01/08/2026 08:00", downtime=600, work=2, status="En curso")

    payload = reliability.compute_kpis(db_path, "2026-08-01", "2026-08-01")

    assert [order["sap_order"] for order in payload["orders"]] == ["1001"]
    assert payload["orders"][0]["description"] == "Falla de prueba"
    assert payload["orders"][0]["downtime"] == 120
    assert payload["orders"][0]["shift"] == "A"


def test_rank_mttr_by_shift_orders_lowest_mttr_first():
    orders = [
        {"shift": "A", "downtime": 120, "work": 0},
        {"shift": "B", "downtime": 60, "work": 0},
        {"shift": "B", "downtime": 60, "work": 0},
        {"shift": "C", "downtime": 0, "work": 2},
    ]

    ranking = reliability.rank_mttr_by_shift(orders)

    assert [item["shift"] for item in ranking] == ["B", "A"]
    assert [item["rank"] for item in ranking] == [1, 2]
    assert ranking[0]["mttr_minutes"] == 60.0


def test_hour_man_by_shift_returns_values_in_shift_order():
    orders = [
        {"shift": "A", "downtime": 0, "work": 4},
        {"shift": "B", "downtime": 0, "work": 1},
        {"shift": "B", "downtime": 0, "work": 1},
        {"shift": "C", "downtime": 60, "work": 0},
    ]

    values = reliability.hour_man_by_shift(orders)

    assert [item["shift"] for item in values] == ["A", "B"]
    assert all("rank" not in item for item in values)
    assert values[1]["hour_man_hours"] == 1.0


def test_sap_offenders_include_only_confirmed_stops_and_split_defects():
    orders = [
        {"damage_equipment": "Equipo A", "damage_minutes": 30, "stop_confirmed": True, "defect_type": "electrical"},
        {"damage_equipment": "Equipo A", "damage_minutes": 20, "stop_confirmed": True, "defect_type": "mechanical"},
        {"damage_equipment": "Equipo B", "damage_minutes": 60, "stop_confirmed": True, "defect_type": "unknown"},
        {"damage_equipment": "Equipo A", "damage_minutes": 500, "stop_confirmed": False, "defect_type": "electrical"},
        {"damage_equipment": "Equipo A", "damage_minutes": 500, "stop_confirmed": None, "defect_type": "mechanical"},
        {"damage_equipment": "", "damage_minutes": 10, "stop_confirmed": True, "defect_type": "mechanical"},
    ]

    offenders = reliability.summarize_sap_offenders(orders)

    assert offenders == [
        {"equipment": "Equipo B", "minutes": 60, "electrical_minutes": 0, "mechanical_minutes": 0, "other_minutes": 60, "orders": []},
        {"equipment": "Equipo A", "minutes": 50, "electrical_minutes": 30, "mechanical_minutes": 20, "other_minutes": 0, "orders": []},
        {"equipment": "Sin equipo", "equipment_missing": True, "machine": "", "minutes": 10, "electrical_minutes": 0, "mechanical_minutes": 10, "other_minutes": 0, "orders": []},
    ]


def test_sap_offender_resolves_machine_without_station():
    assert reliability.sap_offender_equipment_label("L504-HF101", {}) == {"machine": "HF101", "station": ""}
    assert reliability.sap_offender_equipment_label("AREA-BUILD", {}) == {"machine": "", "station": ""}


def test_sap_damage_uses_bapi_seconds_and_defect_description():
    response = {
        "NOTIFHEADER_EXPORT": {"EQUIPMENT": "L504-HF305-091100", "BREAKDOWN": "X", "DOWNTIME": 5400, "UNIT": "H"},
        "NOTITEM": [{"TXT_PROBCD": "ELECTRIC", "DELETE_FLAG": ""}],
        "RETURN": [],
    }
    assert parse_damage_detail("001002082628", response) == {
        "notification_key": "1002082628", "equipment": "L504-HF305-091100",
        "stop_confirmed": 1, "minutes": 90, "defect_type": "electrical",
        "malfunction_start": None, "malfunction_end": None, "interval_checked": 1,
    }


def test_sap_damage_parses_start_and_end_including_midnight():
    response = {"NOTIFHEADER_EXPORT": {
        "BREAKDOWN": "X", "DOWNTIME": 5400,
        "STRMLFNDATE": "2026-07-01", "STRMLFNTIME": "00:00:00",
        "ENDMLFNDATE": "20260701", "ENDMLFNTIME": "013000",
    }}
    detail = parse_damage_detail("123", response)
    assert detail["malfunction_start"] == "2026-07-01T00:00:00"
    assert detail["malfunction_end"] == "2026-07-01T01:30:00"


def test_sap_damage_rejects_missing_time_instead_of_guessing():
    response = {"NOTIFHEADER_EXPORT": {
        "BREAKDOWN": "X", "DOWNTIME": 60,
        "STRMLFNDATE": "20260701", "STRMLFNTIME": "",
        "ENDMLFNDATE": "20260701", "ENDMLFNTIME": "010000",
    }}
    assert parse_damage_detail("123", response)["malfunction_start"] is None


def test_sap_damage_does_not_assign_mixed_defect_time_twice():
    response = {
        "NOTIFHEADER_EXPORT": {"EQUIPMENT": "Equipo", "BREAKDOWN": "X", "DOWNTIME": 60},
        "NOTITEM": [{"TXT_PROBCD": "ELECTRIC"}, {"TXT_PROBCD": "MECHANICAL"}],
    }
    assert parse_damage_detail("123", response)["defect_type"] == "unknown"


def test_sap_damage_uses_modality_instead_of_defect_description():
    header = {"EQUIPMENT": "Equipo", "BREAKDOWN": "X", "DOWNTIME": 60}
    for modality, defect, expected in [
        ("ELECTRIC", "ELECTRONIC", "electrical"),
        ("ELECTRIC", "OPERATIONAL", "electrical"),
        ("MECANICO", "WITHOUT DEFECT", "mechanical"),
        ("MECANICO", "ELECTRIC", "mechanical"),
        ("OTHER", "ELECTRIC", "unknown"),
    ]:
        response = {"NOTIFHEADER_EXPORT": header, "NOTITEM": [{"TXT_OBJPTCD": modality, "TXT_PROBCD": defect}]}
        assert parse_damage_detail("123", response)["defect_type"] == expected


def test_sap_damage_keeps_conflicting_modalities_unclassified():
    response = {
        "NOTIFHEADER_EXPORT": {"EQUIPMENT": "Equipo", "BREAKDOWN": "X", "DOWNTIME": 60},
        "NOTITEM": [{"TXT_OBJPTCD": "ELECTRIC"}, {"TXT_OBJPTCD": "MECANICO"}],
    }
    assert parse_damage_detail("123", response)["defect_type"] == "unknown"


def test_sap_modality_audit_does_not_modify_source(tmp_path):
    import sqlite3
    from audit_sap_modalities import create_audit, audit_modalities, apply_audit

    source = tmp_path / "source.sqlite3"
    audit = tmp_path / "audit.sqlite3"
    database.initialize_sap_damage(source)
    database.save_sap_damage_details(source, [{"notification_key": "123", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 5, "defect_type": "unknown"}])

    class FakeConnection:
        def call(self, name, **arguments):
            assert name == "BAPI_ALM_NOTIF_GET_DETAIL"
            return {"NOTIFHEADER_EXPORT": {"EQUIPMENT": "Equipo", "BREAKDOWN": "X", "DOWNTIME": 300}, "NOTITEM": [{"TXT_OBJPTCD": "ELECTRIC", "TXT_PROBCD": "ELECTRONIC"}]}

    create_audit(source, audit)
    assert audit_modalities(audit, FakeConnection()) == (1, 0)
    with sqlite3.connect(source) as source_db, sqlite3.connect(audit) as audit_db:
        assert source_db.execute("SELECT defect_type, minutes FROM sap_damage_details").fetchone() == ("unknown", 5)
        assert audit_db.execute("SELECT old_defect, new_defect, status FROM audit").fetchone() == ("unknown", "electrical", "ok")
    assert apply_audit(source, audit) == (1, 0)
    assert apply_audit(source, audit) == (0, 1)
    with sqlite3.connect(source) as source_db:
        assert source_db.execute("SELECT defect_type, minutes FROM sap_damage_details").fetchone() == ("electrical", 5)


def test_sap_modality_audit_does_not_overwrite_newer_detail(tmp_path):
    import sqlite3
    from audit_sap_modalities import create_audit, apply_audit

    source = tmp_path / "source.sqlite3"
    audit = tmp_path / "audit.sqlite3"
    database.initialize_sap_damage(source)
    database.save_sap_damage_details(source, [{"notification_key": "123", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 5, "defect_type": "unknown"}])
    create_audit(source, audit)
    with sqlite3.connect(audit) as audit_db:
        audit_db.execute("UPDATE audit SET status = 'ok', new_defect = 'electrical'")
    with sqlite3.connect(source) as source_db:
        source_db.execute("UPDATE sap_damage_details SET minutes = 6")
    assert apply_audit(source, audit) == (0, 1)
    with sqlite3.connect(source) as source_db:
        assert source_db.execute("SELECT defect_type, minutes FROM sap_damage_details").fetchone() == ("unknown", 6)


def test_sap_offenders_round_after_adding_event_seconds():
    orders = [
        {"damage_equipment": "Equipo", "damage_minutes": 1 / 60, "stop_confirmed": True, "defect_type": "electrical"},
        {"damage_equipment": "Equipo", "damage_minutes": 1 / 60, "stop_confirmed": True, "defect_type": "electrical"},
    ]
    assert reliability.summarize_sap_offenders(orders)[0]["minutes"] == 0.03


def test_sap_offenders_count_shared_notification_once_and_keep_orders():
    orders = [
        {"sap_order": "1001", "notification_key": "123", "damage_equipment": "Equipo", "damage_minutes": 60, "stop_confirmed": True, "defect_type": "electrical"},
        {"sap_order": "1002", "notification_key": "123", "damage_equipment": "Equipo", "damage_minutes": 60, "stop_confirmed": True, "defect_type": "electrical"},
    ]
    result = reliability.summarize_sap_offenders(orders)[0]
    assert result["minutes"] == result["electrical_minutes"] == 60
    assert [order["sap_order"] for order in result["orders"]] == ["1001", "1002"]
    assert result["orders"][1]["shared_notification"] is True


def test_sap_offender_labels_use_machine_and_station_catalog():
    catalog = {"105000": ("TORRETA DE CARCASA", "ELECTRICA TAMBOR 2 TORRETA CARCASA")}

    assert reliability.sap_offender_equipment_label("L504-HF303-105000", catalog) == {
        "machine": "HF303", "station": "TORRETA DE CARCASA - ELECTRICA TAMBOR 2 TORRETA CARCASA",
    }
    assert reliability.sap_offender_equipment_label("L504-HF303-999999", catalog) == {
        "machine": "HF303", "station": "",
    }
    assert reliability.sap_offender_equipment_label("DESCONOCIDO", catalog) == {
        "machine": "", "station": "",
    }


def test_sap_offender_element_label_includes_parent():
    catalog = {"051202": ("PLATO DESCARGADOR", "PLATO DESCARGADOR", "MOVIMIENTO VERTICAL", "AMORTIGUADOR")}

    assert reliability.sap_offender_equipment_label("L504-HF303-051202", catalog) == {
        "machine": "HF303", "station": "PLATO DESCARGADOR - AMORTIGUADOR",
    }


def test_sap_offender_label_does_not_repeat_parent():
    catalog = {"051202": ("PLATO DESCARGADOR", "PLATO DESCARGADOR")}

    assert reliability.sap_offender_equipment_label("HF303-051202", catalog)["station"] == "PLATO DESCARGADOR"


def test_sap_damage_rejects_failed_bapi_response():
    with pytest.raises(ValueError):
        parse_damage_detail("123", {"RETURN": [{"TYPE": "E"}]})


def test_sap_notification_text_uses_only_notification_header_lines():
    from sap_damage import parse_notification_text

    assert parse_notification_text({"NOTLONGTXT": [
        {"OBJTYPE": "QMEL", "TEXT_LINE": "Problema"},
        {"OBJTYPE": "QMFE", "TEXT_LINE": "Texto de posición"},
        {"OBJTYPE": "QMEL", "TEXT_LINE": "  Solución"},
    ]}) == "Problema\n  Solución"
    assert parse_notification_text({"NOTLONGTXT": []}) == ""
    assert parse_notification_text({}) is None


def test_sap_notification_text_is_visible_in_kpi_and_preserves_existing_circumstance(db_path):
    _seed_order(db_path, sap_order="920010", machine="HF101", occurred_at="05/07/2026 09:00", downtime=12, work=0)
    database.save_sap_damage_details(db_path, [{"notification_key": "920010", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 60, "defect_type": "electrical"}])
    database.save_sap_notification_text(db_path, "920010", "Detalle SAP")
    database.save_sap_notification_text(db_path, "920010", "")
    assert database.list_sap_damage_details(db_path, "2026-07-05", "2026-07-05")[0]["circumstance"] == "Detalle SAP"
    with database.connect(db_path) as connection:
        connection.execute("UPDATE sap_orders SET circumstance = ? WHERE sap_order = ?", ("Texto existente", "920010"))
    assert database.list_sap_damage_details(db_path, "2026-07-05", "2026-07-05")[0]["circumstance"] == "Texto existente"


def test_sap_text_backfill_only_reads_missing_stopped_notifications(db_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    import sync_sap_damage

    _seed_order(db_path, sap_order="920011", machine="HF101", occurred_at="05/07/2026 09:00", downtime=12, work=0)
    database.save_sap_damage_details(db_path, [{"notification_key": "920011", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 60, "defect_type": "electrical"}])
    calls = []
    connection = SimpleNamespace(call=lambda *args, **kwargs: calls.append(kwargs["NUMBER"]) or {
        "NOTIFHEADER_EXPORT": {"EQUIPMENT": "Otro equipo", "BREAKDOWN": "X", "DOWNTIME": 1},
        "NOTLONGTXT": [{"OBJTYPE": "QMEL", "TEXT_LINE": "Detalle recuperado"}],
    }, close=lambda: None)
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(Connection=lambda **kwargs: connection))
    monkeypatch.setattr(sync_sap_damage, "load_rfc_environment", lambda: None)
    monkeypatch.setattr(sync_sap_damage, "connection_parameters", lambda: {})
    arguments = (Path(db_path), date(2026, 7, 5), date(2026, 7, 5), 10, 10)
    assert sync_sap_damage.backfill_notification_texts(*arguments) == (1, 0, 0)
    assert sync_sap_damage.backfill_notification_texts(*arguments) == (0, 0, 0)
    assert calls == ["000000920011"]
    row = database.list_sap_damage_details(db_path, "2026-07-05", "2026-07-05")[0]
    assert (row["circumstance"], row["damage_equipment"], row["damage_minutes"]) == ("Detalle recuperado", "Equipo", 60)


def test_sap_damage_sync_is_idempotent_and_preserves_orders(db_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    import sync_sap_damage

    _seed_order(db_path, sap_order="920001", machine="HF101", occurred_at="05/07/2026 09:00", downtime=12, work=0)
    calls = []
    connection = SimpleNamespace(
        call=lambda *args, **kwargs: calls.append(kwargs["NUMBER"]) or {
            "NOTIFHEADER_EXPORT": {"EQUIPMENT": "Equipo A", "BREAKDOWN": "X", "DOWNTIME": 5400},
            "NOTITEM": [{"TXT_PROBCD": "ELECTRIC"}],
            "NOTLONGTXT": [{"OBJTYPE": "QMEL", "TEXT_LINE": "Detalle de prueba"}],
        },
        close=lambda: None,
    )
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(Connection=lambda **kwargs: connection))
    monkeypatch.setattr(sync_sap_damage, "load_rfc_environment", lambda: None)
    monkeypatch.setattr(sync_sap_damage, "connection_parameters", lambda: {})

    arguments = (Path(db_path), date(2026, 7, 5), date(2026, 7, 5), 10, 10)
    assert sync_sap_damage.synchronize(*arguments) == (1, 0, 0)
    assert sync_sap_damage.synchronize(*arguments) == (0, 0, 0)
    assert calls == ["000000920001"]
    with database.connect(db_path) as db:
        assert db.execute("SELECT downtime FROM sap_orders WHERE sap_order = ?", ("920001",)).fetchone()[0] == 12
        assert db.execute("SELECT count(*) FROM sap_damage_details WHERE notification_key = ?", ("920001",)).fetchone()[0] == 1
        assert db.execute("SELECT text FROM sap_notification_texts WHERE notification_key = ?", ("920001",)).fetchone()[0] == "Detalle de prueba"


def test_sap_review_selects_operational_boundaries_and_known_overlaps_once(db_path):
    import sync_sap_damage
    for number, timestamp in [
        ("920101", "01/07/2026 22:59"), ("920102", "01/07/2026 23:00"),
        ("920103", "03/07/2026 22:59"), ("920104", "03/07/2026 23:00"),
        ("920105", "01/06/2026 09:00"), ("920106", "02/07/2026 09:00"),
    ]:
        _seed_order(db_path, sap_order=number, machine="HF101", occurred_at=timestamp, downtime=0, work=0)
    with database.connect(db_path) as db:
        db.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order = '920106'")
        db.execute(
            "INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key) SELECT id, sap_order, '920102' FROM sap_orders WHERE sap_order = '920106'"
        )
    database.save_sap_damage_details(db_path, [{
        "notification_key": "920105", "equipment": "HF101", "stop_confirmed": 1, "minutes": 60,
        "defect_type": "unknown", "malfunction_start": "2026-07-02T10:00:00",
        "malfunction_end": "2026-07-02T11:00:00", "interval_checked": 1,
    }])
    start, end = date(2026, 7, 2), date(2026, 7, 3)
    assert sync_sap_damage.review_notifications(Path(db_path), start, end, 10) == ["920102", "920103", "920105"]
    with pytest.raises(RuntimeError, match="supera el límite"):
        sync_sap_damage.review_notifications(Path(db_path), start, end, 2)


def test_sap_review_updates_recent_shared_notice_without_duplicate_rows(db_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    import sync_sap_damage

    for number in ("920110", "920111"):
        _seed_order(db_path, sap_order=number, machine="HF101", occurred_at="02/07/2026 09:00", downtime=0, work=0)
    with database.connect(db_path) as db:
        db.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order = '920111'")
        db.execute(
            "INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key) SELECT id, sap_order, '920110' FROM sap_orders WHERE sap_order = '920111'"
        )
    database.save_sap_damage_details(db_path, [{
        "notification_key": "920110", "equipment": "HF101", "stop_confirmed": 1, "minutes": 60,
        "defect_type": "unknown", "malfunction_start": "2026-07-02T10:00:00",
        "malfunction_end": "2026-07-02T11:00:00", "interval_checked": 1,
    }])
    calls = []
    connection = SimpleNamespace(call=lambda *args, **kwargs: calls.append(kwargs["NUMBER"]) or {
        "NOTIFHEADER_EXPORT": {
            "EQUIPMENT": "HF101", "BREAKDOWN": "X", "DOWNTIME": 1800,
            "STRMLFNDATE": "20260702", "STRMLFNTIME": "223000",
            "ENDMLFNDATE": "20260702", "ENDMLFNTIME": "230000",
        },
    }, close=lambda: None)
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(Connection=lambda **kwargs: connection))
    monkeypatch.setattr(sync_sap_damage, "load_rfc_environment", lambda: None)
    monkeypatch.setattr(sync_sap_damage, "connection_parameters", lambda: {})
    monkeypatch.setattr(sync_sap_damage, "resolve_order_notifications", lambda *args: 0)
    args = (Path(db_path), date(2026, 7, 2), date(2026, 7, 2), 10, 10)
    assert sync_sap_damage.review_damage(*args) == (1, 0, 0)
    assert sync_sap_damage.review_damage(*args) == (1, 0, 0)
    assert calls == ["000000920110", "000000920110"]
    with database.connect(db_path) as db:
        rows = db.execute("SELECT minutes, malfunction_start FROM sap_damage_details WHERE notification_key = '920110'").fetchall()
    assert [tuple(row) for row in rows] == [(30, "2026-07-02T22:30:00")]
    day = reliability.compute_sap_daily_breakdown(db_path, "2026-07-02", "2026-07-02", {"HF101"})["days"][0]
    assert day["minutes"] == 30


def test_sap_review_keeps_previous_detail_when_sap_fails(db_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    import sync_sap_damage

    _seed_order(db_path, sap_order="920120", machine="HF101", occurred_at="02/07/2026 09:00", downtime=0, work=0)
    database.save_sap_damage_details(db_path, [{
        "notification_key": "920120", "equipment": "HF101", "stop_confirmed": 1, "minutes": 60, "defect_type": "unknown",
    }])
    connection = SimpleNamespace(call=lambda *args, **kwargs: {"RETURN": [{"TYPE": "E"}]}, close=lambda: None)
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(Connection=lambda **kwargs: connection))
    monkeypatch.setattr(sync_sap_damage, "load_rfc_environment", lambda: None)
    monkeypatch.setattr(sync_sap_damage, "connection_parameters", lambda: {})
    monkeypatch.setattr(sync_sap_damage, "resolve_order_notifications", lambda *args: 0)
    assert sync_sap_damage.review_damage(Path(db_path), date(2026, 7, 2), date(2026, 7, 2), 10, 10) == (0, 1, 0)
    with database.connect(db_path) as db:
        assert db.execute("SELECT minutes FROM sap_damage_details WHERE notification_key = '920120'").fetchone()[0] == 60


def test_sap_damage_migrates_existing_cache_without_changing_details(tmp_path):
    import sqlite3
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE sap_damage_details (
            notification_key TEXT PRIMARY KEY, equipment TEXT NOT NULL, stop_confirmed INTEGER NOT NULL,
            minutes REAL NOT NULL, defect_type TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT ''
        )""")
        db.execute("INSERT INTO sap_damage_details VALUES ('123', 'HF101', 1, 60, 'unknown', '')")
    database.initialize_sap_damage(path)
    with database.connect(path) as db:
        row = db.execute("SELECT minutes, malfunction_start, malfunction_end, interval_checked FROM sap_damage_details").fetchone()
        assert tuple(row) == (60, None, None, 0)


def test_sap_interval_backfill_preserves_existing_damage_details(db_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    import sync_sap_damage

    _seed_order(db_path, sap_order="920021", machine="HF101", occurred_at="05/07/2026 09:00", downtime=0, work=0)
    database.save_sap_damage_details(db_path, [
        {"notification_key": "920021", "equipment": "HF101", "stop_confirmed": 1, "minutes": 60, "defect_type": "electrical"},
    ])
    calls = []
    connection = SimpleNamespace(call=lambda *args, **kwargs: calls.append(kwargs["NUMBER"]) or {
        "NOTIFHEADER_EXPORT": {
            "EQUIPMENT": "different", "BREAKDOWN": "X", "DOWNTIME": 3600,
            "STRMLFNDATE": "20260705", "STRMLFNTIME": "223000",
            "ENDMLFNDATE": "20260705", "ENDMLFNTIME": "233000",
        },
    }, close=lambda: None)
    monkeypatch.setitem(sys.modules, "pyrfc", SimpleNamespace(Connection=lambda **kwargs: connection))
    monkeypatch.setattr(sync_sap_damage, "load_rfc_environment", lambda: None)
    monkeypatch.setattr(sync_sap_damage, "connection_parameters", lambda: {})
    args = (Path(db_path), date(2026, 7, 5), date(2026, 7, 5), 10, 10)
    assert sync_sap_damage.backfill_damage_intervals(*args) == (1, 0, 0)
    assert sync_sap_damage.backfill_damage_intervals(*args) == (0, 0, 0)
    assert calls == ["000000920021"]
    row = database.list_sap_damage_details(db_path, "2026-07-05", "2026-07-05")[0]
    assert (row["damage_equipment"], row["damage_minutes"], row["defect_type"]) == ("HF101", 60, "electrical")
    assert (row["malfunction_start"], row["malfunction_end"]) == ("2026-07-05T22:30:00", "2026-07-05T23:30:00")
    database.save_sap_damage_details(db_path, [
        {"notification_key": "920021", "equipment": "HF101", "stop_confirmed": 1, "minutes": 60, "defect_type": "electrical"},
    ])
    row = database.list_sap_damage_details(db_path, "2026-07-05", "2026-07-05")[0]
    assert (row["malfunction_start"], row["malfunction_end"]) == ("2026-07-05T22:30:00", "2026-07-05T23:30:00")


def test_sap_damage_uses_verified_order_link_without_changing_order(db_path):
    _seed_order(db_path, sap_order="920002", machine="HF101", occurred_at="05/07/2026 10:00", downtime=12, work=0)
    with database.connect(db_path) as db:
        db.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order = ?", ("920002",))
        order_id = db.execute("SELECT id FROM sap_orders WHERE sap_order = ?", ("920002",)).fetchone()[0]
        db.execute("INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key) VALUES (?, ?, ?)", (order_id, "920002", "123456"))
    database.save_sap_damage_details(db_path, [{"notification_key": "123456", "equipment": "Equipo", "stop_confirmed": 1, "minutes": 60, "defect_type": "electrical"}])
    rows = database.list_sap_damage_details(db_path, "2026-07-05", "2026-07-05")
    order = next(row for row in rows if row["sap_order"] == "920002")
    assert order["notification_key"] == "123456"
    assert order["damage_minutes"] == 60
    with database.connect(db_path) as db:
        assert db.execute("SELECT notification_key FROM sap_orders WHERE id = ?", (order_id,)).fetchone()[0] == ""


def test_sap_damage_resolves_only_unambiguous_plant_order_links(db_path, monkeypatch):
    import time
    import sync_sap_damage

    for number in ("920003", "920004", "920005"):
        _seed_order(db_path, sap_order=number, machine="HF101", occurred_at="05/07/2026 10:00", downtime=12, work=0)
    with database.connect(db_path) as db:
        db.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order IN (?, ?, ?)", ("920003", "920004", "920005"))
    monkeypatch.setattr(sync_sap_damage, "read_table", lambda *args: [
        {"AUFNR": "000000920003", "QMNUM": "001234567890", "IWERK": "L504"},
        {"AUFNR": "000000920004", "QMNUM": "001234567891", "IWERK": "L504"},
        {"AUFNR": "000000920004", "QMNUM": "001234567892", "IWERK": "L504"},
        {"AUFNR": "000000920005", "QMNUM": "001234567893", "IWERK": "OTHER"},
    ])
    arguments = (None, Path(db_path), "2026-07-05", "2026-07-05", 10, time.monotonic() + 10)
    assert sync_sap_damage.resolve_order_notifications(*arguments) == 1
    assert sync_sap_damage.resolve_order_notifications(*arguments) == 0
    with database.connect(db_path) as db:
        assert [tuple(row) for row in db.execute("SELECT sap_order, notification_key FROM sap_damage_order_links WHERE sap_order IN (?, ?, ?)", ("920003", "920004", "920005"))] == [("920003", "1234567890")]


def _client_for(db_path):
    from app import create_app
    return create_app(
        {
            "TESTING": True,
            "DATABASE": db_path,
            "REPORT_DIRECTORY": str(ROOT),
        }
    ).test_client()


def test_kpis_endpoint(db_path):
    _seed_order(db_path, sap_order="6001", machine="HF101", occurred_at="05/07/2026 09:00", downtime=120, work=2)
    _seed_order(db_path, sap_order="6002", machine="HF102", occurred_at="05/07/2026 09:00", downtime=60, work=1)
    client = _client_for(db_path)
    response = client.get("/api/kpis?start_date=2026-07-01&end_date=2026-07-31")
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["order_count"] == 2
    assert payload["aps_event_count"] == 0
    assert payload["aps_lost_minutes"] == 0
    assert payload["sap_downtime_minutes"] == 180
    assert payload["sap_downtime_event_count"] == 2
    assert payload["sap_mttr_minutes"] == 90
    assert "by_shift" in payload
    assert "mtbf_by_machine" not in payload
    assert "hour_man_by_shift" in payload
    assert {"LATERAL", "BANDA", "BREAKER A", "BREAKER B", "ROBOT"} <= set(payload["sap_stations"])
    assert payload["mttr_rankings"]["weekly"]["start_date"] == "2026-07-27"
    assert payload["mttr_rankings"]["monthly"]["start_date"] == "2026-07-01"
    assert "orders" in payload


def test_daily_sap_breakdown_splits_actual_intervals_and_counts_shared_notice_once(db_path):
    orders = [
        ("950001", "30/06/2026 12:00", "HF101", "950001"),
        ("950002", "01/07/2026 08:00", "HF101", "950002"),
        ("950004", "01/07/2026 10:00", "HF101", "950004"),
        ("950005", "02/07/2026 08:00", "HF101", "950002"),
        ("950007", "01/07/2026 10:00", "HF999", "950007"),
        ("950008", "01/07/2026 12:00", "HF101", "950008"),
    ]
    for order, timestamp, machine, notification in orders:
        _seed_order(db_path, sap_order=order, machine=machine, occurred_at=timestamp, downtime=0, work=0)
        with database.connect(db_path) as connection:
            if order != notification:
                connection.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order = ?", (order,))
                connection.execute(
                    "INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key) SELECT id, sap_order, ? FROM sap_orders WHERE sap_order = ?",
                    (notification, order),
                )
    database.save_sap_damage_details(db_path, [
        {"notification_key": number, "equipment": f"L504-{machine}-091100", "stop_confirmed": confirmed,
         "minutes": minutes, "defect_type": "unknown", "malfunction_start": start,
         "malfunction_end": end, "interval_checked": 1}
        for number, machine, confirmed, minutes, start, end in [
            ("950001", "HF101", 1, 120, "2026-06-30T22:30:00", "2026-07-01T00:30:00"),
            ("950002", "HF101", 1, 60, "2026-07-01T22:30:00", "2026-07-01T23:30:00"),
            ("950004", "HF101", 1, 1440, "2026-07-01T23:00:00", "2026-07-02T23:00:00"),
            ("950007", "HF999", 1, 60, "2026-07-01T10:00:00", "2026-07-01T11:00:00"),
            ("950008", "HF101", 0, 0, None, None),
        ]
    ])
    payload = reliability.compute_sap_daily_breakdown(db_path, "2026-07-01", "2026-07-03", {"HF101", "HF102"})
    assert payload["machine_count"] == 2
    assert [(day["date"], day["minutes"], day["percent"]) for day in payload["days"]] == [
        ("2026-07-01", 120, round(120 * 100 / 2880, 4)),
        ("2026-07-02", 1470, round(1470 * 100 / 2880, 4)),
        ("2026-07-03", None, None),
    ]
    assert payload["days"][0]["excluded"] == 1
    later = reliability.compute_sap_daily_breakdown(db_path, "2026-07-02", "2026-07-02", {"HF101", "HF102"})
    assert later["days"][0]["minutes"] == 1470


def test_daily_sap_breakdown_resolves_unambiguous_missing_equipment_and_coverage(db_path):
    _seed_order(db_path, sap_order="950020", machine="HF101", occurred_at="31/12/2025 23:00", downtime=0, work=0)
    _seed_order(db_path, sap_order="950021", machine="HF101", occurred_at="01/01/2026 10:00", downtime=0, work=0)
    database.save_sap_damage_details(db_path, [
        {"notification_key": "950020", "equipment": "", "stop_confirmed": 1, "minutes": 60, "defect_type": "unknown",
         "malfunction_start": "2025-12-31T23:00:00", "malfunction_end": "2026-01-01T00:00:00", "interval_checked": 1},
    ])
    payload = reliability.compute_sap_daily_breakdown(db_path, "2026-01-01", "2026-01-01", {"HF101"})
    assert payload["days"] == [{"date": "2026-01-01", "minutes": 60, "percent": round(60 * 100 / 1440, 4), "orders": 2, "available": 1, "unallocated": 1, "excluded": 0, "midnight": 0}]
    response = _client_for(db_path).get("/api/kpis/sap-daily-breakdown?start_date=2026-01-01&end_date=2026-01-01")
    assert response.status_code == 200
    assert response.get_json()["days"][0]["minutes"] == 60
    assert _client_for(db_path).get("/api/kpis/sap-daily-breakdown?start_date=2026-01-02&end_date=2026-01-01").status_code == 400


def test_daily_sap_breakdown_without_damage_details_is_unavailable_not_zero(db_path):
    _seed_order(db_path, sap_order="950022", machine="HF101", occurred_at="01/01/2026 10:00", downtime=0, work=0)
    payload = reliability.compute_sap_daily_breakdown(db_path, "2026-01-01", "2026-01-02", {"HF101"})
    assert [(day["minutes"], day["percent"], day["orders"], day["available"]) for day in payload["days"]] == [
        (None, None, 1, 0), (None, None, 0, 0),
    ]


def test_daily_sap_breakdown_excludes_inconsistent_duration_and_reports_midnight(db_path):
    for number in ("950030", "950031"):
        _seed_order(db_path, sap_order=number, machine="HF101", occurred_at="01/01/2026 10:00", downtime=0, work=0)
    database.save_sap_damage_details(db_path, [
        {"notification_key": "950030", "equipment": "HF101", "stop_confirmed": 1, "minutes": 60, "defect_type": "unknown",
         "malfunction_start": "2026-01-01T00:00:00", "malfunction_end": "2026-01-01T01:00:00", "interval_checked": 1},
        {"notification_key": "950031", "equipment": "HF101", "stop_confirmed": 1, "minutes": 200, "defect_type": "unknown",
         "malfunction_start": "2026-01-01T10:00:00", "malfunction_end": "2026-01-01T11:00:00", "interval_checked": 1},
    ])
    day = reliability.compute_sap_daily_breakdown(db_path, "2026-01-01", "2026-01-01", {"HF101"})["days"][0]
    assert (day["minutes"], day["unallocated"], day["midnight"]) == (60, 1, 1)


def test_kpis_offenders_use_damage_details_for_all_orders_and_report_coverage(db_path):
    _seed_order(db_path, sap_order="910001", machine="HF101", occurred_at="05/07/2026 09:00", downtime=5, work=0)
    _seed_order(db_path, sap_order="910002", machine="HF102", occurred_at="06/07/2026 09:00", downtime=8, work=0, status="En curso")
    _seed_order(db_path, sap_order="910003", machine="HF103", occurred_at="06/07/2026 09:00", downtime=200, work=0)
    _seed_order(db_path, sap_order="910004", machine="HF104", occurred_at="06/07/2026 09:00", downtime=200, work=0)
    with database.connect(db_path) as connection:
        connection.execute("UPDATE sap_orders SET circumstance = ? WHERE sap_order = ?", ("Circunstancia de prueba", "910001"))
    database.save_sap_damage_details(db_path, [
        {"notification_key": "910001", "equipment": "Equipo A", "stop_confirmed": 1, "minutes": 90, "defect_type": "electrical"},
        {"notification_key": "910002", "equipment": "Equipo A", "stop_confirmed": 1, "minutes": 30, "defect_type": "mechanical"},
        {"notification_key": "910003", "equipment": "Equipo B", "stop_confirmed": 0, "minutes": 200, "defect_type": "electrical"},
    ])

    payload = _client_for(db_path).get("/api/kpis?start_date=2026-07-01&end_date=2026-07-31").get_json()

    assert payload["sap_offenders"] == [{
        "equipment": "Equipo A", "minutes": 120, "electrical_minutes": 90,
        "mechanical_minutes": 30, "other_minutes": 0, "machine": "", "station": "",
        "orders": [
            {"sap_order": "910001", "notification": "910001", "occurred_at": "05/07/2026 09:00", "description": "Falla de prueba", "circumstance": "Circunstancia de prueba", "detail": "Detalle", "minutes": 90, "defect_type": "electrical"},
            {"sap_order": "910002", "notification": "910002", "occurred_at": "06/07/2026 09:00", "description": "Falla de prueba", "circumstance": "", "detail": "Detalle", "minutes": 30, "defect_type": "mechanical"},
        ],
    }]
    assert payload["sap_offenders_coverage"] == {
        "total": 4, "available": 3, "without_notification": 0, "without_equipment": 0, "without_equipment_minutes": 0,
    }


def test_kpis_count_missing_equipment_orders_and_shared_notification_minutes_once(db_path):
    client = _client_for(db_path)
    _seed_order(db_path, sap_order="930001", machine="HF101", occurred_at="05/07/2026 09:00", downtime=0, work=0)
    _seed_order(db_path, sap_order="930002", machine="HF101", occurred_at="05/07/2026 10:00", downtime=0, work=0)
    with database.connect(db_path) as connection:
        connection.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order IN (?, ?)", ("930001", "930002"))
        connection.execute(
            "INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key) SELECT id, sap_order, ? FROM sap_orders WHERE sap_order IN (?, ?)",
            ("930100", "930001", "930002"),
        )
    database.save_sap_damage_details(db_path, [
        {"notification_key": "930100", "equipment": "", "stop_confirmed": 1, "minutes": 22.25, "defect_type": "electrical"},
    ])
    payload = client.get("/api/kpis?start_date=2026-07-01&end_date=2026-07-31").get_json()
    assert payload["sap_offenders_coverage"]["without_equipment"] == 2
    assert payload["sap_offenders_coverage"]["without_equipment_minutes"] == 22.25
    offender = payload["sap_offenders"][0]
    assert (offender["equipment"], offender["machine"], offender["station"], offender["minutes"]) == ("Sin equipo", "HF101", "", 22.25)
    assert sum(bool(order.get("shared_notification")) for order in offender["orders"]) == 1


def test_excluded_breakdown_orders_match_coverage_and_resolve_author(db_path):
    client = _client_for(db_path)
    for number, detail in [("930011", "01.07.2026 (AC12345) reparación"), ("930012", "(AC12345) detalle"), ("930013", "(AC99999) otro"), ("930014", "(AC12345) normal")]:
        _seed_order(db_path, sap_order=number, machine="HF101", occurred_at="05/07/2026 09:00", downtime=0, work=0, detail=detail)
    with database.connect(db_path) as connection:
        connection.execute("UPDATE sap_orders SET notification_key = '930100' WHERE sap_order = '930011'")
        connection.execute("UPDATE sap_orders SET notification_key = '' WHERE sap_order = '930012'")
        connection.execute("INSERT INTO sap_damage_order_links (order_id, sap_order, notification_key) SELECT id, sap_order, '930100' FROM sap_orders WHERE sap_order = '930012'")
        connection.execute("INSERT OR REPLACE INTO sap_user_names VALUES ('AC12345', 'Nombre anterior')")
        connection.execute("INSERT OR REPLACE INTO sap_author_directory_cache (user_id, name) VALUES ('AC12345', 'Nombre actualizado')")
    database.save_sap_damage_details(db_path, [
        {"notification_key": "930100", "equipment": "", "stop_confirmed": 1, "minutes": 22.25, "defect_type": "electrical"},
        {"notification_key": "930013", "equipment": "Equipo fuera", "stop_confirmed": 1, "minutes": 3.5, "defect_type": "mechanical"},
        {"notification_key": "930014", "equipment": "L504-HF101-123456", "stop_confirmed": 1, "minutes": 15, "defect_type": "mechanical"},
    ])
    url = "?start_date=2026-07-01&end_date=2026-07-31"
    payload = client.get("/api/kpis/sap-excluded-orders" + url).get_json()
    orders = {item["sap_order"]: item for item in payload["orders"]}
    assert set(orders) == {"930011", "930012", "930013"}
    assert orders["930011"]["reason"] == "Sin equipo"
    assert orders["930011"]["machine"] == "HF101"
    assert orders["930011"]["included"] is True
    assert orders["930011"]["notification"] == "930100"
    assert orders["930011"]["author"] == "AC12345"
    assert orders["930011"]["author_name"] == "Nombre actualizado"
    assert orders["930013"]["reason"] == "Fuera del catálogo"
    assert orders["930013"]["included"] is False
    assert orders["930013"]["author_name"] == ""
    assert sum(bool(item.get("shared_notification")) for item in orders.values()) == 1
    assert sum(item["minutes"] for item in orders.values() if not item.get("shared_notification")) == 25.75
    assert client.get("/api/kpis/sap-excluded-orders?start_date=2026-07-31&end_date=2026-07-01").status_code == 400


def test_missing_equipment_shared_notice_with_conflicting_locations_is_not_assigned():
    orders = [
        {"sap_order": "1001", "notification_key": "123", "order_equipment": "HF201", "damage_equipment": "", "damage_minutes": 22.25, "stop_confirmed": True},
        {"sap_order": "1002", "notification_key": "123", "order_equipment": "HF202", "damage_equipment": "", "damage_minutes": 22.25, "stop_confirmed": True},
    ]
    offender = reliability.summarize_sap_offenders(orders)[0]
    assert offender["machine"] == ""
    assert offender["minutes"] == 22.25
    assert sum(bool(order.get("shared_notification")) for order in offender["orders"]) == 1


def test_sap_offender_sync_rejects_invalid_period(db_path):
    client = _client_for(db_path)
    response = client.post("/api/kpis/sap-offenders/sync", json={
        "start_date": "2026-01-01", "end_date": "2026-03-01",
    })
    assert response.status_code == 400


def test_sap_offender_sync_prevents_concurrent_runs(db_path, monkeypatch):
    from types import SimpleNamespace
    import app

    real_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: path.name == "python.exe" or real_is_file(path))
    process = SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(app.subprocess, "Popen", lambda *args, **kwargs: process)
    client = _client_for(db_path)
    payload = {"start_date": "2026-07-01", "end_date": "2026-07-31"}

    assert client.post("/api/kpis/sap-offenders/sync", json=payload).status_code == 202
    assert client.get("/api/kpis/sap-offenders/sync/status").get_json()["status"] == "running"
    assert client.post("/api/kpis/sap-offenders/sync", json=payload).status_code == 409


def test_kpis_keeps_weekly_orders_when_week_crosses_month(db_path):
    _seed_order(db_path, sap_order="7001", machine="HF101", occurred_at="31/07/2026 08:00", downtime=60, work=2, detail="Turno A")
    _seed_order(db_path, sap_order="7002", machine="HF102", occurred_at="01/08/2026 08:00", downtime=120, work=4, detail="Turno A")

    payload = reliability.compute_kpis(db_path, "2026-08-01", "2026-08-01")

    assert payload["order_count"] == 1
    assert payload["mttr_rankings"]["weekly"]["start_date"] == "2026-07-27"
    assert payload["mttr_rankings"]["weekly"]["shifts"][0]["orders_with_downtime"] == 2
    assert payload["hour_man_by_shift"]["monthly"]["shifts"][0]["work_hours"] == 4


def test_kpis_selected_range_ranking_includes_only_orders_in_range_across_years(db_path):
    _seed_order(db_path, sap_order="7011", machine="HF101", occurred_at="30/12/2025 08:00", downtime=600, work=8, detail="Turno A")
    _seed_order(db_path, sap_order="7012", machine="HF101", occurred_at="31/12/2025 08:00", downtime=60, work=2, detail="Turno A")
    _seed_order(db_path, sap_order="7013", machine="HF102", occurred_at="01/01/2026 08:00", downtime=120, work=4, detail="Turno A")

    payload = reliability.compute_kpis(db_path, "2025-12-31", "2026-01-01")

    assert payload["order_count"] == 2
    assert payload["mttr_rankings"]["period"]["shifts"][0]["mttr_minutes"] == 90
    assert payload["hour_man_by_shift"]["period"]["shifts"][0]["work_hours"] == 6
    assert payload["mttr_rankings"]["period"]["start_date"] == "2025-12-31"


def test_kpis_endpoint_validates_dates(db_path):
    client = _client_for(db_path)
    assert client.get("/api/kpis?start_date=2026-08-31&end_date=2026-08-01").status_code == 400
    assert client.get("/api/kpis?start_date=2026-08-31&end_date=2026-08-31").status_code == 200
    assert client.get("/api/kpis?start_date=mal&end_date=mal").status_code == 400
    assert client.get("/api/kpis?start_date=2099-01-01&end_date=2099-01-31").status_code == 400


def test_kpis_page_renders(tmp_path):
    from app import create_app
    application = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "page.sqlite3"),
            "REPORT_DIRECTORY": str(ROOT),
        }
    )
    response = application.test_client().get("/kpis")
    assert response.status_code == 200
    assert "KPIs del Área" in response.get_data(as_text=True)


def test_classify_subsystem():
    assert reliability.classify_subsystem("se cambia cuchillo desgastado") == "Cuchillo / Corte"
    assert reliability.classify_subsystem("fuga de cilindro de corte overlay") == "Cuchillo / Corte"
    assert reliability.classify_subsystem("sensor de posición desalineado") == "Sensores / Scaner"
    assert reliability.classify_subsystem("se limpia la banda") == "Banda"
    assert reliability.classify_subsystem("detalle sin vocabulario") == ""


