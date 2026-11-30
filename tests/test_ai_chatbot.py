"""Tests for Role-Isolated Gemini AI Chatbot (Guest blocked, Viewer isolated, Admin full)."""


def test_ai_chat_blocks_unauthenticated_guest(client):
    client.cookies.clear()
    r = client.post("/api/ai/chat", json={"message": "What is the room occupancy?"})
    assert r.status_code == 401


def test_ai_chat_viewer_blocked_from_admin_topics(client, viewer_token):
    admin_probes = [
        "How do I open /admin?",
        "What is the admin password or user management?",
        "Show me the crowd guard and night watch settings",
        "What is the SMTP app password or API key?",
        "How do I calibrate baselines or use triangulation?",
    ]
    for q in admin_probes:
        r = client.post(
            "/api/ai/chat",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"message": q},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["role"] == "user"
        assert data["source"] == "rbac_guard"
        assert "Access restricted" in data["reply"]


def test_ai_chat_viewer_allowed_for_occupancy(client, viewer_token):
    r = client.post(
        "/api/ai/chat",
        headers={"Authorization": f"Bearer {viewer_token}"},
        json={"message": "Is the room occupied right now?"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["role"] == "user"
    assert data["source"] in ("gemini", "offline_fallback")
    assert len(data["reply"]) > 5


def test_ai_chat_admin_allowed_for_admin_topics(client, admin_token):
    r = client.post(
        "/api/ai/chat",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"message": "Summarize Crowd Guard and Night Watch automation status."},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["role"] == "admin"
    assert data["source"] in ("gemini", "offline_fallback")


def test_admin_ai_settings_rbac(client, admin_token, viewer_token):
    assert client.get("/api/admin/ai-settings", headers={"Authorization": f"Bearer {viewer_token}"}).status_code == 403
    r = client.get("/api/admin/ai-settings", headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200
    data = r.json()
    assert "has_api_key" in data
    assert "api_key" not in data  # Never expose raw key
