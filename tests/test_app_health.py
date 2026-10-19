from fastapi.testclient import TestClient

from app.api import api


client = TestClient(api)


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_endpoints():
    for path in ["/health", "/healthz", "/ready"]:
        response = client.get(path)
        assert response.status_code == 200
        assert response.json()["status"] in {"ok", "ready"}


def test_metrics_endpoint_exposes_prometheus_data():
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert "http_requests_total" in body or "http_request_duration_seconds" in body
