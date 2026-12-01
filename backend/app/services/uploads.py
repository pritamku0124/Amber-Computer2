"""Secure handling of uploaded documents.

Checks, in order:
1. Size limit (MAX_UPLOAD_MB), enforced while reading, so a huge upload is never fully loaded.
2. Extension allow-list: .pdf, .xlsx, .csv (no .xlsm macros, no executables).
3. Content check ("magic bytes"): a .pdf must really start with %PDF-, a .xlsx must
   really be an Excel zip. Renaming virus.exe to quote.pdf does not get through.
4. .xlsx zip-bomb guard (limits on total uncompressed size and compression ratio) and macro check.
5. .csv must be UTF-8 text without binary bytes.
6. Stored under a name WE choose (its SHA-256 hash), never the user's filename, so
   there are no path tricks like "../../etc/passwd". The original name is kept only as data.
7. Identical files (same hash) are stored once.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.models import UploadedDocument

ALLOWED_TYPES = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
}
MAX_XLSX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ZIP_RATIO = 100


class UploadRejected(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def safe_display_name(filename: str | None) -> str:
    name = Path((filename or "upload").replace("\\", "/")).name  # drop any directory part
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", name).strip(" .")
    return (name or "upload")[:255]


def read_limited(stream, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 so oversized uploads are detected without reading everything."""
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UploadRejected("FILE_TOO_LARGE", f"file exceeds {max_bytes // (1024 * 1024)} MB")
    return data


def validate_content(data: bytes, ext: str) -> None:
    if not data:
        raise UploadRejected("EMPTY_FILE", "file is empty")
    if ext == ".pdf":
        if not data[:1024].lstrip().startswith(b"%PDF-"):
            raise UploadRejected("CONTENT_MISMATCH", "file is not a real PDF")
    elif ext == ".xlsx":
        if not data.startswith(b"PK\x03\x04"):
            raise UploadRejected("CONTENT_MISMATCH", "file is not a real .xlsx workbook")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
                if "xl/workbook.xml" not in names:
                    raise UploadRejected("CONTENT_MISMATCH", "zip file is not an Excel workbook")
                if any(n.lower().endswith("vbaproject.bin") for n in names):
                    raise UploadRejected("MACROS_NOT_ALLOWED", "workbooks with macros are not accepted")
                total = sum(i.file_size for i in z.infolist())
                if total > MAX_XLSX_UNCOMPRESSED or total > MAX_ZIP_RATIO * max(len(data), 1):
                    raise UploadRejected("SUSPICIOUS_ARCHIVE", "workbook expands to an unsafe size")
        except zipfile.BadZipFile as exc:
            raise UploadRejected("CONTENT_MISMATCH", "corrupt .xlsx file") from exc
    elif ext == ".csv":
        if b"\x00" in data:
            raise UploadRejected("CONTENT_MISMATCH", "CSV contains binary data")
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UploadRejected("BAD_ENCODING", "CSV must be UTF-8 text") from exc


def store_upload(db: Session, data: bytes, filename: str | None, kind: str,
                 user_id: str | None = None, upload_dir: str | None = None) -> tuple[UploadedDocument, bool]:
    """Validate and store. Returns (document_row, was_duplicate)."""
    display = safe_display_name(filename)
    ext = Path(display).suffix.lower()
    if ext not in ALLOWED_TYPES:
        raise UploadRejected("FILE_TYPE_NOT_ALLOWED", f"allowed types: {', '.join(ALLOWED_TYPES)}")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadRejected("FILE_TOO_LARGE", f"file exceeds {settings.max_upload_mb} MB")
    validate_content(data, ext)

    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(UploadedDocument).where(UploadedDocument.sha256 == sha))
    if existing:
        return existing, True

    folder = Path(upload_dir or settings.upload_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"{sha}{ext}"
    stored.write_bytes(data)
    row = UploadedDocument(id=f"doc_{sha[:12]}", user_id=user_id, original_filename=display,
                           stored_path=str(stored), content_type=ALLOWED_TYPES[ext], size_bytes=len(data),
                           sha256=sha, document_kind=kind)
    db.add(row)
    db.flush()
    return row, False
