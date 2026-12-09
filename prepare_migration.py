"""Crea una copia local de los datos necesarios para migrar el dashboard."""

import argparse
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).parent.resolve()
WORKBOOKS = (
    "Base de datos GDM.xlsx",
    "2026 - Sistema Operativo 6x2 v03 (1).xlsx",
    "integrantes mantenimeinto construccion 1.xlsx",
)


def create_migration_copy(source: Path, destination: Path) -> None:
    """Copia datos operativos a un directorio nuevo, sin copiar credenciales.

    El origen debe contener la base y las planillas locales. El destino debe
    estar fuera del proyecto, no existir y tener un directorio padre existente.
    Los errores de archivos o SQLite se propagan; una copia parcial no es válida.
    """
    source = source.resolve()
    destination = destination.resolve()
    if destination == source or source in destination.parents:
        raise ValueError("El destino debe estar fuera de la carpeta del proyecto.")
    if not destination.parent.is_dir():
        raise ValueError("El directorio padre del destino debe existir.")
    database = source / "instance" / "correctivo_hf.sqlite3"
    for path in (database, *(source / name for name in WORKBOOKS)):
        if not path.is_file():
            raise FileNotFoundError(f"Falta un archivo necesario: {path.name}")

    destination.mkdir()
    (destination / "instance").mkdir()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as origin:
        with closing(sqlite3.connect(destination / "instance" / database.name)) as backup:
            origin.backup(backup)
            if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Fallo la comprobacion de la base copiada.")
    for name in WORKBOOKS:
        shutil.copy2(source / name, destination / name)

    exports = source / "sap_exports"
    if exports.is_dir():
        for path in exports.iterdir():
            if path.is_file() and path.suffix.lower() in {".xlsx", ".xls", ".xlsm"}:
                (destination / "sap_exports").mkdir(exist_ok=True)
                shutil.copy2(path, destination / "sap_exports" / path.name)
    for path in source.glob("reporte_*.html"):
        if path.is_file():
            shutil.copy2(path, destination / path.name)


def main() -> None:
    """Procesa el destino indicado y crea la copia local de migración."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="Carpeta nueva fuera del proyecto")
    args = parser.parse_args()
    create_migration_copy(ROOT, args.destination)
    print("Copia creada y base comprobada. Use un canal seguro aprobado.")
    print("No incluye credenciales, clave de sesion ni entornos virtuales.")


if __name__ == "__main__":
    main()
