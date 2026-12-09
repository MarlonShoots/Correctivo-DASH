"""Normalización y carga del árbol de activos HF desde el libro GDM."""

import re
from functools import lru_cache
from pathlib import Path

from openpyxl import load_workbook


def normalize_subsystem_code(value: object) -> str | None:
    """Convierte un código numérico válido a seis dígitos con ceros iniciales."""
    digits = "".join(re.findall(r"\d+", str(value or "")))
    if not digits or len(digits) > 6:
        return None
    return digits.zfill(6)


def normalize_hf_machine(value: object) -> str | None:
    """Extrae y normaliza una máquina escrita como HF### o HF-###."""
    match = re.search(r"\bHF\s*-?\s*(\d{3})\b", str(value or ""), re.IGNORECASE)
    return f"HF{match.group(1)}" if match else None


def load_subsystem_catalog(workbook_path: str | Path) -> dict[str, tuple[str, ...]]:
    """Lee de Sheet3 la jerarquía genérica asociada a cada código GDM."""
    path = Path(workbook_path)
    if not path.exists():
        return {}

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        worksheet = workbook["Sheet3"]
        catalog: dict[str, tuple[str, ...]] = {}
        for row in worksheet.iter_rows(min_row=3, values_only=True):
            code = normalize_subsystem_code(row[1])
            hierarchy = tuple(
                str(value).strip()
                for value in row[2:6]
                if value not in (None, "", 0) and str(value).strip().upper() != "ERROR"
            )
            if code and hierarchy:
                catalog[code] = hierarchy
        return catalog
    finally:
        workbook.close()


def load_hf_asset_tree(workbook_path: str | Path) -> dict[tuple[str, str], tuple[str, ...]]:
    """Construye el catálogo máquina-código limitado a activos de Área Build."""
    path = Path(workbook_path)
    if not path.exists():
        return {}

    generic_catalog = load_subsystem_catalog(path)
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet_name = next(
            name for name in workbook.sheetnames if name.strip() == "Ordenes de Servicio Realizados"
        )
        worksheet = workbook[sheet_name]
        rows = worksheet.iter_rows(values_only=True)
        headers = {str(value).strip(): index for index, value in enumerate(next(rows))}
        tree: dict[tuple[str, str], tuple[str, ...]] = {}
        for row in rows:
            area = str(row[headers["Área"]] or "").strip().upper()
            machine = normalize_hf_machine(row[headers["Desc. Abrev. Equipo"]])
            subsystem = str(row[headers["SubSistema"]] or "").strip()
            match = re.match(r"^(HF\d{3})-(\d{6})(?:\s|$|-)", subsystem, re.IGNORECASE)
            if area != "5115 - AREA-BUILD" or not machine or not match:
                continue
            root = match.group(1).upper()
            code = match.group(2)
            if root != machine:
                continue
            # Sheet3 aporta la ruta completa; la descripción de la orden es respaldo.
            fallback = str(row[headers["Desc. Abrev. SubSistema"]] or subsystem).strip()
            tree[(machine, code)] = generic_catalog.get(code, (fallback,))
        return tree
    finally:
        workbook.close()


@lru_cache(maxsize=4)
def load_hf_order_equipment_catalog(workbook_path: str | Path) -> dict[str, str]:
    """Relaciona una orden SAP con su equipo funcional descrito en GDM."""
    path = Path(workbook_path)
    if not path.exists():
        return {}

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet_name = next(
            (name for name in workbook.sheetnames if name.strip() == "Ordenes de Servicio Realizados"),
            None,
        )
        if sheet_name is None:
            return {}
        worksheet = workbook[sheet_name]
        rows = worksheet.iter_rows(values_only=True)
        headers = {str(value).strip(): index for index, value in enumerate(next(rows, ())) if value}
        order_index = headers.get("OS")
        equipment_index = headers.get("SubSistema")
        if order_index is None or equipment_index is None:
            return {}
        catalog = {}
        for row in rows:
            order = str(row[order_index] or "").strip().lstrip("0")
            equipment = str(row[equipment_index] or "").strip()
            if order and equipment:
                catalog[order] = equipment
        return catalog
    finally:
        workbook.close()