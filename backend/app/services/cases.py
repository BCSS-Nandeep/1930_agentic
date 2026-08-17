from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.orm import (
    AIDecision,
    Call,
    Case,
    CaseCounter,
    CaseEvent,
    CaseStatus,
    Evidence,
    FraudType,
    Incident,
    Priority,
    Suspect,
    Transcript,
    Transaction,
    Victim,
)
from app.services.llm import generate_case_summary
from app.services.priority import calculate_priority


async def next_case_number(db: AsyncSession) -> str:
    year = datetime.now(timezone.utc).year
    result = await db.execute(select(CaseCounter).where(CaseCounter.year == year))
    counter = result.scalar_one_or_none()
    if counter is None:
        counter = CaseCounter(year=year, last_value=0)
        db.add(counter)
        await db.flush()
    counter.last_value += 1
    return f"CYB-POC-{year}-{counter.last_value:06d}"


def _summary(payload: dict, case_number: str) -> str:
    amount = payload.get("amount")
    amt = f"₹{amount:,.0f}" if isinstance(amount, (int, float)) else "an unspecified amount"
    return (
        f"Preliminary AI summary (not an official finding). Case {case_number}: "
        f"reported {payload.get('fraud_type', 'OTHER')} involving {amt}. "
        f"Bank/app: {payload.get('bank') or 'not provided'}. "
        f"Time: {payload.get('transaction_time') or 'not provided'}. "
        f"UTR/Txn: {payload.get('utr') or payload.get('transaction_id') or 'not provided'}. "
        f"How it happened: {payload.get('how_happened') or payload.get('description') or 'see transcript'}. "
        f"Recovery of funds is not confirmed by this system."
    )


async def create_case_from_call(db: AsyncSession, payload: dict) -> Case:
    case_number = await next_case_number(db)
    fraud = FraudType(payload.get("fraud_type") or "OTHER")
    amount = payload.get("amount")
    prio, reason, conf = calculate_priority(
        amount=float(amount) if amount is not None else None,
        transaction_time=payload.get("transaction_time") or "",
        transaction_count=max(1, int(payload.get("transaction_count") or 1)),
        financial_loss=bool(payload.get("financial_loss", True if amount else False)),
        active_compromise=bool(payload.get("active_compromise", False)),
    )
    case = Case(
        case_number=case_number,
        status=CaseStatus.PENDING_REVIEW,
        fraud_type=fraud,
        priority=prio,
        priority_reason=reason + " AI priority is a recommendation only.",
        priority_confidence=conf,
        ai_summary=await asyncio.to_thread(generate_case_summary, payload, case_number),
    )
    db.add(case)
    await db.flush()

    db.add(
        Victim(
            case_id=case.id,
            name=payload.get("name") or "",
            phone=payload.get("phone") or "",
            email=payload.get("email") or "",
            location=payload.get("location") or "",
            preferred_language=payload.get("language") or "en",
        )
    )
    db.add(
        Incident(
            case_id=case.id,
            incident_date=payload.get("incident_date") or "",
            incident_time=payload.get("transaction_time") or "",
            description=payload.get("description") or payload.get("how_happened") or "",
            channel=payload.get("channel") or payload.get("payment_method") or "",
            how_happened=payload.get("how_happened") or "",
        )
    )
    if amount or payload.get("utr") or payload.get("upi_id") or payload.get("bank"):
        db.add(
            Transaction(
                case_id=case.id,
                transaction_id=payload.get("transaction_id") or "",
                utr=payload.get("utr") or "",
                amount=float(amount) if amount is not None else None,
                transaction_time=payload.get("transaction_time") or "",
                bank=payload.get("bank") or "",
                payment_method=payload.get("payment_method") or ("UPI" if fraud == FraudType.UPI_FRAUD else ""),
                upi_id=payload.get("upi_id") or "",
                merchant=payload.get("merchant") or "",
                beneficiary_details=payload.get("beneficiary_details") or "",
                card_type=payload.get("card_type") or "",
                card_in_possession=payload.get("card_in_possession") or "",
            )
        )
    if any(payload.get(k) for k in ("suspect_name", "suspect_phone", "website", "suspect_upi")):
        db.add(
            Suspect(
                case_id=case.id,
                name=payload.get("suspect_name") or "",
                phone=payload.get("suspect_phone") or "",
                upi_id=payload.get("suspect_upi") or "",
                website=payload.get("website") or "",
                other_identifiers=payload.get("other_identifiers") or "",
            )
        )
    db.add(
        CaseEvent(
            case_id=case.id,
            event_type="CASE_CREATED",
            actor="voice-agent",
            description=f"Case {case_number} created from call {payload.get('call_id')}.",
        )
    )
    db.add(
        AIDecision(
            case_id=case.id,
            call_id=payload.get("call_id") or "",
            agent_node="CREATE_CASE",
            output=case.ai_summary,
            model=payload.get("model") or "heuristic+optional-llm",
            confidence=conf,
            tool_called="create_grievance",
            result=case_number,
        )
    )
    db.add(
        AIDecision(
            case_id=case.id,
            call_id=payload.get("call_id") or "",
            agent_node="CALCULATE_PRIORITY",
            output=prio.value,
            confidence=conf,
            tool_called="calculate_priority",
            result=reason,
        )
    )
    await db.flush()
    return case


async def get_case(db: AsyncSession, case_id: str) -> Case | None:
    q = (
        select(Case)
        .where((Case.id == case_id) | (Case.case_number == case_id))
        .options(
            selectinload(Case.victim),
            selectinload(Case.incident),
            selectinload(Case.transactions),
            selectinload(Case.suspects),
            selectinload(Case.calls).selectinload(Call.transcripts),
            selectinload(Case.evidence),
            selectinload(Case.events),
            selectinload(Case.ai_decisions),
        )
    )
    return (await db.execute(q)).scalar_one_or_none()
