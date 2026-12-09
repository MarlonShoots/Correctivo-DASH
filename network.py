"""Utilidades de red con límites explícitos para procesos de servidor."""

from __future__ import annotations

import os
import random
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


HTTP_MAX_ATTEMPTS = max(1, int(os.getenv("CORPORATE_HTTP_MAX_ATTEMPTS", "3")))
HTTP_RETRY_BASE_SECONDS = max(0.1, float(os.getenv("CORPORATE_HTTP_RETRY_BASE_SECONDS", "0.5")))


def fetch(request: Request, timeout: int, maximum_bytes: int | None = None) -> bytes:
    """Lee una respuesta HTTP con reintentos solo para errores transitorios."""
    for attempt in range(1, HTTP_MAX_ATTEMPTS + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                content = response.read((maximum_bytes + 1) if maximum_bytes else None)
            if maximum_bytes is not None and len(content) > maximum_bytes:
                raise ValueError("La respuesta excede el límite permitido.")
            return content
        except HTTPError as error:
            if error.code < 500 or attempt == HTTP_MAX_ATTEMPTS:
                raise
        except (URLError, TimeoutError):
            if attempt == HTTP_MAX_ATTEMPTS:
                raise
        time.sleep(HTTP_RETRY_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0, 0.25))
    raise RuntimeError("La solicitud HTTP terminó sin resultado.")