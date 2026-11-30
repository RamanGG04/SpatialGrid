"""Admin & role-based permission tests for SpatialGrid.

Covers: calibrate (admin vs viewer), CSV export, security mode toggle.
"""
import pytest


class TestAdminCalibrate:
    """POST /api/admin/calibrate permission tests."""

    def test_admin_calibrate_as_admin(self, client, admin_token):
        """Admin can call calibrate endpoint — expect 200."""
        resp = client.post(
            "/api/admin/calibrate",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"baseline": -50.0}
        )
        assert resp.status_code == 200

    def test_admin_calibrate_as_viewer(self, client, viewer_token):
        """Viewer cannot call calibrate endpoint — expect 403."""
        resp = client.post(
            "/api/admin/calibrate",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"baseline": -50.0}
        )
        assert resp.status_code == 403

    def test_admin_calibrate_no_auth(self, client):
        """Unauthenticated calibrate request returns 401 or 403."""
        resp = client.post(
            "/api/admin/calibrate",
            json={"baseline": -50.0}
        )
        assert resp.status_code in (401, 403)


class TestExport:
    """GET /api/admin/export CSV download tests."""

    def test_export_csv(self, client, admin_token):
        """Admin can export CSV — expect 200 and text/csv content type."""
        resp = client.get(
            "/api/admin/export",
            headers={"Authorization": f"Bearer {admin_token}"}
        )
        assert resp.status_code == 200
        content_type = resp.headers.get("content-type", "")
        assert "text/csv" in content_type, (
            f"Expected text/csv content-type, got '{content_type}'"
        )


class TestSecurityMode:
    """POST /api/admin/security-mode toggle tests."""

    def test_security_mode_toggle_on(self, client, admin_token):
        """Toggle security mode ON — expect 200."""
        resp = client.post(
            "/api/admin/security-mode",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"enabled": True}
        )
        assert resp.status_code == 200
        data = resp.json()
        # Response should acknowledge the mode
        assert "security_mode" in data or "enabled" in data or "status" in data

    def test_security_mode_toggle_off(self, client, admin_token):
        """Toggle security mode OFF — expect 200."""
        resp = client.post(
            "/api/admin/security-mode",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"enabled": False}
        )
        assert resp.status_code == 200

    def test_security_mode_as_viewer(self, client, viewer_token):
        """Viewer cannot toggle security mode — expect 403."""
        resp = client.post(
            "/api/admin/security-mode",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"enabled": True}
        )
        assert resp.status_code == 403
