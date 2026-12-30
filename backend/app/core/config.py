from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"
ALLOWED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}


def _validate_postgres_url(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if not cleaned.startswith(("postgresql://", "postgresql+psycopg://", "postgres://")):
        raise ValueError(f"{field_name} must use a PostgreSQL scheme.")
    return cleaned


class Settings(BaseSettings):
    """Application settings loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "SecureRAG API"
    app_version: str = "0.5.0"
    environment: str = "development"
    debug: bool = False

    # Runtime database connection (use a non-superuser role without BYPASSRLS for RLS enforcement).
    database_url: str
    # Optional privileged database URL used by Alembic migrations and role provisioning.
    migration_database_url: str | None = None
    db_connect_timeout: int = 5

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30

    # Allow either a JSON array (e.g. '["http://localhost:3000"]') or comma-separated origins.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    # Document upload & chunking settings (Phase 3).
    upload_dir: str = "uploads"
    max_upload_size_mb: int = 10
    chunk_size_chars: int = 1000
    chunk_overlap_chars: int = 200

    # Embedding & vector search settings (Phase 4).
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimension: int = 384
    embedding_batch_size: int = 32

    # LLM / RAG settings (Phase 5).
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = 30.0
    rag_top_k: int = 5
    rag_max_context_chars: int = 12000
    rag_min_similarity: float | None = None

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        return _validate_postgres_url(value, "DATABASE_URL")

    @field_validator("migration_database_url")
    @classmethod
    def validate_migration_database_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        return _validate_postgres_url(stripped, "MIGRATION_DATABASE_URL")

    @field_validator("db_connect_timeout")
    @classmethod
    def validate_db_connect_timeout(cls, value: int) -> int:
        if value < 1 or value > 60:
            raise ValueError("DB_CONNECT_TIMEOUT must be between 1 and 60 seconds.")
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_key(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
        return cleaned

    @field_validator("jwt_algorithm")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in ALLOWED_JWT_ALGORITHMS:
            raise ValueError(f"JWT_ALGORITHM must be one of {sorted(ALLOWED_JWT_ALGORITHMS)}.")
        return normalized

    @field_validator("jwt_access_token_expire_minutes")
    @classmethod
    def validate_jwt_expire_minutes(cls, value: int) -> int:
        if value < 1 or value > 1440:
            raise ValueError("JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and 1440.")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of origins.")
                return [str(origin).strip() for origin in parsed if str(origin).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        raise ValueError("CORS_ORIGINS must be a list or comma-separated string.")

    @field_validator("max_upload_size_mb")
    @classmethod
    def validate_max_upload_size_mb(cls, value: int) -> int:
        if value < 1 or value > 50:
            raise ValueError("MAX_UPLOAD_SIZE_MB must be between 1 and 50.")
        return value

    @field_validator("chunk_size_chars")
    @classmethod
    def validate_chunk_size_chars(cls, value: int) -> int:
        if value < 200 or value > 4000:
            raise ValueError("CHUNK_SIZE_CHARS must be between 200 and 4000.")
        return value

    @field_validator("chunk_overlap_chars")
    @classmethod
    def validate_chunk_overlap_chars(cls, value: int) -> int:
        if value < 0 or value > 1000:
            raise ValueError("CHUNK_OVERLAP_CHARS must be between 0 and 1000.")
        return value

    @field_validator("embedding_model_name")
    @classmethod
    def validate_embedding_model_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("EMBEDDING_MODEL_NAME must not be empty.")
        return cleaned

    @field_validator("embedding_dimension")
    @classmethod
    def validate_embedding_dimension(cls, value: int) -> int:
        if value < 64 or value > 4096:
            raise ValueError("EMBEDDING_DIMENSION must be between 64 and 4096.")
        return value

    @field_validator("embedding_batch_size")
    @classmethod
    def validate_embedding_batch_size(cls, value: int) -> int:
        if value < 1 or value > 256:
            raise ValueError("EMBEDDING_BATCH_SIZE must be between 1 and 256.")
        return value

    @field_validator("gemini_api_key")
    @classmethod
    def normalize_gemini_api_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("gemini_model")
    @classmethod
    def validate_gemini_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "/" in cleaned or "?" in cleaned or "#" in cleaned:
            raise ValueError("GEMINI_MODEL must be a valid model name.")
        return cleaned

    @field_validator("gemini_timeout_seconds")
    @classmethod
    def validate_gemini_timeout(cls, value: float) -> float:
        if value < 1.0 or value > 120.0:
            raise ValueError("GEMINI_TIMEOUT_SECONDS must be between 1 and 120.")
        return value

    @field_validator("rag_top_k")
    @classmethod
    def validate_rag_top_k(cls, value: int) -> int:
        if value < 1 or value > 20:
            raise ValueError("RAG_TOP_K must be between 1 and 20.")
        return value

    @field_validator("rag_max_context_chars")
    @classmethod
    def validate_rag_max_context_chars(cls, value: int) -> int:
        if value < 1000 or value > 50000:
            raise ValueError("RAG_MAX_CONTEXT_CHARS must be between 1000 and 50000.")
        return value

    @field_validator("rag_min_similarity")
    @classmethod
    def validate_rag_min_similarity(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if value < -1.0 or value > 1.0:
            raise ValueError("RAG_MIN_SIMILARITY must be between -1.0 and 1.0.")
        return value

    @model_validator(mode="after")
    def validate_chunk_overlap_less_than_size(self) -> "Settings":
        if self.chunk_overlap_chars >= self.chunk_size_chars:
            raise ValueError("CHUNK_OVERLAP_CHARS must be smaller than CHUNK_SIZE_CHARS.")
        return self

    @property
    def effective_migration_database_url(self) -> str:
        """Return MIGRATION_DATABASE_URL if configured, otherwise DATABASE_URL."""
        return self.migration_database_url or self.database_url

    @property
    def resolved_upload_dir(self) -> Path:
        """Return absolute path to the upload storage directory."""
        path = Path(self.upload_dir)
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
