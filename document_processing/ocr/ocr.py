"""OCR for scanned documents: optional, honestly reported when unavailable.

OCR needs the Tesseract program installed on the machine plus the `pytesseract`
package, and a PDF-to-image step. None of that is installed on the dev machine,
so scanned pages are reported as "OCR needed" instead of silently yielding nothing.
"""
from __future__ import annotations

import shutil


def ocr_available() -> bool:
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


OCR_UNAVAILABLE_MESSAGE = (
    "This document has pages without a text layer (probably scanned). OCR is not installed, "
    "so they were not read. Upload a text-based PDF or an Excel version, or install Tesseract."
)
