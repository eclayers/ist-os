"""Phase 0 smoke test for FastAPI OpenAPI 3.1 schema export."""

from fastapi.testclient import TestClient

from ist_api.main import app


def test_healthz_and_openapi_31() -> None:
    """Verify /healthz contract and OpenAPI 3.1 schema emission."""
    client = TestClient(app)
    response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "ist-api"

    schema = app.openapi()
    assert schema["openapi"].startswith("3.1")
    assert "/healthz" in schema["paths"]
    assert "HealthResponse" in schema["components"]["schemas"]
