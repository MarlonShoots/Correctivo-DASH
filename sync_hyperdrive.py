"""Actualiza una vez al día el snapshot APS Hiperdrive."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import database
from oee_source import load_hyperdrive_status


ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "instance" / "correctivo_hf.sqlite3"
HYPERDRIVE_URL = (
    "http://clsapsweb:8080/ProductionWebEditServerRS/ReportService/MachineSpecSystem/Reports/"
    "PLC_Param_Vals_In_Use_Comparison/PLC_Param_Vals_In_Use_Comparison.CrossTab/"
    "CrossTab/DataSource/DS1?ARG_ROW=DESCRIPTION;&ARG_PARAM_TYPE=ACTIVE_ALL&"
    "ARG_COLUMN=MACH_NAME;&ARG_SPEC_TYPE=HFPLT4&ARG_DATA=PARM_VALUE;MAX_VALUE;MIN_VALUE;&"
    "ARG_PARAM_GROUP=Hiperdrive&ARG_LANG=ENG&ARG_LANGUAGE_CD=en&ARG_UNIT_TYPE=DISPLAY"
)


def main() -> None:
    """Consulta APS si aún no hay una captura válida del día."""
    database.initialize_hyperdrive(DATABASE_PATH)
    snapshot_key = datetime.now().date().isoformat()
    latest = database.load_hyperdrive_status(DATABASE_PATH)
    if latest and latest["snapshot_key"][:10] == snapshot_key:
        print(f"{snapshot_key}: Hiperdrive ya actualizado")
        return
    payload = load_hyperdrive_status(HYPERDRIVE_URL)
    if payload["status"] != "ok" or not payload.get("rows"):
        raise SystemExit("No se recibió una lectura Hiperdrive válida; se conserva la caché anterior.")
    database.save_hyperdrive_status(DATABASE_PATH, snapshot_key, payload)
    print(f"{snapshot_key}: Hiperdrive={len(payload['rows'])}")


if __name__ == "__main__":
    main()