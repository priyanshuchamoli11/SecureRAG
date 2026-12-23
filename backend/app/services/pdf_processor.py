from dataclasses import dataclass
import re

from app.services.errors import ValidationDomainError

PDF_MAGIC_PREFIX = b"%PDF-"
ALLOWED_CONTENT_TYPES = {"application/pdf", "application/x-pdf", "application/octet-stream", ""}
_MULTI_SPACE_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    page_number: int
    content: str
    char_count: int


def validate_pdf_upload(
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    max_size_bytes: int,
) -> None:
    """Validate uploaded PDF extension, MIME hint, size limit, and magic header."""
    if not filename or not filename.strip().lower().endswith(".pdf"):
        raise ValidationDomainError("Only PDF files (.pdf) are supported.")

    normalized_ct = (content_type or "").split(";")[0].strip().lower()
    if normalized_ct not in ALLOWED_CONTENT_TYPES:
        raise ValidationDomainError("Invalid file content type. Expected application/pdf.")

    if not data:
        raise ValidationDomainError("Uploaded PDF file is empty.")

    if len(data) > max_size_bytes:
        max_mb = max_size_bytes // (1024 * 1024)
        raise ValidationDomainError(f"PDF exceeds the maximum allowed size of {max_mb} MB.")

    if not data.startswith(PDF_MAGIC_PREFIX):
        raise ValidationDomainError("Uploaded file is not a valid PDF document.")


def _normalize_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    normalized = "\n".join(lines).strip()
    return _MULTI_NEWLINE_RE.sub("\n\n", normalized)


def extract_pdf_pages(data: bytes) -> tuple[list[ExtractedPage], int]:
    """Extract normalized text page-by-page using PyMuPDF.

    Returns ``(non_empty_pages, total_page_count)``.
    """
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValidationDomainError("Could not parse the uploaded PDF file.") from exc

    try:
        if doc.needs_pass:
            raise ValidationDomainError("Password-protected PDFs are not supported.")

        total_pages = doc.page_count
        if total_pages == 0:
            raise ValidationDomainError("PDF document contains no pages.")

        pages: list[ExtractedPage] = []
        for index in range(total_pages):
            page = doc.load_page(index)
            extracted = _normalize_text(page.get_text("text"))
            if extracted:
                pages.append(ExtractedPage(page_number=index + 1, text=extracted))
        return pages, total_pages
    finally:
        doc.close()


def _find_split_point(text: str, start: int, target_end: int) -> int:
    """Prefer splitting on paragraph, newline, sentence, or space boundaries."""
    min_split = start + max((target_end - start) // 2, 1)
    window = text[min_split:target_end]

    for sep in ("\n\n", "\n", ". ", "? ", "! ", "; ", " "):
        idx = window.rfind(sep)
        if idx != -1:
            split = min_split + idx + len(sep)
            if split > start:
                return split
    return target_end


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    chunk_size: int,
    chunk_overlap: int,
) -> list[TextChunk]:
    """Split extracted pages into overlapping chunks while preserving page citations."""
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size.")

    chunks: list[TextChunk] = []
    chunk_index = 0

    for page in pages:
        text = page.text.strip()
        if not text:
            continue

        start = 0
        length = len(text)
        while start < length:
            target_end = min(start + chunk_size, length)
            if target_end < length:
                end = _find_split_point(text, start, target_end)
            else:
                end = length

            piece = text[start:end].strip()
            if piece:
                chunks.append(
                    TextChunk(
                        chunk_index=chunk_index,
                        page_number=page.page_number,
                        content=piece,
                        char_count=len(piece),
                    )
                )
                chunk_index += 1

            if end >= length:
                break

            next_start = max(end - chunk_overlap, start + 1)
            # Snap forward to avoid starting a chunk mid-word when possible.
            if next_start > 0 and text[next_start - 1] not in (" ", "\n"):
                next_space = text.find(" ", next_start, end)
                if next_space != -1 and next_space + 1 < end:
                    next_start = next_space + 1
            start = next_start

    return chunks
