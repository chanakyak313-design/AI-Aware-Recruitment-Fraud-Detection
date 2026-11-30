from typing import Any

from pydantic import BaseModel, Field, model_validator


class ComparisonSource(BaseModel):
    platform: str = Field(default="Other source", max_length=100)
    title: str = Field(default="", max_length=500)
    company: str = Field(default="", max_length=500)
    location: str = Field(default="", max_length=500)
    salary: str = Field(default="", max_length=500)
    url: str = Field(default="", max_length=2000)


class JobPayload(BaseModel):
    title: str = Field(default="", max_length=500)
    company: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=20000)
    salary: str = Field(default="", max_length=500)
    location: str = Field(default="", max_length=500)
    email: str = Field(default="", max_length=500)
    website: str = Field(default="", max_length=2000)
    application_url: str = Field(default="", max_length=2000)
    employment_type: str = Field(default="", max_length=500)
    experience: str = Field(default="", max_length=500)
    requirements: str = Field(default="", max_length=10000)
    benefits: str = Field(default="", max_length=10000)
    comparison_sources: list[ComparisonSource] = Field(default_factory=list, max_length=5)
    enable_live_osint: bool = Field(default=False)

    @model_validator(mode="after")
    def validate_content_presence(self) -> "JobPayload":
        if not self.title.strip() and not self.description.strip():
            raise ValueError(
                "At least one of 'title' or 'description' must be provided."
            )
        return self


class OsintCheckPayload(BaseModel):
    website: str = Field(default="", max_length=2000)
    application_url: str = Field(default="", max_length=2000)
    email: str = Field(default="", max_length=500)
    company: str = Field(default="", max_length=500)
    text: str = Field(default="", max_length=20000)
    live: bool = Field(default=True)


class OutreachPayload(BaseModel):
    sender_email: str = Field(default="", max_length=500)
    sender_name: str = Field(default="", max_length=300)
    subject: str = Field(default="", max_length=500)
    channel: str = Field(default="email", max_length=50)
    message: str = Field(default="", max_length=20000)
    claimed_company: str = Field(default="", max_length=500)
    urls: list[str] = Field(default_factory=list, max_length=10)
    enable_live_osint: bool = Field(default=False)

    @model_validator(mode="after")
    def validate_message_presence(self) -> "OutreachPayload":
        if not self.message.strip() and not self.subject.strip():
            raise ValueError(
                "At least one of 'message' or 'subject' must be provided."
            )
        return self


class ThreatReportPayload(BaseModel):
    source_type: str = Field(default="job_posting", max_length=50)
    title: str = Field(default="", max_length=300)
    company: str = Field(default="", max_length=300)
    scam_category: str = Field(default="suspicious_posting", max_length=120)
    risk_level: str = Field(default="HIGH", max_length=32)
    fraud_probability: float = Field(default=0.0, ge=0.0, le=1.0)
    website: str = Field(default="", max_length=2000)
    application_url: str = Field(default="", max_length=2000)
    email: str = Field(default="", max_length=500)
    text: str = Field(default="", max_length=20000)
    notes: str = Field(default="", max_length=1000)


class AnalysisResponse(BaseModel):
    fraud_probability: float
    ai_generation_probability: float | None
    risk_level: str
    fraud_indicators: list[str]
    ai_indicators: list[str]
    explanation: dict[str, Any]
