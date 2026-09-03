"""Pydantic grievance schema. Missing values are None — never invented."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class FraudType(str, Enum):
    UPI_FRAUD = "UPI_FRAUD"
    BANK_TRANSFER = "BANK_TRANSFER"
    CARD_FRAUD = "CARD_FRAUD"
    INTERNET_BANKING = "INTERNET_BANKING"
    PHISHING = "PHISHING"
    OTP_SCAM = "OTP_SCAM"
    KYC_SCAM = "KYC_SCAM"
    INVESTMENT_SCAM = "INVESTMENT_SCAM"
    LOAN_SCAM = "LOAN_SCAM"
    JOB_SCAM = "JOB_SCAM"
    SHOPPING_FRAUD = "SHOPPING_FRAUD"
    SOCIAL_MEDIA_FRAUD = "SOCIAL_MEDIA_FRAUD"
    IMPERSONATION = "IMPERSONATION"
    REMOTE_ACCESS = "REMOTE_ACCESS"
    DIGITAL_ARREST = "DIGITAL_ARREST"
    SEXTORTION = "SEXTORTION"
    WALLET_FRAUD = "WALLET_FRAUD"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class CompletionStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    COMPLETED = "completed"
    ABORTED = "aborted"
    CALLER_ENDED = "caller_ended"


class Victim(BaseModel):
    name: str | None = None
    phone: str | None = None
    preferred_language: str | None = None


class Incident(BaseModel):
    fraud_category: FraudType = FraudType.UNKNOWN
    date: str | None = None  # when the money actually left / the fraud happened
    discovered_date: str | None = None  # when the victim noticed or was informed
    time: str | None = None
    # Clean structured description, generated from confirmed facts at filing time.
    description: str | None = None
    # The caller's own words, de-duplicated — never a concatenation of every fragment.
    victim_statement: str | None = None
    how_contacted: str | None = None
    affected_person: str | None = None
    date_approximate: bool = False
    discovered_date_approximate: bool = False
    time_approximate: bool = False


class FinancialLoss(BaseModel):
    occurred: bool | None = None
    amount: float | None = None  # canonical TOTAL loss
    amount_per_transaction: float | None = None
    transaction_count: int | None = None
    total_amount: float | None = None  # mirrors amount when computed
    # Heterogeneous debits: [{amount, count}, ...] — total = Σ amount×count
    debit_legs: list[dict[str, Any]] = Field(default_factory=list)
    amount_min: float | None = None
    amount_max: float | None = None
    approximate: bool = False
    currency: str = "INR"
    amount_confirmed: bool = False


class TransactionInfo(BaseModel):
    method: str | None = None
    utr: str | None = None
    transaction_id: str | None = None
    upi_id: str | None = None
    bank: str | None = None
    wallet: str | None = None
    merchant: str | None = None
    beneficiary_details: str | None = None
    payment_platform: str | None = None
    utr_unknown: bool = False
    utr_available: bool = False


class Suspect(BaseModel):
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    upi_id: str | None = None
    website: str | None = None
    claimed_organization: str | None = None
    other_identifiers: str | None = None


class Evidence(BaseModel):
    urls: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class Correction(BaseModel):
    field: str
    previous: Any = None
    new: Any = None
    reason: str = "caller_correction"
    timestamp: str = ""


class Grievance(BaseModel):
    call_id: UUID = Field(default_factory=uuid4)
    language: str = "hi"
    victim: Victim = Field(default_factory=Victim)
    incident: Incident = Field(default_factory=Incident)
    financial_loss: FinancialLoss = Field(default_factory=FinancialLoss)
    transaction: TransactionInfo = Field(default_factory=TransactionInfo)
    suspect: Suspect = Field(default_factory=Suspect)
    evidence: Evidence = Field(default_factory=Evidence)
    additional_information: list[str] = Field(default_factory=list)
    ai_summary: str | None = None
    priority_recommendation: str | None = None
    priority_reason: str | None = None
    confirmed: bool = False
    completion_status: CompletionStatus = CompletionStatus.IN_PROGRESS
    call_started_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    corrections: list[Correction] = Field(default_factory=list)
    ticket_id: str | None = None  # assigned once on confirmed file; never regenerated

    def dump_public(self) -> dict[str, Any]:
        """Final JSON: nulls for missing scalars; empty objects stay objects."""
        return {
            "call_id": str(self.call_id),
            "ticket_id": self.ticket_id,
            "language": self.language,
            "fraud_category": self.incident.fraud_category.value
            if self.incident.fraud_category != FraudType.UNKNOWN
            else None,
            "victim": {
                "name": self.victim.name,
                "phone": self.victim.phone,
                "preferred_language": self.victim.preferred_language,
            },
            "incident": {
                "date": self.incident.date,
                "discovered_date": self.incident.discovered_date,
                "time": self.incident.time,
                "description": self.incident.description,
                "victim_statement": self.incident.victim_statement,
                "how_contacted": self.incident.how_contacted,
                "affected_person": self.incident.affected_person,
            },
            "financial_loss": {
                "occurred": self.financial_loss.occurred,
                "amount": self.financial_loss.amount,
                "amount_per_transaction": self.financial_loss.amount_per_transaction,
                "transaction_count": self.financial_loss.transaction_count,
                "total_amount": self.financial_loss.total_amount or self.financial_loss.amount,
                "debit_legs": self.financial_loss.debit_legs or None,
                "amount_min": self.financial_loss.amount_min,
                "amount_max": self.financial_loss.amount_max,
                "approximate": self.financial_loss.approximate,
                "currency": self.financial_loss.currency,
                "amount_confirmed": self.financial_loss.amount_confirmed or None,
            },
            "transaction": {
                "method": self.transaction.method,
                "bank": self.transaction.bank,
                "wallet": self.transaction.wallet,
                "payment_platform": self.transaction.payment_platform,
                "utr": self.transaction.utr,
                "transaction_id": self.transaction.transaction_id,
                "upi_id": self.transaction.upi_id,
                "merchant": self.transaction.merchant,
                "beneficiary_details": self.transaction.beneficiary_details,
                "utr_unknown": self.transaction.utr_unknown or None,
                "utr_available": True if self.transaction.utr_available else None,
            },
            "suspect": {
                "name": self.suspect.name,
                "phone": self.suspect.phone,
                "email": self.suspect.email,
                "upi_id": self.suspect.upi_id,
                "website": self.suspect.website,
                "claimed_organization": self.suspect.claimed_organization,
                "other_identifiers": self.suspect.other_identifiers,
            },
            "evidence": self.evidence.model_dump(),
            "additional_information": self.additional_information,
            "ai_summary": self.ai_summary,
            "priority_recommendation": self.priority_recommendation,
            "priority_reason": self.priority_reason,
            "confirmed": self.confirmed,
            "completion_status": self.completion_status.value,
            "corrections": [c.model_dump() for c in self.corrections],
        }
