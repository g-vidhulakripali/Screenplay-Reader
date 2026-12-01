"""PDF loading, error handling, word geometry and page-furniture removal."""
import pytest

from screenplay_reader.pdf_engine.document import (EncryptedPdfError, InvalidPdfError, PdfDocument,
                                                   ScannedPdfError, find_tessdata, fitz)
from screenplay_reader.pdf_engine.furniture import detect_furniture
from screenplay_reader.screenplay_parser import extract_pages


def test_invalid_pdf(tmp_path):
    bad = tmp_path / "not_a_pdf.pdf"
    bad.write_text("this is plain text, not a PDF")
    with pytest.raises(InvalidPdfError):
        PdfDocument(bad)
    with pytest.raises(InvalidPdfError):
        PdfDocument(tmp_path / "missing.pdf")


def test_password_protected_pdf(tmp_path, sample_pdf):
    doc = fitz.open(sample_pdf)
    enc = tmp_path / "locked.pdf"
    doc.save(str(enc), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()
    with pytest.raises(EncryptedPdfError):
        PdfDocument(enc)
    with pytest.raises(EncryptedPdfError):
        PdfDocument(enc, password="wrong")
    ok = PdfDocument(enc, password="secret")
    assert ok.page_count == 5
    ok.close()


def test_scanned_pdf_detected(tmp_path, sample_pdf):
    # Build an image-only PDF from a rendered page (no text layer).
    src = fitz.open(sample_pdf)
    pix = src[1].get_pixmap(dpi=72)
    scanned = fitz.open()
    for _ in range(2):
        page = scanned.new_page(width=612, height=792)
        page.insert_image(page.rect, pixmap=pix)
    path = tmp_path / "scanned.pdf"
    scanned.save(str(path))
    pdf = PdfDocument(path)
    assert pdf.looks_scanned()
    if find_tessdata() is None:
        with pytest.raises(ScannedPdfError) as e:
            extract_pages(pdf)
        assert "Tesseract" in str(e.value)
    pdf.close()


def test_word_coordinates_are_on_the_page(sample_pdf):
    pdf = PdfDocument(sample_pdf)
    pages, ocr, _ = extract_pages(pdf)
    assert not ocr and len(pages) == 5
    seen = set()
    for p in pages:
        for ln in p.lines:
            for w in ln.words:
                assert 0 <= w.x0 < w.x1 <= p.width
                assert 0 <= w.y0 < w.y1 <= p.height
                assert w.page == p.page
                assert w.index not in seen
                seen.add(w.index)
    pdf.close()


def test_page_furniture_removed(sample_pdf):
    pdf = PdfDocument(sample_pdf)
    pages, _, _ = extract_pages(pdf)
    removed = detect_furniture(pages)
    by_text = {}
    for p in pages:
        for ln in p.lines:
            if ln.index in removed:
                by_text.setdefault(ln.text, set()).add(removed[ln.index])
    for n in ("2.", "3.", "4.", "5."):
        assert by_text[n] == {"page number"}
    assert by_text["THE LIGHTHOUSE KEEPER - Draft 3"] == {"repeated header/footer"}
    assert by_text["Synthetic test screenplay. Not for distribution."] == {"repeated header/footer"}
    assert by_text["(MORE)"] == {"continuation marker"}
    assert by_text["1"] == {"scene number"} and by_text["2"] == {"scene number"}
    # nothing story-related is removed
    assert not any("Rain hammers" in t or "MAYA" == t for t in by_text)
    pdf.close()
