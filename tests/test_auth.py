"""Authentication tests for SpatialGrid.

Covers: login (valid/invalid), registration, duplicate handling.
"""
import pytest
import uuid


class TestLogin:
    """Login endpoint tests."""

    def test_login_valid_admin(self, client):
        """Admin login with correct credentials returns 200 and a JWT token."""
        resp = client.post("/api/login", json={
            "username": "admin",
            "password": "admin123"
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert len(data["access_token"]) > 0

    def test_login_valid_viewer(self, client):
        """Viewer login with correct credentials returns 200 and a JWT token."""
        resp = client.post("/api/login", json={
            "username": "viewer",
            "password": "viewer123"
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert len(data["access_token"]) > 0

    def test_login_invalid_password(self, client):
        """Login with wrong password returns 401."""
        resp = client.post("/api/login", json={
            "username": "admin",
            "password": "wrongpassword"
        })
        assert resp.status_code == 401

    def test_login_nonexistent_user(self, client):
        """Login with a user that doesn't exist returns 401."""
        resp = client.post("/api/login", json={
            "username": "ghost_user_does_not_exist",
            "password": "whatever"
        })
        assert resp.status_code == 401


class TestRegister:
    """Registration endpoint tests."""

    def test_register_new_user(self, client):
        """Register a brand-new user, expect 200 or 201."""
        unique_name = f"testuser_{uuid.uuid4().hex[:8]}"
        resp = client.post("/api/register", json={
            "username": unique_name,
            "password": "securePass1!",
            "role": "user"
        })
        assert resp.status_code in (200, 201)

    def test_register_duplicate(self, client):
        """Re-registering an existing username returns 400 or 409."""
        unique_name = f"dupuser_{uuid.uuid4().hex[:8]}"
        # First registration – should succeed
        client.post("/api/register", json={
            "username": unique_name,
            "password": "pass123",
            "role": "user"
        })
        # Second registration – should fail
        resp = client.post("/api/register", json={
            "username": unique_name,
            "password": "pass123",
            "role": "user"
        })
        assert resp.status_code in (400, 409)
