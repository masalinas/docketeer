"""Local multi-format parser with selective OCR routing (Docling + fast Markdown/text path)."""

from __future__ import annotations

import asyncio
import io
import re
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import pypdfium2 as pdfium

from app.core.exceptions import ParserFailedError
from app.ports.parser import ParsedChunk, ParseResult, ProgressCallback

OcrMode = Literal["auto", "always", "never"]

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _estimate_tokens(text: str) -> int:
    """Fast token count approximation (~4 chars/token) bounded >= 1."""
    return max(1, (len(text) + 3) // 4)


def _contextualize(filename: str, section: str | None, text: str) -> str:
    prefix = f"{filename} | {section}" if section else filename
    return f"{prefix}\n{text}"


def inspect_pdf_ocr_need(data: bytes, text_threshold: int = 25) -> tuple[int, bool, int]:
    """Inspect a PDF via pypdfium2 to determine page count and whether OCR is needed."""
    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as exc:
        raise ParserFailedError(
            f"Unable to open PDF for page inspection: {exc}",
        ) from exc

    try:
        page_count = len(pdf)
        if page_count == 0:
            return 0, False, 0
        low_text_pages = 0
        for idx in range(page_count):
            page = pdf[idx]
            try:
                textpage = page.get_textpage()
                try:
                    raw_text = textpage.get_text_range()
                finally:
                    textpage.close()
            finally:
                page.close()
            non_ws_chars = len("".join(raw_text.split()))
            if non_ws_chars < text_threshold:
                low_text_pages += 1
        return page_count, low_text_pages > 0, low_text_pages
    finally:
        pdf.close()


def decide_ocr_enabled(*, ext: str, ocr_mode: OcrMode, pdf_needs_ocr: bool) -> bool:
    """Determine whether Docling OCR should be enabled for this document."""
    if ocr_mode == "never":
        return False
    if ocr_mode == "always":
        return True
    # auto mode
    if ext in {"png", "jpg", "jpeg"}:
        return True
    if ext == "pdf":
        return pdf_needs_ocr
    return False


def _split_oversized_text(text: str, max_chars: int) -> list[str]:
    """Split a long block along paragraph or sentence/word boundaries within max_chars."""
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    current: list[str] = []
    current_len = 0

    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                parts.append("\n\n".join(current))
                current = []
                current_len = 0
            words = para.split()
            buf: list[str] = []
            buf_len = 0
            for word in words:
                add_len = len(word) + (1 if buf else 0)
                if buf and buf_len + add_len > max_chars:
                    parts.append(" ".join(buf))
                    buf = [word]
                    buf_len = len(word)
                else:
                    buf.append(word)
                    buf_len += add_len
            if buf:
                parts.append(" ".join(buf))
            continue

        sep = 2 if current else 0
        if current and current_len + sep + len(para) > max_chars:
            parts.append("\n\n".join(current))
            current = [para]
            current_len = len(para)
        else:
            current.append(para)
            current_len += sep + len(para)

    if current:
        parts.append("\n\n".join(current))
    return parts


def parse_text_or_markdown(
    data: bytes,
    *,
    filename: str,
    document_id: UUID,
    collection_id: str,
    chunk_max_tokens: int = 512,
) -> ParseResult:
    """Fast local structural parser/chunker for .txt and .md documents."""
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParserFailedError(f"Failed to decode UTF-8 text for '{filename}'.") from exc

    stripped = decoded.strip()
    if not stripped:
        raise ParserFailedError(f"Document '{filename}' yielded no extractable text.")

    max_chars = max(256, chunk_max_tokens * 4)
    heading_stack: list[tuple[int, str]] = []
    sections: list[tuple[str | None, str]] = []
    buffer_lines: list[str] = []

    def _current_breadcrumb() -> str | None:
        return " > ".join(title for _, title in heading_stack) if heading_stack else None

    def _flush() -> None:
        body = "\n".join(buffer_lines).strip()
        if body:
            sections.append((_current_breadcrumb(), body))
        buffer_lines.clear()

    for line in decoded.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            _flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            buffer_lines.append(line)
    _flush()

    if not sections:
        sections.append((_current_breadcrumb(), stripped))

    chunks: list[ParsedChunk] = []
    for section_name, body in sections:
        for piece in _split_oversized_text(body, max_chars):
            clean = piece.strip()
            if not clean:
                continue
            ctx_text = _contextualize(filename, section_name, clean)
            chunks.append(
                ParsedChunk(
                    chunk_index=len(chunks),
                    document_id=document_id,
                    collection_id=collection_id,
                    filename=filename,
                    page_number=None,
                    section=section_name,
                    text=clean,
                    contextualized_text=ctx_text,
                    token_count=_estimate_tokens(ctx_text),
                    char_count=len(clean),
                )
            )

    if not chunks:
        raise ParserFailedError(f"Document '{filename}' produced zero non-empty chunks.")

    return ParseResult(
        page_count=None,
        markdown=decoded,
        document_json={
            "filename": filename,
            "engine": "fast-markdown",
            "sections": len(sections),
            "chunk_count": len(chunks),
        },
        chunks=chunks,
        ocr_pages=0,
        parser_engine="fast-markdown",
    )


class DoclingParser:
    """Local DocumentParser using Docling with selective OCR + HybridChunker."""

    def __init__(
        self,
        *,
        ocr_mode: OcrMode = "auto",
        ocr_text_threshold: int = 25,
        chunk_max_tokens: int = 512,
        chunk_merge_peers: bool = True,
        artifacts_path: str | None = None,
    ) -> None:
        self.ocr_mode: OcrMode = ocr_mode
        self.ocr_text_threshold = ocr_text_threshold
        self.chunk_max_tokens = chunk_max_tokens
        self.chunk_merge_peers = chunk_merge_peers
        self.artifacts_path = artifacts_path or None
        self._converters: dict[bool, Any] = {}
        self._chunker: Any | None = None

    def _get_converter(self, *, enable_ocr: bool) -> Any:
        if enable_ocr in self._converters:
            return self._converters[enable_ocr]
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption
        except ImportError as exc:
            raise ParserFailedError(
                "Docling is not installed. Install optional extra 'parse' (`uv sync --extra parse`)."
            ) from exc

        pdf_options = PdfPipelineOptions(
            do_ocr=enable_ocr,
            do_table_structure=True,
            artifacts_path=self.artifacts_path,
        )
        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options),
            }
        )
        self._converters[enable_ocr] = converter
        return converter

    def _get_chunker(self) -> Any:
        if self._chunker is not None:
            return self._chunker
        try:
            from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
        except ImportError as exc:
            raise ParserFailedError(
                "docling-core is not installed. Install optional extra 'parse'."
            ) from exc

        self._chunker = HybridChunker(
            max_tokens=self.chunk_max_tokens,
            merge_peers=self.chunk_merge_peers,
        )
        return self._chunker

    def _convert_with_docling_sync(
        self,
        data: bytes,
        *,
        filename: str,
        ext: str,
        document_id: UUID,
        collection_id: str,
    ) -> ParseResult:
        page_count: int | None = None
        pdf_needs_ocr = False
        low_text_pages = 0

        if ext == "pdf":
            page_count, pdf_needs_ocr, low_text_pages = inspect_pdf_ocr_need(
                data, text_threshold=self.ocr_text_threshold
            )

        enable_ocr = decide_ocr_enabled(
            ext=ext,
            ocr_mode=self.ocr_mode,
            pdf_needs_ocr=pdf_needs_ocr,
        )

        converter = self._get_converter(enable_ocr=enable_ocr)
        chunker = self._get_chunker()

        try:
            from docling.datamodel.base_models import DocumentStream

            source: Any = DocumentStream(name=filename, stream=io.BytesIO(data))
        except ImportError:
            # Allow mocked converter unit tests when docling is not installed
            source = io.BytesIO(data)

        try:
            conversion = converter.convert(source)
            dl_doc = conversion.document
        except ParserFailedError:
            raise
        except Exception as exc:
            raise ParserFailedError(f"Docling failed to parse '{filename}': {exc}") from exc

        markdown = str(dl_doc.export_to_markdown() or "")
        doc_dict = dl_doc.export_to_dict()
        if page_count is None:
            pages_obj = getattr(dl_doc, "pages", None)
            if isinstance(pages_obj, dict) and pages_obj:
                page_count = len(pages_obj)
            elif ext in {"png", "jpg", "jpeg"}:
                page_count = 1

        chunks: list[ParsedChunk] = []
        for raw_chunk in chunker.chunk(dl_doc=dl_doc):
            raw_text = str(getattr(raw_chunk, "text", "") or "").strip()
            if not raw_text:
                continue

            meta = getattr(raw_chunk, "meta", None)
            headings = list(getattr(meta, "headings", None) or [])
            section = " > ".join(str(h).strip() for h in headings if str(h).strip()) or None

            page_number: int | None = None
            doc_items = list(getattr(meta, "doc_items", None) or [])
            for item in doc_items:
                provs = list(getattr(item, "prov", None) or [])
                for prov in provs:
                    pno = getattr(prov, "page_no", None)
                    if isinstance(pno, int) and pno >= 1:
                        page_number = pno
                        break
                if page_number is not None:
                    break

            ctx_fn = getattr(chunker, "contextualize", None)
            if callable(ctx_fn):
                ctx_raw = str(ctx_fn(chunk=raw_chunk) or "").strip()
                ctx_text = (
                    f"{filename}\n{ctx_raw}"
                    if ctx_raw
                    else _contextualize(filename, section, raw_text)
                )
            else:
                ctx_text = _contextualize(filename, section, raw_text)

            chunks.append(
                ParsedChunk(
                    chunk_index=len(chunks),
                    document_id=document_id,
                    collection_id=collection_id,
                    filename=filename,
                    page_number=page_number,
                    section=section,
                    text=raw_text,
                    contextualized_text=ctx_text,
                    token_count=_estimate_tokens(ctx_text),
                    char_count=len(raw_text),
                )
            )

        if not chunks:
            raise ParserFailedError(
                f"Document '{filename}' produced zero extractable chunks after parsing."
            )

        ocr_pages = (
            low_text_pages
            if (ext == "pdf" and enable_ocr)
            else (page_count or 1 if enable_ocr else 0)
        )
        engine_label = "docling-ocr" if enable_ocr else "docling-native"
        return ParseResult(
            page_count=page_count,
            markdown=markdown,
            document_json=doc_dict if isinstance(doc_dict, dict) else {"document": doc_dict},
            chunks=chunks,
            ocr_pages=ocr_pages,
            parser_engine=engine_label,
        )

    async def parse_and_chunk(
        self,
        data: bytes,
        *,
        filename: str,
        content_type: str,
        document_id: UUID,
        collection_id: str,
        on_progress: ProgressCallback | None = None,
    ) -> ParseResult:
        _ = content_type
        ext = Path(filename).suffix.lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"

        if on_progress is not None:
            await on_progress(0, 2)

        if ext in {"txt", "md"}:
            result = await asyncio.to_thread(
                parse_text_or_markdown,
                data,
                filename=filename,
                document_id=document_id,
                collection_id=collection_id,
                chunk_max_tokens=self.chunk_max_tokens,
            )
        else:
            result = await asyncio.to_thread(
                self._convert_with_docling_sync,
                data,
                filename=filename,
                ext=ext,
                document_id=document_id,
                collection_id=collection_id,
            )

        if on_progress is not None:
            await on_progress(2, 2)
        return result
