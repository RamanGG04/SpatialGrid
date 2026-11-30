"""Telemetry ingestion tests for SpatialGrid.

Covers: valid ingest, missing fields, invalid types, malformed JSON, batch send.
"""
import pytest


class TestTelemetryIngest:
    """POST /api/telemetry tests."""

    def test_telemetry_valid(self, client):
        """POST valid telemetry with all required fields returns 200."""
        resp = client.post("/api/telemetry", json={
            "zone_id": "ZONE_A",
            "rssi": -55.0,
            "node_id": "WIN_01",
            "timestamp": "2026-01-01T12:00:00"
        })
        assert resp.status_code == 200

    def test_telemetry_missing_zone_id(self, client):
        """POST without zone_id returns 422 (validation error)."""
        resp = client.post("/api/telemetry", json={
            "rssi": -55.0,
            "node_id": "WIN_01"
        })
        assert resp.status_code == 422

    def test_telemetry_missing_rssi(self, client):
        """POST without rssi returns 422."""
        resp = client.post("/api/telemetry", json={
            "zone_id": "ZONE_A",
            "node_id": "WIN_01"
        })
        assert resp.status_code == 422

    def test_telemetry_invalid_rssi(self, client):
        """POST with rssi as a non-numeric string returns 422."""
        resp = client.post("/api/telemetry", json={
            "zone_id": "ZONE_A",
            "rssi": "not_a_number",
            "node_id": "WIN_01"
        })
        assert resp.status_code == 422

    def test_telemetry_malformed_json(self, client):
        """POST with garbage body returns 422."""
        resp = client.post(
            "/api/telemetry",
            content=b"this is not json at all {{{",
            headers={"Content-Type": "application/json"}
        )
        assert resp.status_code == 422

    def test_telemetry_batch(self, client):
        """Send 20 valid telemetry samples rapidly — all should succeed."""
        for i in range(20):
            resp = client.post("/api/telemetry", json={
                "zone_id": "ZONE_B",
                "rssi": -50.0 - (i * 0.5),
                "node_id": f"BATCH_NODE_{i:02d}",
                "timestamp": f"2026-01-01T12:00:{i:02d}"
            })
            assert resp.status_code == 200, f"Sample {i} failed with {resp.status_code}"
