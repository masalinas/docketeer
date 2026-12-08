"""Unit tests for DoclingParser fast Markdown/text path, selective OCR routing, and chunking."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import pytest

from app.adapters.docling_parser import (
    DoclingParser,
    decide_ocr_enabled,
    inspect_pdf_ocr_need,
    parse_text_or_markdown,
)
from app.core.exceptions import ParserFailedError


def _make_blank_pdf() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF\n"
    )


def _make_text_pdf() -> bytes:
    stream = b"BT /F1 12 Tf 72 720 Td (Docketeer native digital PDF with plenty of extractable text content.) Tj ET"
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
        b"5 0 obj << /Length "
        + str(len(stream)).encode()
        + b" >> stream\n"
        + stream
        + b"\nendstream endobj\n"
        b"trailer << /Root 1 0 R >>\n%%EOF\n"
    )


def test_markdown_structural_chunking_preserves_headings() -> None:
    doc_id = uuid4()
    md = (
        b"# Security Policy\n\n"
        b"General overview of company security posture.\n\n"
        b"## Incident Response\n\n"
        b"Breaches must be reported within 48 hours.\n\n"
        b"### Escalation Matrix\n\n"
        b"| Severity | SLA |\n|---|---|\n| P1 | 1h |\n"
    )

    result = parse_text_or_markdown(
        md,
        filename="security.md",
        document_id=doc_id,
        collection_id="legal",
        chunk_max_tokens=128,
    )
    assert result.parser_engine == "fast-markdown"
    assert result.page_count is None
    assert len(result.chunks) == 3
    assert [c.chunk_index for c in result.chunks] == [0, 1, 2]
    assert result.chunks[0].section == "Security Policy"
    assert result.chunks[1].section == "Security Policy > Incident Response"
    assert result.chunks[2].section == "Security Policy > Incident Response > Escalation Matrix"
    assert result.chunks[1].contextualized_text.startswith(
        "security.md | Security Policy > Incident Response\n"
    )


def test_empty_text_raises_parser_failed() -> None:
    with pytest.raises(ParserFailedError):
        parse_text_or_markdown(
            b"   \n\t  ",
            filename="blank.txt",
            document_id=uuid4(),
            collection_id="default",
        )


def test_selective_ocr_routing_decisions() -> None:
    # Native digital PDF -> low_text_pages == 0 -> OCR disabled in auto mode
    pages, needs_ocr, low = inspect_pdf_ocr_need(_make_text_pdf(), text_threshold=25)
    assert pages == 1 and needs_ocr is False and low == 0
    assert decide_ocr_enabled(ext="pdf", ocr_mode="auto", pdf_needs_ocr=needs_ocr) is False
    assert decide_ocr_enabled(ext="pdf", ocr_mode="always", pdf_needs_ocr=needs_ocr) is True

    # Blank/scanned PDF -> needs_ocr == True -> OCR enabled in auto mode, disabled in never
    pages2, needs_ocr2, low2 = inspect_pdf_ocr_need(_make_blank_pdf(), text_threshold=25)
    assert pages2 == 1 and needs_ocr2 is True and low2 == 1
    assert decide_ocr_enabled(ext="pdf", ocr_mode="auto", pdf_needs_ocr=needs_ocr2) is True
    assert decide_ocr_enabled(ext="pdf", ocr_mode="never", pdf_needs_ocr=needs_ocr2) is False

    # Images always use OCR in auto mode; docx never needs OCR in auto mode
    assert decide_ocr_enabled(ext="png", ocr_mode="auto", pdf_needs_ocr=False) is True
    assert decide_ocr_enabled(ext="docx", ocr_mode="auto", pdf_needs_ocr=False) is False


async def test_docling_parser_mocked_converter_and_chunker_selective_ocr() -> None:
    @dataclass
    class _FakeProv:
        page_no: int

    @dataclass
    class _FakeItem:
        prov: list[_FakeProv]

    @dataclass
    class _FakeMeta:
        headings: list[str]
        doc_items: list[_FakeItem]

    @dataclass
    class _FakeChunk:
        text: str
        meta: _FakeMeta

    class _FakeDoc:
        pages = {1: object()}

        def export_to_markdown(self) -> str:
            return "# MSA\n\nBreach notice is 48 hours."

        def export_to_dict(self) -> dict[str, Any]:
            return {"schema_name": "DoclingDocument", "pages": 1}

    class _FakeConversion:
        document = _FakeDoc()

    class _FakeConverter:
        def __init__(self, ocr_flag: bool) -> None:
            self.ocr_flag = ocr_flag
            self.calls = 0

        def convert(self, source: Any) -> _FakeConversion:
            self.calls += 1
            return _FakeConversion()

    @dataclass
    class _FakeChunker:
        chunks_to_return: list[_FakeChunk] = field(default_factory=list)

        def chunk(self, dl_doc: Any) -> list[_FakeChunk]:
            return self.chunks_to_return

        def contextualize(self, chunk: _FakeChunk) -> str:
            return f"{' > '.join(chunk.meta.headings)}\n{chunk.text}"

    native_conv = _FakeConverter(ocr_flag=False)
    ocr_conv = _FakeConverter(ocr_flag=True)
    parser = DoclingParser(ocr_mode="auto", ocr_text_threshold=25)
    parser._converters = {False: native_conv, True: ocr_conv}
    parser._chunker = _FakeChunker(
        chunks_to_return=[
            _FakeChunk(
                text="Breach notice is 48 hours.",
                meta=_FakeMeta(
                    headings=["Section 9", "9.3 Incident Response"],
                    doc_items=[_FakeItem(prov=[_FakeProv(page_no=1)])],
                ),
            )
        ]
    )

    progress_calls: list[tuple[int, int]] = []

    async def _on_progress(done: int, total: int) -> None:
        progress_calls.append((done, total))

    # Native digital PDF should select native_conv (do_ocr=False)
    res_native = await parser.parse_and_chunk(
        _make_text_pdf(),
        filename="msa.pdf",
        content_type="application/pdf",
        document_id=uuid4(),
        collection_id="legal",
        on_progress=_on_progress,
    )
    assert native_conv.calls == 1 and ocr_conv.calls == 0
    assert res_native.parser_engine == "docling-native"
    assert res_native.page_count == 1
    assert res_native.ocr_pages == 0
    assert res_native.chunks[0].page_number == 1
    assert res_native.chunks[0].section == "Section 9 > 9.3 Incident Response"
    assert progress_calls == [(0, 2), (2, 2)]

    # Blank/scanned PDF should select ocr_conv (do_ocr=True)
    res_ocr = await parser.parse_and_chunk(
        _make_blank_pdf(),
        filename="scanned.pdf",
        content_type="application/pdf",
        document_id=uuid4(),
        collection_id="legal",
    )
    assert ocr_conv.calls == 1
    assert res_ocr.parser_engine == "docling-ocr"
    assert res_ocr.ocr_pages == 1

    # Empty chunk list raises permanent ParserFailedError
    parser._chunker = _FakeChunker(chunks_to_return=[])
    with pytest.raises(ParserFailedError):
        await parser.parse_and_chunk(
            _make_blank_pdf(),
            filename="empty-scan.pdf",
            content_type="application/pdf",
            document_id=uuid4(),
            collection_id="legal",
        )
