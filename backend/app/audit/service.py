from sqlalchemy.ext.asyncio import AsyncSession

from app.models.orm import AuditLog, User


async def write_audit(
    db: AsyncSession,
    user: User | None,
    action: str,
    resource: str,
    resource_id: str = "",
    ip_address: str = "",
    metadata: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else "system",
            action=action,
            resource=resource,
            resource_id=resource_id,
            ip_address=ip_address,
            metadata_json=metadata or {},
        )
    )
    await db.flush()
