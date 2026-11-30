import pytest
from fastapi.testclient import TestClient

from app.api import app
from app.osint import _is_public_ip_safe, check_lookalike_domain, run_osint_checks

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_threat_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_threat_ledger.db"
    monkeypatch.setenv("THREAT_DB_PATH", str(db_file))
    yield db_file


def test_osint_offline_detects_shorteners_off_platform_and_lookalike():
    result = run_osint_checks(
        website="https://careers-google-hr.com",
        application_url="https://bit.ly/3fakeJob",
        email="recruiter@gmail.com",
        company="Google",
        text="Join our interview channel at https://t.me/fake_hr_room",
        live=False,
    )
    codes = {flag["code"] for flag in result["flags"]}
    assert "url_shortener" in codes
    assert "off_platform_redirect" in codes
    assert "free_webmail_recruiter" in codes
    assert "lookalike_domain" in codes
    assert result["osint_risk"] == "HIGH"


def test_osint_ssrf_guard_blocks_private_and_loopback():
    assert _is_public_ip_safe("127.0.0.1") is False
    assert _is_public_ip_safe("localhost") is False
    assert _is_public_ip_safe("10.0.0.1") is False
    assert _is_public_ip_safe("192.168.1.10") is False


def test_osint_lookalike_ignores_exact_match():
    assert check_lookalike_domain("https://stripe.com", "Stripe") is None
    assert check_lookalike_domain("https://str1pe.com", "Stripe") is not None


def test_osint_endpoint():
    res = client.post(
        "/api/osint/check",
        json={
            "website": "https://acme-careers.xyz",
            "email": "hr@gmail.com",
            "company": "Acme",
            "live": False,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["live_checked"] is False
    assert body["osint_risk"] in {"MEDIUM", "HIGH"}
    codes = {f["code"] for f in body["flags"]}
    assert "high_risk_tld" in codes
    assert "free_webmail_recruiter" in codes


def test_outreach_analyzer_detects_equipment_and_telegram_scam():
    res = client.post(
        "/api/analyze-outreach",
        json={
            "sender_email": "talent.desk@gmail.com",
            "claimed_company": "Stripe",
            "channel": "email",
            "subject": "Urgent Remote Offer - Respond within 2 hours",
            "message": (
                "Congratulations! You are hired immediately with no interview required. "
                "Please message our HR manager on Telegram at https://t.me/stripe_hr_desk. "
                "We will send a mobile check deposit so you can purchase your laptop from our vendor."
            ),
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["risk_level"] == "HIGH"
    assert body["scam_probability"] >= 0.65
    categories = {t["category"] for t in body["tactics"]}
    assert "advance_fee_equipment" in categories
    assert "off_platform_lure" in categories
    assert "urgency_secrecy" in categories
    assert "unrealistic_terms" in categories
    assert len(body["recommended_actions"]) >= 1


def test_outreach_analyzer_rejects_empty_message():
    res = client.post(
        "/api/analyze-outreach",
        json={"sender_email": "a@b.com", "subject": "  ", "message": ""},
    )
    assert res.status_code == 422


def test_threat_ledger_report_list_and_cross_match():
    scam_text = (
        "Earn $900 per day doing simple remote data entry! "
        "Send a refundable registration fee via Zelle to activate your account."
    )
    report_res = client.post(
        "/api/threats/report",
        json={
            "source_type": "job_posting",
            "title": "Remote Data Entry Clerk",
            "company": "Apex Global",
            "scam_category": "advance_fee_equipment",
            "risk_level": "HIGH",
            "fraud_probability": 0.92,
            "website": "https://apex-global-careers.xyz",
            "email": "scammer.hr@gmail.com",
            "text": scam_text,
            "notes": "Asked for Zelle fee.",
        },
    )
    assert report_res.status_code == 200
    report_body = report_res.json()
    assert report_body["id"] >= 1
    assert "apex-global-careers.xyz" in report_body["indexed_indicators"]["domains"]
    # Free webmail provider itself must NOT be indexed as a domain indicator
    assert "gmail.com" not in report_body["indexed_indicators"]["domains"]
    assert "scammer.hr@gmail.com" in report_body["indexed_indicators"]["emails"]

    # List & filter
    list_res = client.get("/api/threats?q=apex")
    assert list_res.status_code == 200
    listed = list_res.json()
    assert listed["total_reports"] == 1
    assert listed["reports"][0]["company"] == "Apex Global"

    # Cross-match in /api/analyze
    analyze_res = client.post(
        "/api/analyze",
        json={
            "title": "Another Role",
            "company": "Apex Global",
            "website": "https://apex-global-careers.xyz",
            "description": "Work remotely from home.",
        },
    )
    assert analyze_res.status_code == 200
    analyze_body = analyze_res.json()
    assert analyze_body["threat_match"]["matched"] is True
    assert analyze_body["threat_match"]["total_reports"] >= 1
    assert any("Matched Known Scam Campaign" in ind for ind in analyze_body["fraud_indicators"])

    # Clean gmail.com user should NOT trigger threat_match
    clean_gmail_res = client.post(
        "/api/analyze",
        json={
            "title": "Local Bakery Assistant",
            "company": "Sweet Breads",
            "email": "owner.bakery@gmail.com",
            "description": "Help bake bread in the morning.",
        },
    )
    assert clean_gmail_res.status_code == 200
    assert clean_gmail_res.json()["threat_match"]["matched"] is False
