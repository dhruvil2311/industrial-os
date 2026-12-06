from __future__ import annotations

import base64
import csv
import hashlib
import io
import math
import os
import re
import socket
import struct
import zipfile
from itertools import islice
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader


MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_EXTRACTED_ITEMS = 2000
ALLOWED_TYPES = {".pdf", ".xlsx", ".docx", ".csv", ".txt"}

FIELD_ALIASES = {
    "accepted_output_t_per_year": {
        "accepted output t year", "accepted output tonnes year", "accepted_output_t_per_year",
        "target accepted output", "annual accepted production",
    },
    "operating_days": {"operating days", "operating days year", "operating_days"},
    "shifts_per_day": {"shifts per day", "shifts_per_day"},
    "hours_per_shift": {"hours per shift", "hours_per_shift"},
    "utilization": {"utilization", "utilization fraction"},
    "yield_fraction": {"yield", "yield fraction", "yield_fraction"},
    "electricity_kwh_per_t_accepted": {
        "electricity kwh per accepted t", "electricity intensity kwh t",
        "electricity_kwh_per_t_accepted",
    },
    "electricity_price_per_kwh": {
        "electricity tariff per kwh", "electricity price per kwh", "electricity_price_per_kwh",
    },
    "annual_fuel_cost": {"annual fuel cost", "annual_fuel_cost"},
    "annual_labor_cost": {"annual labor cost", "annual labour cost", "annual_labor_cost"},
    "annual_other_opex": {"annual other opex", "annual other operating cost", "annual_other_opex"},
    "annual_fixed_maintenance": {"annual fixed maintenance", "annual_fixed_maintenance"},
}
FIELD_UNITS = {
    "accepted_output_t_per_year": "t/year", "operating_days": "days/year",
    "shifts_per_day": "shifts/day", "hours_per_shift": "hours",
    "utilization": "fraction", "yield_fraction": "fraction",
    "electricity_kwh_per_t_accepted": "kWh/accepted t",
    "electricity_price_per_kwh": "currency/kWh", "annual_fuel_cost": "currency/year",
    "annual_labor_cost": "currency/year", "annual_other_opex": "currency/year",
    "annual_fixed_maintenance": "currency/year",
}


def _normalized_label(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def suggest_numeric_fields(pairs: list[tuple[str, str]]) -> list[dict]:
    """Offer exact-label numeric candidates for explicit human review, never verified inputs."""
    aliases = {
        _normalized_label(alias): field
        for field, names in FIELD_ALIASES.items()
        for alias in names | {field}
    }
    suggestions = []
    seen = set()
    for label, raw in pairs:
        field = aliases.get(_normalized_label(label))
        if field is None or field in seen:
            continue
        cleaned = raw.strip().replace(",", "")
        match = re.fullmatch(r"[-+]?\d+(?:\.\d+)?", cleaned)
        if not match:
            continue
        value = float(cleaned)
        if not math.isfinite(value):
            continue
        if field in {"utilization", "yield_fraction"} and not 0 < value <= 1:
            continue
        if field in {"operating_days"} and not 1 <= value <= 366:
            continue
        if field == "shifts_per_day" and not 1 <= value <= 4:
            continue
        if field == "hours_per_shift" and not 0 < value <= 24:
            continue
        if value < 0 or (field == "accepted_output_t_per_year" and value == 0):
            continue
        seen.add(field)
        suggestions.append({
            "field_path": field, "value": int(value) if value.is_integer() else value,
            "unit": FIELD_UNITS[field], "state": "unverified_suggestion",
        })
    return suggestions


def _key() -> bytes:
    encoded = os.getenv("DOCUMENT_ENCRYPTION_KEY")
    if encoded:
        try:
            key = base64.urlsafe_b64decode(encoded)
        except (ValueError, base64.binascii.Error) as exc:
            raise RuntimeError("DOCUMENT_ENCRYPTION_KEY must be a URL-safe base64 AES-256 key") from exc
    elif os.getenv("APP_ENV", "development").lower() in {"production", "prod"}:
        raise RuntimeError("DOCUMENT_ENCRYPTION_KEY is required in production")
    else:
        key = hashlib.sha256(os.getenv("AUTH_SECRET", "local-development-secret-change-before-deployment").encode()).digest()
    if len(key) != 32:
        raise RuntimeError("Document encryption key must decode to 32 bytes")
    return key


def validate_encryption_key() -> None:
    _key()


def ping_clamav() -> None:
    host = os.getenv("CLAMAV_HOST")
    if not host:
        raise RuntimeError("CLAMAV_HOST is required")
    port = int(os.getenv("CLAMAV_PORT", "3310"))
    timeout = float(os.getenv("CLAMAV_TIMEOUT_SECONDS", "15"))
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall(b"zPING\0")
        response = connection.recv(64)
    if not response.startswith(b"PONG"):
        raise RuntimeError("Antivirus scanner health response was invalid")


def encrypt_document(data: bytes, document_id: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_key()).encrypt(nonce, data, document_id.encode())


def decrypt_document(data: bytes, document_id: str) -> bytes:
    nonce, ciphertext = data[:12], data[12:]
    return AESGCM(_key()).decrypt(nonce, ciphertext, document_id.encode())


def store_document(data: bytes, document_id: str) -> str:
    root = Path(os.getenv("DOCUMENT_STORAGE_DIR", "data/documents")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    relative = f"{document_id[:2]}/{document_id}.blob"
    target = (root / relative).resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage key")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encrypt_document(data, document_id))
    return relative


def load_document(storage_key: str, document_id: str) -> bytes:
    root = Path(os.getenv("DOCUMENT_STORAGE_DIR", "data/documents")).resolve()
    target = (root / storage_key).resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage key")
    return decrypt_document(target.read_bytes(), document_id)


def delete_document(storage_key: str) -> None:
    root = Path(os.getenv("DOCUMENT_STORAGE_DIR", "data/documents")).resolve()
    target = (root / storage_key).resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage key")
    target.unlink(missing_ok=True)


def validate_document(name: str, data: bytes) -> tuple[str, str]:
    if not data or len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError("Document must be non-empty and no larger than 20 MiB")
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_TYPES:
        raise ValueError("Supported files: PDF, XLSX, DOCX, CSV and TXT")
    if suffix == ".pdf":
        mime = "application/pdf" if data.startswith(b"%PDF-") else None
    elif suffix in {".xlsx", ".docx"}:
        mime = "application/zip" if data.startswith(b"PK\x03\x04") and zipfile.is_zipfile(io.BytesIO(data)) else None
        if mime and suffix == ".xlsx":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if (sum(item.file_size for item in archive.infolist()) > MAX_ARCHIVE_EXPANDED_BYTES or
                        "[Content_Types].xml" not in archive.namelist() or "xl/workbook.xml" not in archive.namelist()):
                    mime = None
        if mime and suffix == ".docx":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if (sum(item.file_size for item in archive.infolist()) > MAX_ARCHIVE_EXPANDED_BYTES or
                        "word/document.xml" not in archive.namelist()):
                    mime = None
    else:
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError:
            mime = None
        else:
            mime = "text/csv" if suffix == ".csv" else "text/plain"
    if mime is None:
        raise ValueError("File content does not match its supported extension")
    return suffix, mime


def scan_with_clamav(data: bytes) -> str:
    host = os.getenv("CLAMAV_HOST")
    if not host:
        return "pending_scan"
    port = int(os.getenv("CLAMAV_PORT", "3310"))
    timeout = float(os.getenv("CLAMAV_TIMEOUT_SECONDS", "15"))
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall(b"zINSTREAM\0")
        for offset in range(0, len(data), 64 * 1024):
            chunk = data[offset:offset + 64 * 1024]
            connection.sendall(struct.pack("!I", len(chunk)) + chunk)
        connection.sendall(struct.pack("!I", 0))
        response = connection.recv(4096).decode("utf-8", "replace")
    if "FOUND" in response:
        return "infected"
    if "OK" in response:
        return "clean"
    raise RuntimeError("Antivirus scanner returned an invalid response")


def extract_document(data: bytes, suffix: str) -> list[dict]:
    if suffix == ".pdf":
        reader = PdfReader(io.BytesIO(data), strict=True)
        if len(reader.pages) > MAX_EXTRACTED_ITEMS:
            raise ValueError("PDF exceeds the 2,000-page extraction limit")
        result = []
        for index, page in enumerate(reader.pages):
            page_text = page.extract_text() or ""
            item = {"source_location": f"page:{index + 1}", "text": page_text}
            pairs = []
            for line in page_text.splitlines():
                match = re.match(r"^\s*([^:=\t]{1,100})\s*[:=]\s*(.+?)\s*$", line)
                if match:
                    pairs.append((match.group(1), match.group(2)))
            suggestions = suggest_numeric_fields(pairs)
            if suggestions:
                item["suggested_fields"] = suggestions
            result.append(item)
        return result
    if suffix == ".xlsx":
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        result = []
        for sheet in workbook.worksheets:
            rows = sheet.iter_rows()
            header = None
            for row_index, row in enumerate(rows, start=1):
                cells = [{"cell": cell.coordinate, "value": cell.value} for cell in row if cell.value is not None]
                if cells:
                    candidate = {"source_location": f"sheet:{sheet.title}!row:{row_index}", "cells": cells}
                    values = [cell.value for cell in row]
                    if row_index == 1:
                        header = values
                    elif header is not None:
                        suggestions = suggest_numeric_fields([
                            (str(label), str(value))
                            for label, value in zip(header, values)
                            if label is not None and value is not None
                        ])
                        if suggestions:
                            candidate["suggested_fields"] = suggestions
                    result.append(candidate)
                    if len(result) >= MAX_EXTRACTED_ITEMS:
                        return result
        return result
    if suffix == ".docx":
        document = Document(io.BytesIO(data))
        return list(islice(({"source_location": f"paragraph:{index + 1}", "text": paragraph.text}
                            for index, paragraph in enumerate(document.paragraphs)
                            if paragraph.text.strip()), MAX_EXTRACTED_ITEMS))
    text = data.decode("utf-8-sig")
    if suffix == ".csv":
        rows = list(islice(csv.reader(io.StringIO(text)), MAX_EXTRACTED_ITEMS))
        if not rows:
            return []
        headers = rows[0]
        result = []
        for index, row in enumerate(rows, start=1):
            if not any(value.strip() for value in row):
                continue
            item = {"source_location": f"row:{index}", "cells": [
                {"column": col + 1, "value": value} for col, value in enumerate(row)
            ]}
            if index > 1:
                pairs = list(zip(headers, row))
                if len(headers) == 2 and _normalized_label(headers[0]) in {"name", "field", "key", "parameter"}:
                    pairs = [(row[0], row[1])] if len(row) > 1 else []
                suggestions = suggest_numeric_fields(pairs)
                if suggestions:
                    item["suggested_fields"] = suggestions
            result.append(item)
        return result
    return [{"source_location": "text:1", "text": text}]
