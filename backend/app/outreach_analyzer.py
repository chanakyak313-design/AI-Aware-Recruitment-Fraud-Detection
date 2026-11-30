"""Recruiter Outreach & Interview Scam Analyzer for JobShield.

Screens recruiter emails, LinkedIn DMs, WhatsApp/Telegram invites, and offer
letters for advance-fee/equipment-check scams, off-platform interview lures,
PII/financial harvesting, artificial urgency, and sender-domain anomalies.
"""

from __future__ import annotations

import re
from typing import Any

import pandas as pd

from .data_pipeline import compute_stylometric_features, standardise_columns
from .osint import run_osint_checks

TACTIC_RULES: list[dict[str, Any]] = [
    {
        "category": "advance_fee_equipment",
        "label": "Advance-Fee / Equipment-Check Scam",
        "severity": "high",
        "weight": 0.42,
        "patterns": [
            r"\b(mobile\s+check\s+deposit|deposit\s+the\s+check|e-?check\s+for\s+equipment)\b",
            r"\b(purchase|buy|order)\s+(your\s+)?(laptop|macbook|equipment|software|workstation)\s+(from\s+)?(our\s+)?(vendor|supplier|portal)\b",
            r"\b(training|onboarding|registration|background\s+check|visa|processing)\s+fee\b",
            r"\b(reimburse|reimbursement)\s+(after|once)\s+(you\s+)?(pay|purchase|send)\b",
            r"\b(wire\s+transfer|zelle|venmo|cash\s*app|bitcoin|crypto|usdt|gift\s*card)\b",
        ],
        "action": "Never deposit a check from a recruiter or pay upfront for equipment, training, or onboarding.",
    },
    {
        "category": "off_platform_lure",
        "label": "Off-Platform Interview Lure",
        "severity": "high",
        "weight": 0.28,
        "patterns": [
            r"\b(interview|contact|message|reach\s+out|text)\s+(our\s+|the\s+)?(hr|hiring\s+manager|recruiter|director)?\s*(on|via|through)\s+(telegram|whatsapp|signal|google\s+hangouts)\b",
            r"\b(telegram|whatsapp|signal)\s*(id|handle|number|interview|link)\b",
            r"\b(t\.me/|wa\.me/|chat\.whatsapp\.com)\b",
            r"\btext[- ]only\s+interview\b",
        ],
        "action": "Legitimate companies conduct interviews via corporate email, phone, or official video platforms—not Telegram or WhatsApp.",
    },
    {
        "category": "pii_harvesting",
        "label": "Sensitive PII / Financial Harvesting",
        "severity": "high",
        "weight": 0.35,
        "patterns": [
            r"\b(ssn|social\s+security\s+number)\b",
            r"\b(bank\s+(account|routing)|routing\s+number|iban|swift)\b",
            r"\b(front\s+and\s+back\s+of\s+(your\s+)?(id|driver'?s?\s+license|passport))\b",
            r"\b(credit\s+(score|report)\s+(check|verification|link))\b",
        ],
        "action": "Do not share SSN, bank routing numbers, or ID scans before verifying the employer and signing via an official HR portal.",
    },
    {
        "category": "urgency_secrecy",
        "label": "Artificial Urgency & Pressure",
        "severity": "medium",
        "weight": 0.16,
        "patterns": [
            r"\b(within\s+(the\s+next\s+)?\d+\s+hours?|expires?\s+today|urgent\s+response\s+required|immediate\s+reply\s+needed)\b",
            r"\b(only\s+\d+\s+slots?\s+left|first\s+come\s+first\s+served)\b",
            r"\b(keep\s+this\s+confidential|do\s+not\s+share\s+with\s+anyone)\b",
        ],
        "action": "Treat tight deadlines on unverified offers as a red flag; take time to verify independently.",
    },
    {
        "category": "unrealistic_terms",
        "label": "No-Interview Hire / Unrealistic Pay",
        "severity": "medium",
        "weight": 0.22,
        "patterns": [
            r"\b(no\s+interview\s+(required|needed)|hired\s+immediately|instant\s+offer)\b",
            r"\b(earn\s+\$?\d{3,4}\s+(per\s+day|daily|weekly)\s+(working\s+from\s+home|part[- ]time))\b",
            r"\b(data\s+entry|package\s+forwarding|reshipping)\b.*\b(\$\d{2,3}/hr|\$\d{3,4}/week)\b",
        ],
        "action": "Verify the role on the company's official careers page; legitimate employers rarely issue instant offers without live interviews.",
    },
]


def analyze_outreach(payload: dict[str, Any], analyzer: Any = None) -> dict[str, Any]:
    """Analyze a recruiter email, DM, or offer message for scam tactics."""
    sender_email = str(payload.get("sender_email", "") or "").strip()
    sender_name = str(payload.get("sender_name", "") or "").strip()
    subject = str(payload.get("subject", "") or "").strip()
    channel = str(payload.get("channel", "email") or "email").strip()
    message = str(payload.get("message", "") or "").strip()
    claimed_company = str(payload.get("claimed_company", "") or "").strip()
    extra_urls = payload.get("urls") or []
    live_osint = bool(payload.get("enable_live_osint", False))

    if not message and not subject:
        raise ValueError("At least one of 'message' or 'subject' must be provided.")

    combined_text = f"{subject}\n{message}".strip()
    if extra_urls:
        combined_text = f"{combined_text}\n" + " ".join(str(u) for u in extra_urls if u)

    tactics: list[dict[str, Any]] = []
    fraud_indicators: list[str] = []
    recommended_actions: list[str] = []
    raw_score = 0.04  # baseline

    for rule in TACTIC_RULES:
        matches: list[str] = []
        for pattern in rule["patterns"]:
            for m in re.finditer(pattern, combined_text, flags=re.IGNORECASE):
                snippet = m.group(0).strip()
                if snippet and snippet.lower() not in {x.lower() for x in matches}:
                    matches.append(snippet)
        if matches:
            tactics.append({
                "category": rule["category"],
                "label": rule["label"],
                "severity": rule["severity"],
                "matches": matches[:5],
            })
            fraud_indicators.append(f"{rule['label']}: matched '{matches[0]}'")
            recommended_actions.append(rule["action"])
            raw_score += rule["weight"]

    osint = run_osint_checks(
        email=sender_email,
        company=claimed_company,
        text=combined_text,
        live=live_osint,
    )

    for flag in osint.get("flags", []):
        fraud_indicators.append(flag["message"])
        raw_score += 0.22 if flag["severity"] == "high" else 0.12

    if channel in {"telegram", "whatsapp"}:
        fraud_indicators.append(f"Outreach originated on {channel.title()}, a common channel for recruitment impersonation.")
        raw_score += 0.12

    scam_probability = round(min(0.99, max(0.01, raw_score)), 4)
    risk_level = "HIGH" if scam_probability >= 0.65 else "MEDIUM" if scam_probability >= 0.35 else "LOW"

    # Independent AI stylometry (never treated as fraud evidence)
    ai_prob = None
    ai_indicators: list[str] = []
    if analyzer is not None and getattr(analyzer, "ai_model", None) is not None and len(combined_text) >= 40:
        try:
            ai_record = compute_stylometric_features(
                standardise_columns(pd.DataFrame([{"title": subject, "description": message}]))
            ).iloc[0]
            ai_cols = getattr(analyzer, "ai_feature_columns", None) or []
            if ai_cols:
                ai_df = pd.DataFrame([{col: float(ai_record.get(col, 0.0)) for col in ai_cols}])
                ai_prob = round(float(analyzer.ai_model.predict_proba(ai_df)[0, 1]), 4)
                if ai_prob >= 0.75:
                    ai_indicators.append("Stylometry suggests AI-assisted drafting (not treated as scam evidence).")
        except Exception:
            ai_prob = None

    if not recommended_actions:
        if risk_level == "LOW":
            recommended_actions.append("No classic outreach scam tactics detected; still verify the sender via the company's official directory.")
        else:
            recommended_actions.append("Verify the recruiter's identity by contacting the company through its official careers portal.")

    return {
        "scam_probability": scam_probability,
        "risk_level": risk_level,
        "channel": channel,
        "sender_email": sender_email,
        "sender_name": sender_name,
        "claimed_company": claimed_company,
        "tactics": tactics,
        "fraud_indicators": fraud_indicators,
        "ai_generation_probability": ai_prob,
        "ai_indicators": ai_indicators,
        "recommended_actions": list(dict.fromkeys(recommended_actions)),
        "osint": osint,
    }
