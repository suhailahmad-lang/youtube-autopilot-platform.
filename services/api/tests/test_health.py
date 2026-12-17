import importlib

from fastapi.testclient import TestClient


def _client(monkeypatch):
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-auth")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:8080")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
    )
    from app.config import get_settings

    get_settings.cache_clear()
    import app.main as main
    main = importlib.reload(main)

    return main, TestClient(main.app)


def test_liveness_is_available_without_database(monkeypatch) -> None:
    _, client = _client(monkeypatch)
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_fails_closed_when_database_is_unavailable(monkeypatch) -> None:
    main, client = _client(monkeypatch)
    monkeypatch.setattr(main, "database_is_ready", lambda: False)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "dependency": "database"}


def test_readiness_passes_when_database_is_available(monkeypatch) -> None:
    main, client = _client(monkeypatch)
    monkeypatch.setattr(main, "database_is_ready", lambda: True)
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "dependency": "database"}



def test_cors_allows_profile_and_automation_put_requests(monkeypatch) -> None:
    _, client = _client(monkeypatch)
    response = client.options(
        "/channels/test/profile",
        headers={
            "Origin": "http://localhost:8080",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8080"
    assert "PUT" in response.headers["access-control-allow-methods"]
