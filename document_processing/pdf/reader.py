"""Read a PDF page by page, so every extracted value can cite its page number.

Uses pypdf (pure Python; works under Windows Smart App Control). PyMuPDF is
used instead if it is importable, since it's faster and better with complex layouts.
Pages with no extractable text are reported: they are probably scanned images
and need OCR.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

MAX_PAGES = 200


@dataclass
class PdfPage:
    number: int  # 1-based
    lines: list[str]

    @property
    def has_text(self) -> bool:
        return any(line.strip() for line in self.lines)


@dataclass
class PdfDocument:
    pages: list[PdfPage]
    engine: str
    warnings: list[str] = field(default_factory=list)

    @property
    def pages_without_text(self) -> list[int]:
        return [p.number for p in self.pages if not p.has_text]


class PdfReadError(Exception):
    pass


def _clean_lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in (text or "").splitlines() if line.strip()]


def read_pdf(path: str | Path) -> PdfDocument:
    path = Path(path)
    try:
        import fitz  # PyMuPDF (optional)

        with fitz.open(path) as doc:
            pages = [PdfPage(i + 1, _clean_lines(page.get_text())) for i, page in enumerate(doc) if i < MAX_PAGES]
        engine = "pymupdf"
    except Exception:  # not installed, or blocked by the OS: fall back to pure Python
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError as PypdfError

        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                raise PdfReadError("PDF is password-protected; upload an unprotected copy")
            pages = [PdfPage(i + 1, _clean_lines(page.extract_text() or ""))
                     for i, page in enumerate(reader.pages) if i < MAX_PAGES]
        except PypdfError as exc:
            raise PdfReadError(f"not a readable PDF: {exc}") from exc
        engine = "pypdf"

    doc = PdfDocument(pages=pages, engine=engine)
    if doc.pages_without_text:
        doc.warnings.append(f"pages {doc.pages_without_text} have no text layer (scanned?); OCR needed")
    if len(pages) == MAX_PAGES:
        doc.warnings.append(f"only the first {MAX_PAGES} pages were read")
    return doc
