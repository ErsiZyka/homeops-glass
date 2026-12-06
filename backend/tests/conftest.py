"""Shared pytest helpers for CSRF cookie + server-side step-up token authentication."""

from __future__ import annotations

from fastapi.testclient import TestClient


def login_with_csrf(
    client: TestClient, username: str = "admin", password: str = "changeme-mi9"
) -> str:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    csrf = resp.json().get("csrf_token") or client.cookies.get("mi9_csrf", "")
    assert csrf
    client.headers.update({"X-MI9-CSRF": csrf})
    return csrf


def step_up_headers(
    client: TestClient, action: str, resource: str = "*", password: str = "changeme-mi9"
) -> dict[str, str]:
    resp = client.post(
        "/api/auth/step-up",
        json={"password": password, "action": action, "resource": resource},
    )
    assert resp.status_code == 200, resp.text
    return {"X-MI9-StepUp-Token": resp.json()["step_up_token"]}
