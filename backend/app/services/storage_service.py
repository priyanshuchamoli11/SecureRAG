import logging
from pathlib import Path
import re
import uuid

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_SAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._ -]+")


def sanitize_display_filename(filename: str | None) -> str:
    """Return a clean basename safe for DB metadata (never used directly as a disk path)."""
    raw = (filename or "document.pdf").replace("\\", "/").split("/")[-1]
    cleaned = _SAFE_FILENAME_CHARS.sub("_", raw).strip(" .")
    if not cleaned:
        return "document.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned[:255]


def _resolve_under_base(base_dir: Path, relative_key: str) -> Path:
    base_resolved = base_dir.resolve()
    target = (base_resolved / relative_key).resolve()
    try:
        target.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError("Invalid storage key outside upload directory.") from exc
    return target


def save_pdf_bytes(organization_id: uuid.UUID, document_id: uuid.UUID, data: bytes) -> str:
    """Persist PDF bytes under an isolated tenant folder using UUID-based filenames."""
    base_dir = get_settings().resolved_upload_dir
    relative_key = f"{organization_id}/{document_id}.pdf"
    target = _resolve_under_base(base_dir, relative_key)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return relative_key


def delete_stored_file(storage_key: str | None) -> None:
    """Delete a stored file safely if present, ignoring missing files."""
    if not storage_key:
        return
    base_dir = get_settings().resolved_upload_dir
    try:
        target = _resolve_under_base(base_dir, storage_key)
    except ValueError:
        logger.warning("Refused to delete invalid storage key outside upload root.")
        return
    try:
        if target.exists() and target.is_file():
            target.unlink()
    except OSError as exc:
        logger.warning("Failed to remove stored file (%s).", type(exc).__name__)
