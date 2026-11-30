"""Tests for multi-page routes, analytics engine, system diagnostics, and dynamic nodes."""


def test_landing_page_includes_sections(client):
    resp = client.get("/landing")
    assert resp.status_code == 200
    assert "Device-free indoor occupancy monitoring" in resp.text
    assert "sg-navbar-mount" in resp.text
    assert "/architecture" in resp.text
    assert "/methodology" in resp.text
    assert "/docs" in resp.text
    assert "/about" not in resp.text


def test_dedicated_public_pages(client):
    assert client.get("/static/css/portal.css").status_code == 200
    for route in ("/architecture", "/methodology", "/docs", "/edge"):
        r = client.get(route)
        assert r.status_code == 200, f"Expected 200 for {route}, got {r.status_code}"
    assert client.get("/about").status_code == 404


def test_analytics_and_system_pages_require_auth(client):
    # Without cookie, redirects to /login
    r1 = client.get("/analytics", follow_redirects=False)
    r2 = client.get("/system", follow_redirects=False)
    assert r1.status_code in (302, 307)
    assert r2.status_code in (302, 307)


def test_analytics_and_system_pages_authenticated(client, admin_token):
    client.cookies.set("access_token", admin_token)
    assert client.get("/analytics").status_code == 200
    assert client.get("/system").status_code == 200
    assert client.get("/edge").status_code == 200


def test_analytics_summary_and_model_metrics_apis(client):
    summary = client.get("/api/analytics/summary")
    assert summary.status_code == 200
    s_data = summary.json()
    assert "totals" in s_data
    assert "zones" in s_data

    metrics = client.get("/api/analytics/model-metrics")
    assert metrics.status_code == 200
    m_data = metrics.json()["metrics"]
    for key in ("accuracy", "precision", "f1", "mae", "rmse"):
        assert key in m_data


def test_system_info_and_dynamic_nodes(client, admin_token):
    sys_resp = client.get("/api/system/info")
    assert sys_resp.status_code == 200
    assert "zones" in sys_resp.json()
    assert "edge_base_url" in sys_resp.json()

    add_resp = client.post(
        "/api/nodes",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"zone_id": "ZONE_TEST", "node_id": "PHONE_TEST", "x": 3.0, "y": 4.0},
    )
    assert add_resp.status_code == 200
    assert add_resp.json()["zone_id"] == "ZONE_TEST"
