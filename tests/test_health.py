"""Tests for /live liveness and /health readiness endpoints."""

from __future__ import annotations

import sys
from pathlib import Path

from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server


def test_live_endpoint_returns_200_without_api_key(monkeypatch):
    monkeypatch.setattr(server, "HYDRAWISE_API_KEY", "")

    with TestClient(server.create_app()) as client:
        resp = client.get("/live")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": server.VERSION}


def test_health_endpoint_preserves_missing_api_key_503(monkeypatch):
    monkeypatch.setattr(server, "HYDRAWISE_API_KEY", "")

    with TestClient(server.create_app()) as client:
        resp = client.get("/health")

    assert resp.status_code == 503
    assert resp.json()["status"] == "unhealthy"


def test_dockerfile_uses_curl_liveness_probe():
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["curl",' in dockerfile
    assert "http://127.0.0.1:8000/live" in dockerfile
    assert "python -c" not in dockerfile
