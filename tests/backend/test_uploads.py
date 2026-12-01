"""The upload security gate."""
import io
import zipfile
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from backend.app.database.session import make_engine
from backend.app.models import Base
from backend.app.services.uploads import UploadRejected, read_limited, safe_display_name, store_upload, validate_content

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"


def xlsx_bytes(extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        for name, content in (extra or {}).items():
            z.writestr(name, content)
    return buf.getvalue()


def code(exc_info):
    return exc_info.value.code


def test_real_files_pass():
    validate_content((SAMPLE / "datasheet_ventrix_fan500_SYNTHETIC.pdf").read_bytes(), ".pdf")
    validate_content((SAMPLE / "quotation_buildmart_SYNTHETIC.xlsx").read_bytes(), ".xlsx")
    validate_content((SAMPLE / "gem_export_SYNTHETIC.csv").read_bytes(), ".csv")


@pytest.mark.parametrize("data,ext,expected", [
    (b"MZ\x90\x00 this is an exe", ".pdf", "CONTENT_MISMATCH"),
    (b"not a zip", ".xlsx", "CONTENT_MISMATCH"),
    (b"a,b\n1,\x00\x01", ".csv", "CONTENT_MISMATCH"),
    (b"caf\xe9,1\n", ".csv", "BAD_ENCODING"),
    (b"", ".pdf", "EMPTY_FILE"),
])
def test_disguised_or_bad_files_rejected(data, ext, expected):
    with pytest.raises(UploadRejected) as e:
        validate_content(data, ext)
    assert code(e) == expected


def test_macro_workbook_rejected():
    with pytest.raises(UploadRejected) as e:
        validate_content(xlsx_bytes({"xl/vbaProject.bin": b"macro"}), ".xlsx")
    assert code(e) == "MACROS_NOT_ALLOWED"


def test_zip_bomb_rejected():
    with pytest.raises(UploadRejected) as e:
        validate_content(xlsx_bytes({"xl/worksheets/sheet1.xml": b"0" * 60_000_000}), ".xlsx")
    assert code(e) == "SUSPICIOUS_ARCHIVE"


@pytest.mark.parametrize("raw,expected", [
    ("../../etc/passwd", "passwd"), ("C:\\Windows\\evil.pdf", "evil.pdf"), ("quote<1>.pdf", "quote_1_.pdf"), ("", "upload"),
])
def test_filenames_are_sanitised(raw, expected):
    assert safe_display_name(raw) == expected


def test_size_limit_while_reading():
    with pytest.raises(UploadRejected) as e:
        read_limited(io.BytesIO(b"x" * 2000), 1000)
    assert code(e) == "FILE_TOO_LARGE"


def test_store_rejects_wrong_extension_and_dedupes(tmp_path):
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        with pytest.raises(UploadRejected) as e:
            store_upload(db, b"MZ", "virus.exe", "datasheet", upload_dir=str(tmp_path))
        assert code(e) == "FILE_TYPE_NOT_ALLOWED"
        pdf = (SAMPLE / "datasheet_ventrix_fan500_SYNTHETIC.pdf").read_bytes()
        doc, dup = store_upload(db, pdf, "../ds.pdf", "datasheet", upload_dir=str(tmp_path))
        assert not dup and doc.original_filename == "ds.pdf"
        assert Path(doc.stored_path).parent == tmp_path and Path(doc.stored_path).name == f"{doc.sha256}.pdf"
        again, dup2 = store_upload(db, pdf, "other-name.pdf", "datasheet", upload_dir=str(tmp_path))
        assert dup2 and again.id == doc.id and len(list(tmp_path.iterdir())) == 1
    engine.dispose()
