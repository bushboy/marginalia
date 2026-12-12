from fastapi.testclient import TestClient

from app.main import app
from app.settings import Settings, settings


def test_feature_flag_defaults_are_off():
    for name in (
        "feature_live_activity",
        "feature_audio_brief",
        "feature_trust_report",
        "feature_qr_handoff",
        "feature_mcp",
        "feature_whatsapp_intake",
    ):
        assert Settings.model_fields[name].default is False


def test_config_reports_the_flags(monkeypatch):
    monkeypatch.setattr(settings, "feature_live_activity", True)
    monkeypatch.setattr(settings, "feature_audio_brief", False)
    monkeypatch.setattr(settings, "feature_trust_report", False)
    monkeypatch.setattr(settings, "feature_qr_handoff", False)
    monkeypatch.setattr(settings, "feature_mcp", False)
    monkeypatch.setattr(settings, "feature_whatsapp_intake", False)
    with TestClient(app) as client:
        response = client.get("/api/config")
    assert response.status_code == 200
    assert response.json() == {
        "features": {
            "live_activity": True,
            "audio_brief": False,
            "trust_report": False,
            "qr_handoff": False,
            "mcp": False,
            "whatsapp_intake": False,
        }
    }
