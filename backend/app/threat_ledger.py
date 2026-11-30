"""Persistent Threat Ledger & Community Scam Reporting for JobShield.

Stores confirmed/reported scam postings and outreach messages in SQLite,
indexes normalized domains, recruiter emails, URLs, and SHA-256 text
fingerprints, and cross-checks new screenings against known campaigns.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .osint import FREE_WEBMAIL_DOMAINS, extract_urls_and_domains


def _get_db_path() -> Path:
    custom = os.getenv("THREAT_DB_PATH", "").strip()
    if custom:
        return Path(custom)
    return DATA_DIR / "threat_ledger.db"


def _connect() -> sqlite3.Connection:
    db_path = _get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS threat_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                source_type TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                scam_category TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                fraud_probability REAL NOT NULL,
                domains_json TEXT NOT NULL,
                emails_json TEXT NOT NULL,
                urls_json TEXT NOT NULL,
                text_fingerprint TEXT NOT NULL,
                notes TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS threat_indicators (
                indicator_type TEXT NOT NULL,
                indicator_value TEXT NOT NULL,
                report_count INTEGER NOT NULL DEFAULT 1,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                latest_category TEXT NOT NULL,
                PRIMARY KEY (indicator_type, indicator_value)
            );
            """
        )


def compute_text_fingerprint(text: str) -> str:
    """Compute a normalized SHA-256 fingerprint for scam template matching."""
    normalized = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if len(normalized) < 20:
        return ""
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _upsert_indicator(
    conn: sqlite3.Connection,
    indicator_type: str,
    indicator_value: str,
    now_iso: str,
    category: str,
) -> None:
    if not indicator_value:
        return
    conn.execute(
        """
        INSERT INTO threat_indicators (
            indicator_type, indicator_value, report_count, first_seen, last_seen, latest_category
        ) VALUES (?, ?, 1, ?, ?, ?)
        ON CONFLICT(indicator_type, indicator_value) DO UPDATE SET
            report_count = threat_indicators.report_count + 1,
            last_seen = excluded.last_seen,
            latest_category = excluded.latest_category
        """,
        (indicator_type, indicator_value, now_iso, now_iso, category),
    )


def report_threat(payload: dict[str, Any]) -> dict[str, Any]:
    """Persist a reported scam job posting or recruiter outreach message."""
    init_db()
    now_iso = datetime.now(timezone.utc).isoformat()
    source_type = str(payload.get("source_type", "job_posting") or "job_posting")
    title = str(payload.get("title", "") or "").strip()[:300]
    company = str(payload.get("company", "") or "").strip()[:300]
    scam_category = str(payload.get("scam_category", "suspicious_posting") or "suspicious_posting").strip()[:120]
    risk_level = str(payload.get("risk_level", "HIGH") or "HIGH").strip()[:32]
    fraud_probability = float(payload.get("fraud_probability", 0.0) or 0.0)
    notes = str(payload.get("notes", "") or "").strip()[:1000]

    website = str(payload.get("website", "") or "")
    application_url = str(payload.get("application_url", "") or "")
    email = str(payload.get("email", "") or "")
    text = str(payload.get("text", "") or "")

    extracted = extract_urls_and_domains(
        website=website,
        application_url=application_url,
        email=email,
        text=text,
    )
    # Never index free webmail provider domains globally; index exact email addresses instead.
    indexable_domains = [d for d in extracted["domains"] if d not in FREE_WEBMAIL_DOMAINS]
    fingerprint = compute_text_fingerprint(f"{title} {text}")

    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO threat_reports (
                created_at, source_type, title, company, scam_category,
                risk_level, fraud_probability, domains_json, emails_json,
                urls_json, text_fingerprint, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso,
                source_type,
                title or "Untitled report",
                company,
                scam_category,
                risk_level,
                fraud_probability,
                json.dumps(indexable_domains),
                json.dumps(extracted["emails"]),
                json.dumps(extracted["urls"]),
                fingerprint,
                notes,
            ),
        )
        report_id = cur.lastrowid

        for dom in indexable_domains:
            _upsert_indicator(conn, "domain", dom, now_iso, scam_category)
        for addr in extracted["emails"]:
            _upsert_indicator(conn, "email", addr, now_iso, scam_category)
        for url in extracted["urls"]:
            _upsert_indicator(conn, "url", url.lower(), now_iso, scam_category)
        if fingerprint:
            _upsert_indicator(conn, "text_hash", fingerprint, now_iso, scam_category)

    return {
        "id": report_id,
        "created_at": now_iso,
        "indexed_indicators": {
            "domains": indexable_domains,
            "emails": extracted["emails"],
            "urls": extracted["urls"],
            "text_fingerprint": bool(fingerprint),
        },
    }


def match_threat(
    website: str = "",
    application_url: str = "",
    email: str = "",
    title: str = "",
    text: str = "",
) -> dict[str, Any]:
    """Check if any extracted domain, email, URL, or text fingerprint is in the ledger."""
    init_db()
    extracted = extract_urls_and_domains(
        website=website,
        application_url=application_url,
        email=email,
        text=text,
    )
    indexable_domains = [d for d in extracted["domains"] if d not in FREE_WEBMAIL_DOMAINS]
    fingerprint = compute_text_fingerprint(f"{title} {text}")

    candidates: list[tuple[str, str]] = []
    for dom in indexable_domains:
        candidates.append(("domain", dom))
    for addr in extracted["emails"]:
        candidates.append(("email", addr))
    for url in extracted["urls"]:
        candidates.append(("url", url.lower()))
    if fingerprint:
        candidates.append(("text_hash", fingerprint))

    if not candidates:
        return {"matched": False, "total_reports": 0, "matches": []}

    matches: list[dict[str, Any]] = []
    with _connect() as conn:
        for ind_type, ind_val in candidates:
            row = conn.execute(
                """
                SELECT indicator_type, indicator_value, report_count, first_seen, last_seen, latest_category
                FROM threat_indicators
                WHERE indicator_type = ? AND indicator_value = ?
                """,
                (ind_type, ind_val),
            ).fetchone()
            if row:
                matches.append({
                    "type": row["indicator_type"],
                    "value": row["indicator_value"] if row["indicator_type"] != "text_hash" else "Exact text template match",
                    "report_count": int(row["report_count"]),
                    "last_seen": row["last_seen"],
                    "category": row["latest_category"],
                })

    total_reports = sum(m["report_count"] for m in matches)
    return {
        "matched": len(matches) > 0,
        "total_reports": total_reports,
        "matches": matches,
    }


def list_threats(limit: int = 30, query: str = "") -> dict[str, Any]:
    """Return recent threat reports and top recurring indicators."""
    init_db()
    safe_limit = max(1, min(int(limit), 100))
    q = (query or "").strip().lower()

    with _connect() as conn:
        if q:
            like = f"%{q}%"
            report_rows = conn.execute(
                """
                SELECT id, created_at, source_type, title, company, scam_category,
                       risk_level, fraud_probability, domains_json, emails_json, notes
                FROM threat_reports
                WHERE LOWER(title) LIKE ? OR LOWER(company) LIKE ?
                   OR LOWER(domains_json) LIKE ? OR LOWER(emails_json) LIKE ?
                   OR LOWER(scam_category) LIKE ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (like, like, like, like, like, safe_limit),
            ).fetchall()
        else:
            report_rows = conn.execute(
                """
                SELECT id, created_at, source_type, title, company, scam_category,
                       risk_level, fraud_probability, domains_json, emails_json, notes
                FROM threat_reports
                ORDER BY id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()

        top_indicators = conn.execute(
            """
            SELECT indicator_type, indicator_value, report_count, last_seen, latest_category
            FROM threat_indicators
            WHERE indicator_type != 'text_hash'
            ORDER BY report_count DESC, last_seen DESC
            LIMIT 15
            """
        ).fetchall()

        total_count = conn.execute("SELECT COUNT(*) FROM threat_reports").fetchone()[0]

    reports = [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "source_type": r["source_type"],
            "title": r["title"],
            "company": r["company"],
            "scam_category": r["scam_category"],
            "risk_level": r["risk_level"],
            "fraud_probability": r["fraud_probability"],
            "domains": json.loads(r["domains_json"]),
            "emails": json.loads(r["emails_json"]),
            "notes": r["notes"],
        }
        for r in report_rows
    ]

    indicators = [
        {
            "type": ind["indicator_type"],
            "value": ind["indicator_value"],
            "report_count": int(ind["report_count"]),
            "last_seen": ind["last_seen"],
            "category": ind["latest_category"],
        }
        for ind in top_indicators
    ]

    return {
        "total_reports": int(total_count),
        "reports": reports,
        "top_indicators": indicators,
    }
