from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str


class CallStartIn(BaseModel):
    call_id: str = Field(min_length=4, max_length=64)
    caller_phone: str = Field(default="", max_length=32)
    language: str = Field(default="", max_length=16)


class CaseCreateIn(BaseModel):
    call_id: str = Field(min_length=4, max_length=64)
    fraud_type: str = "OTHER"
    language: str = "en"
    name: str = ""
    phone: str = ""
    amount: float | None = None
    transaction_time: str = ""
    bank: str = ""
    utr: str = ""
    transaction_id: str = ""
    upi_id: str = ""
    how_happened: str = ""
    description: str = ""
    merchant: str = ""
    channel: str = ""
    card_type: str = ""
    card_in_possession: str = ""
    suspect_name: str = ""
    suspect_phone: str = ""
    website: str = ""
    financial_loss: bool = True
    transaction_count: int = 1
    model: str = ""
    transcripts: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("fraud_type")
    @classmethod
    def fraud_ok(cls, v: str) -> str:
        allowed = {"UPI_FRAUD", "CARD_FRAUD", "PHISHING", "INVESTMENT_SCAM", "OTHER"}
        if v not in allowed:
            raise ValueError("invalid fraud_type")
        return v


class CasePatchIn(BaseModel):
    status: Literal["DRAFT", "PENDING_REVIEW", "ASSIGNED", "IN_PROGRESS", "COMPLETED", "REJECTED"] | None = None
    priority: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"] | None = None
    assigned_officer_id: str | None = None


class AgentTurnIn(BaseModel):
    call_id: str = Field(min_length=4, max_length=64)
    text: str = Field(default="", max_length=4000)
    state: dict[str, Any] | None = None
    caller_phone: str = Field(default="", max_length=32)
