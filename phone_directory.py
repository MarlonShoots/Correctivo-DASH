"""Consulta acotada del directorio corporativo para resolver IDs REDTAG."""

from __future__ import annotations

from html.parser import HTMLParser
import re

import requests
from requests_negotiate_sspi import HttpNegotiateAuth


DIRECTORY_SEARCH_URL = "https://phone.goodyear.com/phone/results.cfm"
DIRECTORY_FORM_URL = "https://phone.goodyear.com/phone/search.cfm"
MAX_RESPONSE_BYTES = 512 * 1024
USER_ID_PATTERN = re.compile(r"^[A-Z][A-Z0-9._-]{1,39}$")


def load_directory_user(user_id: str, endpoint_url: str = DIRECTORY_SEARCH_URL) -> dict | None:
    """Busca un ID corporativo y devuelve solo el ID y nombre necesario para REDTAG."""
    normalized_user_id = str(user_id or "").strip().upper()
    if not endpoint_url or not USER_ID_PATTERN.fullmatch(normalized_user_id):
        return None
    try:
        with requests.Session() as session:
            authentication = HttpNegotiateAuth()
            headers = {"User-Agent": "Correctivo-HF/1.0"}
            form_response = session.get(
                DIRECTORY_FORM_URL, auth=authentication, headers=headers, timeout=8
            )
            form_response.raise_for_status()
            response = session.post(
                endpoint_url,
                data={
                    "lastname": "",
                    "firstname": "",
                    "userid": normalized_user_id,
                    "title": "",
                    "ext": "",
                    "dept": "",
                    "costcenter": "",
                    "facility": "",
                    "search": "",
                },
                auth=authentication,
                headers=headers,
                timeout=8,
            )
            response.raise_for_status()
            if len(response.content) > MAX_RESPONSE_BYTES:
                return None
            parser = _DirectoryResultsParser()
            parser.feed(response.content.decode("utf-8", "replace"))
    except (requests.RequestException, ValueError):
        return None
    return parser.user(normalized_user_id)


def _parse_name(last_name: str, first_name: str) -> str:
    return " ".join(f"{first_name} {last_name}".split())[:100]


class _DirectoryResultsParser(HTMLParser):
    """Lee las celdas de resultados sin conservar correo, cargo u otros datos."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def user(self, user_id: str) -> dict | None:
        for row in self.rows:
            if len(row) >= 3 and row[0].upper() == user_id:
                name = _parse_name(row[1], row[2])
                if name:
                    return {"user_id": user_id, "name": name}
        return None