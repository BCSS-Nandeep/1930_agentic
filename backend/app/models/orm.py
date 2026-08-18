"""SQLAlchemy models. Restored — was gitignored by a too-broad `models/` rule."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, enum.Enum):
    AUDITOR = "AUDITOR"
    CALL_CENTER_OPERATOR = "CALL_CENTER_OPERATOR"
    INVESTIGATING_OFFICER = "INVESTIGATING_OFFICER"
    SUPERVISOR = "SUPERVISOR"
    POLICE_ADMIN = "POLICE_ADMIN"
    SUPER_ADMIN = "SUPER_ADMIN"


class FraudType(str, enum.Enum):
    UPI_FRAUD = "UPI_FRAUD"
    CARD_FRAUD = "CARD_FRAUD"
    PHISHING = "PHISHING"
    INVESTMENT_SCAM = "INVESTMENT_SCAM"
    OTHER = "OTHER"


class Priority(str, enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class CaseStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    full_name: Mapped[str] = mapped_column(String(128), default="")
    role: Mapped[Role] = mapped_column(Enum(Role), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    status: Mapped[CaseStatus] = mapped_column(Enum(CaseStatus), default=CaseStatus.PENDING_REVIEW)
    fraud_type: Mapped[FraudType] = mapped_column(Enum(FraudType), default=FraudType.OTHER)
    priority: Mapped[Priority] = mapped_column(Enum(Priority), default=Priority.MEDIUM)
    priority_reason: Mapped[str] = mapped_column(Text, default="")
    priority_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    ai_summary: Mapped[str] = mapped_column(Text, default="")
    assigned_officer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    victim: Mapped["Victim | None"] = relationship(back_populates="case", uselist=False)
    incident: Mapped["Incident | None"] = relationship(back_populates="case", uselist=False)
    transactions: Mapped[list["Transaction"]] = relationship(back_populates="case")
    suspects: Mapped[list["Suspect"]] = relationship(back_populates="case")
    calls: Mapped[list["Call"]] = relationship(back_populates="case")
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="case")
    events: Mapped[list["CaseEvent"]] = relationship(back_populates="case")
    ai_decisions: Mapped[list["AIDecision"]] = relationship(back_populates="case")


class Victim(Base):
    __tablename__ = "victims"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    email: Mapped[str] = mapped_column(String(128), default="")
    location: Mapped[str] = mapped_column(String(128), default="")
    preferred_language: Mapped[str] = mapped_column(String(16), default="en")
    case: Mapped[Case] = relationship(back_populates="victim")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), nullable=False)
    incident_date: Mapped[str] = mapped_column(String(64), default="")
    incident_time: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    channel: Mapped[str] = mapped_column(String(128), default="")
    how_happened: Mapped[str] = mapped_column(Text, default="")
    case: Mapped[Case] = relationship(back_populates="incident")


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), nullable=False)
    transaction_id: Mapped[str] = mapped_column(String(64), default="")
    utr: Mapped[str] = mapped_column(String(64), default="")
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    transaction_time: Mapped[str] = mapped_column(String(64), default="")
    bank: Mapped[str] = mapped_column(String(64), default="")
    payment_method: Mapped[str] = mapped_column(String(64), default="")
    upi_id: Mapped[str] = mapped_column(String(64), default="")
    merchant: Mapped[str] = mapped_column(String(128), default="")
    beneficiary_details: Mapped[str] = mapped_column(Text, default="")
    card_type: Mapped[str] = mapped_column(String(32), default="")
    card_in_possession: Mapped[str] = mapped_column(String(16), default="")
    source: Mapped[str] = mapped_column(String(32), default="victim")
    confidence: Mapped[float] = mapped_column(Float, default=0.7)
    case: Mapped[Case] = relationship(back_populates="transactions")


class Suspect(Base):
    __tablename__ = "suspects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    email: Mapped[str] = mapped_column(String(128), default="")
    upi_id: Mapped[str] = mapped_column(String(64), default="")
    website: Mapped[str] = mapped_column(String(256), default="")
    other_identifiers: Mapped[str] = mapped_column(Text, default="")
    case: Mapped[Case] = relationship(back_populates="suspects")


class Call(Base):
    __tablename__ = "calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    call_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id"), nullable=True)
    caller_phone: Mapped[str] = mapped_column(String(32), default="")
    language: Mapped[str] = mapped_column(String(16), default="")
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="IN_PROGRESS")
    recording_reference: Mapped[str] = mapped_column(String(256), default="")
    recording_sha256: Mapped[str] = mapped_column(String(64), default="")
    case: Mapped[Case | None] = relationship(back_populates="calls")
    transcripts: Mapped[list["Transcript"]] = relationship(back_populates="call")


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    call_id: Mapped[str] = mapped_column(ForeignKey("calls.id"), nullable=False)
    speaker: Mapped[str] = mapped_column(String(16), default="caller")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    original_text: Mapped[str] = mapped_column(Text, default="")
    translated_text: Mapped[str] = mapped_column(Text, default="")
    original_language: Mapped[str] = mapped_column(String(16), default="")
    sanitized: Mapped[bool] = mapped_column(Boolean, default=False)
    call: Mapped[Call] = relationship(back_populates="transcripts")


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(32), default="upload")
    storage_reference: Mapped[str] = mapped_column(String(512), default="")
    file_hash: Mapped[str] = mapped_column(String(64), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    mime_type: Mapped[str] = mapped_column(String(64), default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    ocr_reference: Mapped[str] = mapped_column(String(256), default="")
    case: Mapped[Case] = relationship(back_populates="evidence")


class CaseEvent(Base):
    __tablename__ = "case_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), default="")
    actor: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    case: Mapped[Case] = relationship(back_populates="events")


class AIDecision(Base):
    __tablename__ = "ai_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id"), nullable=True)
    call_id: Mapped[str] = mapped_column(String(64), default="")
    agent_node: Mapped[str] = mapped_column(String(64), default="")
    input_reference: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(64), default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    tool_called: Mapped[str] = mapped_column(String(128), default="")
    result: Mapped[str] = mapped_column(Text, default="")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    case: Mapped[Case | None] = relationship(back_populates="ai_decisions")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), default="")
    action: Mapped[str] = mapped_column(String(64), default="")
    resource: Mapped[str] = mapped_column(String(64), default="")
    resource_id: Mapped[str] = mapped_column(String(64), default="")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)


class CaseCounter(Base):
    __tablename__ = "case_counters"

    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer, default=0)
