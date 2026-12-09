"""Configuración compartida para conexiones RFC de SAP."""

from __future__ import annotations

import os
import re
from pathlib import Path


ROOT = Path(__file__).parent
SETTINGS_PATH = ROOT / "Datos Sap.txt"
RFC_TIMEOUT_SECONDS = max(1, int(os.getenv("SAP_RFC_TIMEOUT_SECONDS", "45")))
RFC_MAX_ATTEMPTS = max(1, int(os.getenv("SAP_RFC_MAX_ATTEMPTS", "3")))
RFC_RETRY_BASE_SECONDS = max(0.1, float(os.getenv("SAP_RFC_RETRY_BASE_SECONDS", "1")))
REQUIRED_SETTINGS = (
    "SAP_HOST",
    "SAP_SYSNR",
    "SAP_CLIENT",
    "SAP_RFC_USER",
    "SAP_RFC_PASSWORD",
)
SETTINGS_ALIASES = {"SAP_RFC_USER": "SAP_USER", "SAP_RFC_PASSWORD": "SAP_PASSWD"}


def load_rfc_environment(settings_path: Path = SETTINGS_PATH) -> None:
    """Carga ajustes RFC locales sólo cuando el entorno aún no los define."""
    if all(os.getenv(name, "").strip() for name in REQUIRED_SETTINGS):
        return
    if not settings_path.is_file():
        return
    settings = {}
    for line in settings_path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:=]\s*(.*?)\s*$", line)
        if match:
            settings[match.group(1).upper()] = match.group(2).strip().strip('"').strip("'")
    for environment_name in (*REQUIRED_SETTINGS, "SAP_LANG"):
        setting_name = SETTINGS_ALIASES.get(environment_name, environment_name)
        if not os.getenv(environment_name, "").strip() and settings.get(setting_name):
            os.environ[environment_name] = settings[setting_name]


def required_setting(name: str) -> str:
    """Devuelve un parámetro RFC obligatorio del entorno actual."""
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Falta la variable de entorno {name}.")
    return value


def connection_parameters(user: str | None = None, password: str | None = None) -> dict[str, str]:
    """Construye parámetros RFC sin registrar credenciales."""
    return {
        "ashost": required_setting("SAP_HOST"),
        "sysnr": required_setting("SAP_SYSNR"),
        "client": required_setting("SAP_CLIENT"),
        "user": user or required_setting("SAP_RFC_USER"),
        "passwd": password or required_setting("SAP_RFC_PASSWORD"),
        "lang": os.getenv("SAP_LANG", "EN"),
    }