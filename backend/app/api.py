import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import ALLOWED_ORIGINS
from .model_service import analyzer
from .osint import run_osint_checks
from .outreach_analyzer import analyze_outreach
from .schemas import JobPayload, OsintCheckPayload, OutreachPayload, ThreatReportPayload
from .threat_ledger import list_threats, match_threat, report_threat

logger = logging.getLogger(__name__)

app = FastAPI(title="Recruitment Fraud Analyzer", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"chrome-extension://[a-z0-9]{32}",
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "Recruitment Fraud Analyzer"}


@app.get("/api/model-info")
def model_info():
    return analyzer.get_model_info()


@app.get("/api/research-results")
def research_results():
    return analyzer.get_research_results()


@app.post("/api/analyze")
def analyze_job(payload: JobPayload):
    try:
        return analyzer.predict(payload.model_dump())
    except ValueError as error:
        logger.warning("Validation error in /api/analyze: %s", error)
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception:
        logger.exception("Unexpected error occurred while analyzing job posting")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while analyzing the job posting.",
        )


@app.post("/api/osint/check")
def check_osint(payload: OsintCheckPayload):
    try:
        return run_osint_checks(
            website=payload.website,
            application_url=payload.application_url,
            email=payload.email,
            company=payload.company,
            text=payload.text,
            live=payload.live,
        )
    except Exception:
        logger.exception("Unexpected error occurred during OSINT check")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while running domain and URL intelligence checks.",
        )


@app.post("/api/analyze-outreach")
def analyze_outreach_endpoint(payload: OutreachPayload):
    try:
        result = analyze_outreach(payload.model_dump(), analyzer=analyzer)
        threat_match = match_threat(
            email=payload.sender_email,
            title=payload.subject,
            text=payload.message,
        )
        result["threat_match"] = threat_match
        if threat_match.get("matched"):
            result["fraud_indicators"].append(
                f"Matched Known Scam Campaign ({threat_match.get('total_reports', 1)} prior report(s) in Threat Ledger)."
            )
        return result
    except ValueError as error:
        logger.warning("Validation error in /api/analyze-outreach: %s", error)
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception:
        logger.exception("Unexpected error occurred while analyzing outreach message")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while analyzing the outreach message.",
        )


@app.post("/api/threats/report")
def report_threat_endpoint(payload: ThreatReportPayload):
    try:
        return report_threat(payload.model_dump())
    except Exception:
        logger.exception("Unexpected error occurred while saving threat report")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while saving the threat report.",
        )


@app.get("/api/threats")
def list_threats_endpoint(limit: int = 30, q: str = ""):
    try:
        return list_threats(limit=limit, query=q)
    except Exception:
        logger.exception("Unexpected error occurred while listing threats")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while loading the threat ledger.",
        )
