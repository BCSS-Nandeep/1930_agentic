from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import write_audit
from app.auth.security import can_mutate, get_current_user
from app.database.session import get_db
from app.models.orm import (
    AuditLog,
    Call,
    Case,
    CaseEvent,
    CaseStatus,
    Evidence,
    Priority,
    Role,
    Transcript,
    User,
)
from app.schemas.api import CaseCreateIn, CasePatchIn
from app.services.cases import create_case_from_call, get_case
from app.services.events import publish
from app.storage.object_store import ObjectStore

router = APIRouter(prefix="/api", tags=["cases"])
store = ObjectStore()

ALLOWED_MIME = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "application/pdf",
    "text/plain",
    "audio/wav",
    "audio/webm",
    "audio/mpeg",
}
MAX_UPLOAD = 15 * 1024 * 1024


def _case_out(case: Case) -> dict:
    amount = case.transactions[0].amount if case.transactions else None
    return {
        "id": case.id,
        "case_number": case.case_number,
        "status": case.status.value,
        "fraud_type": case.fraud_type.value,
        "priority": case.priority.value,
        "priority_reason": case.priority_reason,
        "priority_confidence": case.priority_confidence,
        "ai_summary": case.ai_summary,
        "assigned_officer_id": case.assigned_officer_id,
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "updated_at": case.updated_at.isoformat() if case.updated_at else None,
        "amount": amount,
        "victim": None
        if not case.victim
        else {
            "name": case.victim.name,
            "phone": case.victim.phone,
            "email": case.victim.email,
            "location": case.victim.location,
            "preferred_language": case.victim.preferred_language,
        },
        "incident": None
        if not case.incident
        else {
            "incident_date": case.incident.incident_date,
            "incident_time": case.incident.incident_time,
            "description": case.incident.description,
            "channel": case.incident.channel,
            "how_happened": case.incident.how_happened,
        },
        "transactions": [
            {
                "transaction_id": t.transaction_id,
                "utr": t.utr,
                "amount": t.amount,
                "currency": t.currency,
                "transaction_time": t.transaction_time,
                "bank": t.bank,
                "payment_method": t.payment_method,
                "upi_id": t.upi_id,
                "merchant": t.merchant,
                "beneficiary_details": t.beneficiary_details,
                "source": t.source,
                "confidence": t.confidence,
            }
            for t in case.transactions
        ],
        "suspects": [
            {
                "name": s.name,
                "phone": s.phone,
                "email": s.email,
                "upi_id": s.upi_id,
                "website": s.website,
                "other_identifiers": s.other_identifiers,
            }
            for s in case.suspects
        ],
        "calls": [
            {
                "id": c.id,
                "call_id": c.call_id,
                "start_time": c.start_time.isoformat() if c.start_time else None,
                "end_time": c.end_time.isoformat() if c.end_time else None,
                "duration_seconds": c.duration_seconds,
                "language": c.language,
                "recording_reference": c.recording_reference,
                "recording_sha256": c.recording_sha256,
            }
            for c in case.calls
        ],
        "transcripts": [
            {
                "speaker": t.speaker,
                "timestamp": t.timestamp.isoformat() if t.timestamp else None,
                "original_text": t.original_text,
                "translated_text": t.translated_text,
                "original_language": t.original_language,
            }
            for c in case.calls
            for t in c.transcripts
        ],
        "evidence": [
            {
                "id": e.id,
                "type": e.type,
                "storage_reference": e.storage_reference,
                "file_hash": e.file_hash,
                "file_size": e.file_size,
                "mime_type": e.mime_type,
                "uploaded_at": e.uploaded_at.isoformat() if e.uploaded_at else None,
                "ocr_reference": e.ocr_reference or None,
            }
            for e in case.evidence
        ],
        "events": [
            {
                "event_type": ev.event_type,
                "actor": ev.actor,
                "description": ev.description,
                "timestamp": ev.timestamp.isoformat() if ev.timestamp else None,
            }
            for ev in case.events
        ],
        "ai_decisions": [
            {
                "agent_node": d.agent_node,
                "output": d.output,
                "model": d.model,
                "confidence": d.confidence,
                "tool_called": d.tool_called,
                "result": d.result,
                "timestamp": d.timestamp.isoformat() if d.timestamp else None,
            }
            for d in case.ai_decisions
        ],
    }


@router.get("/overview")
async def overview(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    total_cases = (await db.execute(select(func.count()).select_from(Case))).scalar() or 0
    total_calls = (await db.execute(select(func.count()).select_from(Call))).scalar() or 0
    critical = (await db.execute(select(func.count()).select_from(Case).where(Case.priority == Priority.CRITICAL))).scalar() or 0
    high = (await db.execute(select(func.count()).select_from(Case).where(Case.priority == Priority.HIGH))).scalar() or 0
    pending = (await db.execute(select(func.count()).select_from(Case).where(Case.status == CaseStatus.PENDING_REVIEW))).scalar() or 0
    completed = (await db.execute(select(func.count()).select_from(Case).where(Case.status == CaseStatus.COMPLETED))).scalar() or 0
    return {
        "total_calls": total_calls,
        "total_cases": total_cases,
        "critical_cases": critical,
        "high_priority": high,
        "pending_review": pending,
        "completed": completed,
    }


@router.get("/cases")
async def list_cases(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: str | None = None,
    priority: str | None = None,
):
    q = select(Case).options(selectinload(Case.transactions), selectinload(Case.victim)).order_by(Case.created_at.desc())
    if user.role == Role.INVESTIGATING_OFFICER:
        q = q.where((Case.assigned_officer_id == user.id) | (Case.assigned_officer_id.is_(None)))
    if status:
        q = q.where(Case.status == CaseStatus(status))
    if priority:
        q = q.where(Case.priority == Priority(priority))
    rows = (await db.execute(q.offset(offset).limit(limit))).scalars().all()
    return [
        {
            "id": c.id,
            "case_number": c.case_number,
            "fraud_type": c.fraud_type.value,
            "amount": c.transactions[0].amount if c.transactions else None,
            "priority": c.priority.value,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "status": c.status.value,
            "assigned_officer_id": c.assigned_officer_id,
            "victim_name": c.victim.name if c.victim else "",
        }
        for c in rows
    ]


@router.post("/cases")
async def create_case(body: CaseCreateIn, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not can_mutate(user) and user.id != "service":
        raise HTTPException(status_code=403, detail="Not allowed")
    case = await create_case_from_call(db, body.model_dump())
    call = (await db.execute(select(Call).where(Call.call_id == body.call_id))).scalar_one_or_none()
    if call:
        call.case_id = case.id
        call.end_time = datetime.now(timezone.utc)
        call.status = "COMPLETED"
        if call.start_time:
            start = call.start_time
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            call.duration_seconds = int((call.end_time - start).total_seconds())
        call.language = body.language
        for item in body.transcripts:
            db.add(
                Transcript(
                    call_id=call.id,
                    speaker=item.get("speaker", "caller"),
                    original_text=item.get("original_text") or item.get("text") or "",
                    translated_text=item.get("translated_text") or "",
                    original_language=item.get("original_language") or body.language,
                    sanitized=bool(item.get("sanitized")),
                )
            )
    else:
        call = Call(case_id=case.id, call_id=body.call_id, language=body.language, caller_phone=body.phone, status="COMPLETED")
        db.add(call)
        await db.flush()
        for item in body.transcripts:
            db.add(
                Transcript(
                    call_id=call.id,
                    speaker=item.get("speaker", "caller"),
                    original_text=item.get("original_text") or item.get("text") or "",
                    translated_text=item.get("translated_text") or "",
                    original_language=item.get("original_language") or body.language,
                )
            )
    await write_audit(db, user, "CREATE_CASE", "case", case.id, request.client.host if request.client else "")
    await db.commit()
    loaded = await get_case(db, case.id)
    await publish({"type": "case.created", "case_number": loaded.case_number, "id": loaded.id})
    return _case_out(loaded)


@router.get("/cases/{case_id}")
async def case_detail(case_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    case = await get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    if user.role == Role.INVESTIGATING_OFFICER and case.assigned_officer_id not in {None, user.id}:
        raise HTTPException(status_code=403, detail="Not authorized for this case")
    return _case_out(case)


@router.patch("/cases/{case_id}")
async def patch_case(case_id: str, body: CasePatchIn, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not can_mutate(user):
        raise HTTPException(status_code=403, detail="Read-only role")
    case = await get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    changes = []
    if body.status:
        case.status = CaseStatus(body.status)
        changes.append(f"status={body.status}")
    if body.priority:
        case.priority = Priority(body.priority)
        changes.append(f"priority={body.priority}")
    if body.assigned_officer_id is not None:
        case.assigned_officer_id = body.assigned_officer_id
        changes.append("assignment updated")
    db.add(CaseEvent(case_id=case.id, event_type="CASE_UPDATED", actor=user.username, description="; ".join(changes)))
    await write_audit(db, user, "UPDATE_CASE", "case", case.id, request.client.host if request.client else "", {"changes": changes})
    await db.commit()
    loaded = await get_case(db, case.id)
    await publish({"type": "case.updated", "case_number": loaded.case_number, "id": loaded.id})
    return _case_out(loaded)


@router.get("/cases/{case_id}/transcript")
async def case_transcript(case_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    case = await get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return _case_out(case)["transcripts"]


@router.get("/cases/{case_id}/evidence")
async def case_evidence(case_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    case = await get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return _case_out(case)["evidence"]


@router.get("/cases/{case_id}/events")
async def case_events(case_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    case = await get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return _case_out(case)["events"]


@router.post("/cases/{case_id}/evidence")
async def upload_evidence(case_id: str, file: UploadFile, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not can_mutate(user) and user.id != "service":
        raise HTTPException(status_code=403, detail="Not allowed")
    case = await get_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="File too large")
    mime = file.content_type or "application/octet-stream"
    if mime not in ALLOWED_MIME:
        raise HTTPException(status_code=400, detail="MIME type not allowed")
    meta = store.put(f"evidence/{case.id}/{file.filename}", data, mime)
    ev = Evidence(
        case_id=case.id,
        type="upload",
        storage_reference=meta["storage_reference"],
        file_hash=meta["file_hash"],
        file_size=meta["file_size"],
        mime_type=mime,
        ocr_reference="",  # OCR: NOT IMPLEMENTED until PaddleOCR models are installed
    )
    db.add(ev)
    db.add(CaseEvent(case_id=case.id, event_type="EVIDENCE_UPLOADED", actor=user.username, description=f"{file.filename} sha256={meta['file_hash']}"))
    await write_audit(db, user, "UPLOAD_EVIDENCE", "evidence", case.id, request.client.host if request.client else "")
    await db.commit()
    return {"id": ev.id, **meta, "ocr": "NOT IMPLEMENTED"}


@router.get("/calls")
async def list_calls(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Call).order_by(Call.start_time.desc()))).scalars().all()
    return [
        {
            "id": c.id,
            "call_id": c.call_id,
            "case_id": c.case_id,
            "start_time": c.start_time.isoformat() if c.start_time else None,
            "duration_seconds": c.duration_seconds,
            "language": c.language,
            "status": c.status,
            "caller_phone": c.caller_phone,
        }
        for c in rows
    ]


@router.get("/audit")
async def list_audit(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if user.role not in {Role.SUPER_ADMIN, Role.POLICE_ADMIN, Role.AUDITOR, Role.SUPERVISOR}:
        raise HTTPException(status_code=403, detail="Audit access denied")
    rows = (await db.execute(select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(200))).scalars().all()
    return [
        {
            "id": a.id,
            "user_id": a.user_id,
            "action": a.action,
            "resource": a.resource,
            "resource_id": a.resource_id,
            "timestamp": a.timestamp.isoformat() if a.timestamp else None,
            "ip_address": a.ip_address,
            "metadata": a.metadata_json,
        }
        for a in rows
    ]
