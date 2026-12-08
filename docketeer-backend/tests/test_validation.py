"""Unit tests for streamed upload validation, magic bytes, OOXML, and PDF encryption."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi import UploadFile

from app.core.exceptions import (
    EmptyFileError,
    EncryptedDocumentError,
    FileTooLargeError,
    InvalidFileTypeError,
    TooManyFilesError,
)
from app.services.validation import validate_and_read_uploads


def _make_upload(filename: str, content: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content))


def _make_ooxml(member: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(member, "<root/>")
    return buf.getvalue()


def _make_minimal_pdf() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF\n"
    )


async def test_valid_uploads_all_supported_formats() -> None:
    uploads = [
        _make_upload("doc.pdf", _make_minimal_pdf()),
        _make_upload("spec.docx", _make_ooxml("word/document.xml")),
        _make_upload("deck.pptx", _make_ooxml("ppt/presentation.xml")),
        _make_upload("notes.txt", b"hello utf-8"),
        _make_upload("readme.md", b"# Heading\nbody"),
        _make_upload("scan.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16),
        _make_upload("photo.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 16),
    ]
    results = await validate_and_read_uploads(
        uploads, max_files=10, max_file_size_bytes=1024 * 1024
    )
    assert len(results) == 7
    assert [r.extension for r in results] == [
        "pdf",
        "docx",
        "pptx",
        "txt",
        "md",
        "png",
        "jpg",
    ]
    assert all(len(r.sha256) == 64 for r in results)


async def test_reject_too_many_files_and_oversized_file() -> None:
    many = [_make_upload(f"f{i}.txt", b"ok") for i in range(11)]
    with pytest.raises(TooManyFilesError):
        await validate_and_read_uploads(many, max_files=10, max_file_size_bytes=1024)

    big = [_make_upload("big.txt", b"a" * 200)]
    with pytest.raises(FileTooLargeError):
        await validate_and_read_uploads(
            big, max_files=10, max_file_size_bytes=100, chunk_size_bytes=64
        )


async def test_reject_empty_spoofed_unsupported_and_encrypted_files() -> None:
    with pytest.raises(EmptyFileError):
        await validate_and_read_uploads(
            [_make_upload("empty.pdf", b"")], max_files=10, max_file_size_bytes=1024
        )

    with pytest.raises(InvalidFileTypeError):
        await validate_and_read_uploads(
            [_make_upload("archive.zip", b"PK\x03\x04dummy")],
            max_files=10,
            max_file_size_bytes=1024,
        )

    # Spoofed .pdf with plain text bytes
    with pytest.raises(InvalidFileTypeError):
        await validate_and_read_uploads(
            [_make_upload("spoofed.pdf", b"not actually a pdf")],
            max_files=10,
            max_file_size_bytes=1024,
        )

    # Spoofed .docx that is a plain zip without word/document.xml
    with pytest.raises(InvalidFileTypeError):
        await validate_and_read_uploads(
            [_make_upload("spoofed.docx", _make_ooxml("other.txt"))],
            max_files=10,
            max_file_size_bytes=1024,
        )

    # Binary NUL bytes in .txt
    with pytest.raises(InvalidFileTypeError):
        await validate_and_read_uploads(
            [_make_upload("bin.txt", b"abc\x00def")],
            max_files=10,
            max_file_size_bytes=1024,
        )

    # Encrypted PDF payload
    encrypted_pdf = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Filter /Standard /V 1 /R 2 /O (abc) /U (def) /P -4 >> endobj\n"
        b"trailer << /Root 1 0 R /Encrypt 2 0 R >>\n%%EOF\n"
    )
    with pytest.raises(EncryptedDocumentError):
        await validate_and_read_uploads(
            [_make_upload("locked.pdf", encrypted_pdf)],
            max_files=10,
            max_file_size_bytes=1024,
        )
