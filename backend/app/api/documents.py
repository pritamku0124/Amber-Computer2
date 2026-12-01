"""Upload datasheets, quotations and GeM exports; extract products/prices with evidence."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from agents.shared.schemas import SupplierRecord
from backend.app.core.config import settings
from backend.app.models import ProcurementRequestRow
from backend.app.services.catalog_repository import (
    SaveSummary,
    add_candidates,
    save_product,
    save_quotation,
    save_supplier,
)
from backend.app.services.uploads import UploadRejected, read_limited, store_upload
from document_processing.extraction.document_extractor import extract_document
from document_processing.pdf.reader import PdfReadError

from .deps import Authenticated, get_db

router = APIRouter(prefix="/api/v1/documents", tags=["documents"], dependencies=[Authenticated])


@router.post("", status_code=status.HTTP_201_CREATED)
def upload_document(
    file: UploadFile = File(...),
    kind: Literal["datasheet", "certificate", "quotation", "gem_export"] = Form(...),
    request_id: str | None = Form(default=None),
    supplier_name: str | None = Form(default=None, max_length=200),
    supplier_gstin: str | None = Form(default=None, max_length=15),
    manufacturer: str | None = Form(default=None, max_length=200),
    model_number: str | None = Form(default=None, max_length=100),
    db: Session = Depends(get_db),
) -> dict:
    request_row = None
    if request_id:
        request_row = db.get(ProcurementRequestRow, request_id)
        if request_row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    # Validate the form BEFORE storing anything, so bad input never leaves a file on disk.
    supplier = None
    if supplier_name:
        try:
            supplier = SupplierRecord(name=supplier_name, gstin=supplier_gstin or None)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                {"code": "INVALID_SUPPLIER", "message": exc.errors()[0]["msg"]}) from exc
    try:
        data = read_limited(file.file, settings.max_upload_mb * 1024 * 1024)
        doc, duplicate = store_upload(db, data, file.filename, kind)
        extraction = extract_document(
            Path(doc.stored_path), kind=kind, document_id=doc.id, document_name=doc.original_filename,
            manufacturer_hint=manufacturer, model_hint=model_number, supplier=supplier,
        )
    except UploadRejected as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": exc.code, "message": str(exc)}) from exc
    except (PdfReadError, ValueError) as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": "UNREADABLE_DOCUMENT", "message": str(exc)[:300]}) from exc

    summary = SaveSummary()
    for p in extraction.products:
        save_product(db, p, summary)
    for s in extraction.suppliers:
        save_supplier(db, s, summary)
    for q in extraction.quotations:
        save_quotation(db, q, summary)
    if request_row is not None:
        add_candidates(db, request_row, list(summary.product_ids.values()))
    db.commit()
    return {
        "document": {"id": doc.id, "filename": doc.original_filename, "kind": kind, "size_bytes": doc.size_bytes,
                     "duplicate_upload": duplicate},
        "extracted": {"products": [p.model_dump(mode="json") for p in extraction.products],
                      "quotations": [q.model_dump(mode="json") for q in extraction.quotations]},
        "warnings": extraction.warnings,
        "saved": {k: v for k, v in vars(summary).items() if not isinstance(v, dict)},
        "product_ids": list(summary.product_ids.values()),
    }
