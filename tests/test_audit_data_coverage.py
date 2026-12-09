from datetime import date

import audit_data_coverage
import database


def test_duplicate_groups_reports_no_duplicates_for_database_constraints(tmp_path):
    database_path = tmp_path / "audit.sqlite3"
    database.initialize(database_path)

    duplicates = audit_data_coverage.duplicate_groups(database_path)

    assert duplicates == {
        "sap_order_timestamp": [],
        "sap_notification": [],
        "redtag_closed": [],
        "redtag_assignment": [],
        "aps_oee_period": [],
    }


def test_audit_includes_duplicate_report(tmp_path):
    database_path = tmp_path / "audit.sqlite3"
    database.initialize(database_path)

    result = audit_data_coverage.audit(date(2026, 1, 1), date(2026, 1, 1), database_path)

    assert result["duplicates"]["sap_notification"] == []


def test_duplicate_groups_supports_legacy_sap_notification_column(tmp_path):
    database_path = tmp_path / "legacy.sqlite3"
    with database.connect(database_path) as connection:
        connection.execute(
            """CREATE TABLE sap_orders (
                sap_order TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                notification TEXT NOT NULL
            )"""
        )
        connection.executescript("""
            CREATE TABLE closed_redtags (tag_number TEXT NOT NULL);
            CREATE TABLE redtag_assignment_cards (tag_number TEXT NOT NULL, notification TEXT NOT NULL);
            CREATE TABLE oee_breakdown_cache (
                selected_date TEXT NOT NULL,
                selected_month TEXT NOT NULL,
                period_key TEXT NOT NULL
            );
        """)
        connection.execute(
            "INSERT INTO sap_orders VALUES (?, ?, ?)",
            ("7000001", "01/01/2026 08:00", "100000001"),
        )
        connection.execute(
            "INSERT INTO sap_orders VALUES (?, ?, ?)",
            ("7000002", "01/01/2026 09:00", "100000001"),
        )

    duplicates = audit_data_coverage.duplicate_groups(database_path)

    assert duplicates["sap_notification"] == [{"key_1": "100000001", "count": 2}]