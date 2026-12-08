"""Streamed multipart upload validation, magic-byte inspection, and PDF encryption check."""

from __future__ import annotations

import asyncio
import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from fastapi import UploadFile

from app.core.constants import EXTENSION_TO_MIME, SUPPORTED_EXTENSIONS
from app.core.exceptions import (
    EmptyFileError,
    EncryptedDocumentError,
    FileTooLargeError,
    InvalidFileTypeError,
    TooManyFilesError,
    ValidationDomainError,
)


@dataclass(frozen=True)
class ValidatedUpload:
    """Validated file payload ready for blob persistence and deduplication."""

    filename: str
    extension: str
    content_type: str
    data: bytes
    file_size_bytes: int
    sha256: str


def _normalize_extension(filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "jpeg":
        return "jpg"
    return ext


def _check_pdf_bytes(data: bytes, filename: str) -> None:
    if not data.startswith(b"%PDF-"):
        raise InvalidFileTypeError(
            f"File '{filename}' does not have valid PDF magic bytes.",
            details={"filename": filename, "supported_extensions": list(SUPPORTED_EXTENSIONS)},
        )
    try:
        doc = pdfium.PdfDocument(data)
        doc.close()
    except pdfium.PdfiumError as exc:
        err_code = pdfium_c.FPDF_GetLastError()
        if err_code == pdfium_c.FPDF_ERR_PASSWORD or "password" in str(exc).lower():
            raise EncryptedDocumentError(
                f"Document '{filename}' is password-protected and cannot be parsed.",
                details={"filename": filename},
            ) from exc
        # Note: a structurally broken PDF with valid %PDF- header may still be accepted
        # for downstream parser diagnostics, or if it's clearly encrypted via /Encrypt marker
        if b"/Encrypt" in data:
            raise EncryptedDocumentError(
                f"Document '{filename}' is password-protected and cannot be parsed.",
                details={"filename": filename},
            ) from exc


def _check_ooxml_bytes(data: bytes, filename: str, required_member: str) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise InvalidFileTypeError(
            f"File '{filename}' does not have valid OOXML archive signature.",
            details={"filename": filename, "supported_extensions": list(SUPPORTED_EXTENSIONS)},
        )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile as exc:
        raise InvalidFileTypeError(
            f"File '{filename}' is not a valid OOXML archive.",
            details={"filename": filename},
        ) from exc
    if required_member not in names:
        raise InvalidFileTypeError(
            f"File '{filename}' is missing required OOXML entry '{required_member}'.",
            details={"filename": filename},
        )


def _check_image_bytes(data: bytes, filename: str, ext: str) -> None:
    if ext == "png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise InvalidFileTypeError(
            f"File '{filename}' does not have valid PNG magic bytes.",
            details={"filename": filename},
        )
    if ext == "jpg" and not data.startswith(b"\xff\xd8\xff"):
        raise InvalidFileTypeError(
            f"File '{filename}' does not have valid JPEG magic bytes.",
            details={"filename": filename},
        )


def _check_text_bytes(data: bytes, filename: str) -> None:
    if b"\x00" in data:
        raise InvalidFileTypeError(
            f"File '{filename}' contains binary NUL bytes and is not valid text.",
            details={"filename": filename},
        )
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidFileTypeError(
            f"File '{filename}' is not valid UTF-8 text.",
            details={"filename": filename},
        ) from exc


def _validate_content_sync(data: bytes, filename: str, ext: str) -> None:
    if ext == "pdf":
        _check_pdf_bytes(data, filename)
    elif ext == "docx":
        _check_ooxml_bytes(data, filename, "word/document.xml")
    elif ext == "pptx":
        _check_ooxml_bytes(data, filename, "ppt/presentation.xml")
    elif ext in {"png", "jpg"}:
        _check_image_bytes(data, filename, ext)
    elif ext in {"txt", "md"}:
        _check_text_bytes(data, filename)
    else:
        raise InvalidFileTypeError(
            f"Unsupported file extension '.{ext}' for '{filename}'.",
            details={"filename": filename, "supported_extensions": list(SUPPORTED_EXTENSIONS)},
        )


async def validate_and_read_uploads(
    files: list[UploadFile],
    *,
    max_files: int,
    max_file_size_bytes: int,
    chunk_size_bytes: int = 1_048_576,
) -> list[ValidatedUpload]:
    """Validate batch limits, stream-read each file enforcing size cap, and inspect magic bytes."""
    if not files:
        raise ValidationDomainError(
            "At least one file must be provided.",
            details={"field": "files"},
        )
    if len(files) > max_files:
        raise TooManyFilesError(
            f"Batch upload accepts at most {max_files} files per request.",
            details={"received": len(files), "max_files_per_request": max_files},
        )

    validated: list[ValidatedUpload] = []
    for upload in files:
        raw_name = upload.filename or ""
        filename = Path(raw_name).name.strip()
        if not filename:
            raise ValidationDomainError(
                "Uploaded file is missing a valid filename.",
                details={"field": "files"},
            )

        ext = _normalize_extension(filename)
        if ext not in SUPPORTED_EXTENSIONS:
            raise InvalidFileTypeError(
                f"File '{filename}' has unsupported format '.{ext or 'unknown'}'.",
                details={
                    "filename": filename,
                    "supported_extensions": list(SUPPORTED_EXTENSIONS),
                },
            )

        hasher = hashlib.sha256()
        chunks: list[bytes] = []
        total_size = 0
        while True:
            chunk = await upload.read(chunk_size_bytes)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > max_file_size_bytes:
                raise FileTooLargeError(
                    f"File '{filename}' exceeds the maximum allowed size of {max_file_size_bytes} bytes.",
                    details={
                        "filename": filename,
                        "max_file_size_bytes": max_file_size_bytes,
                    },
                )
            hasher.update(chunk)
            chunks.append(chunk)

        if total_size == 0:
            raise EmptyFileError(
                f"Uploaded file '{filename}' is empty (0 bytes).",
                details={"filename": filename},
            )

        data = b"".join(chunks)
        await asyncio.to_thread(_validate_content_sync, data, filename, ext)

        validated.append(
            ValidatedUpload(
                filename=filename,
                extension=ext,
                content_type=EXTENSION_TO_MIME[ext],
                data=data,
                file_size_bytes=total_size,
                sha256=hasher.hexdigest(),
            )
        )

    return validated
