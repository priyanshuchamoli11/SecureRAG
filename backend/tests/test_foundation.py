from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.core.config import Settings
from app.main import app


client = TestClient(app, raise_server_exceptions=False)


def test_root_returns_running_message() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "SecureRAG API is running"}


def test_health_returns_200_when_database_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.main.check_database_connection", lambda: True)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_health_returns_503_without_leaking_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.main.check_database_connection", lambda: False)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unavailable"}


def test_unhandled_exception_does_not_leak_details() -> None:
    test_path = "/__test_boom__"
    already_registered = any(getattr(route, "path", None) == test_path for route in app.routes)
    if not already_registered:
        @app.get(test_path)
        def boom() -> None:
            raise RuntimeError("sensitive internal secret")

    response = client.get(test_path)
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "sensitive internal secret" not in response.text


TEST_JWT_SECRET = "test-secret-key-at-least-32-characters-long"


def test_cors_origins_parses_comma_separated_and_json() -> None:
    csv_settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@localhost:5432/securerag",
        jwt_secret_key=TEST_JWT_SECRET,
        cors_origins="http://localhost:3000, https://app.example.com",
    )
    assert csv_settings.cors_origins == ["http://localhost:3000", "https://app.example.com"]

    json_settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@localhost:5432/securerag",
        jwt_secret_key=TEST_JWT_SECRET,
        cors_origins='["http://localhost:3000", "https://app.example.com"]',
    )
    assert json_settings.cors_origins == ["http://localhost:3000", "https://app.example.com"]


def test_settings_rejects_invalid_database_url() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="", jwt_secret_key=TEST_JWT_SECRET)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite:///./local.db", jwt_secret_key=TEST_JWT_SECRET)


def test_settings_rejects_short_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://user:pass@localhost:5432/securerag",
            jwt_secret_key="too-short",
        )


def test_settings_effective_migration_url_fallback() -> None:
    base = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://app:pass@localhost:5433/securerag",
        jwt_secret_key=TEST_JWT_SECRET,
    )
    assert base.effective_migration_database_url == base.database_url

    with_mig = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://app:pass@localhost:5433/securerag",
        migration_database_url="postgresql+psycopg://admin:pass@localhost:5433/securerag",
        jwt_secret_key=TEST_JWT_SECRET,
    )
    assert (
        with_mig.effective_migration_database_url
        == "postgresql+psycopg://admin:pass@localhost:5433/securerag"
    )
