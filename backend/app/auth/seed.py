from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.config import get_settings
from app.models.orm import Role, User


async def seed_users(db: AsyncSession) -> None:
    settings = get_settings()
    seeds = [
        (settings.seed_admin_username, settings.seed_admin_password, Role.SUPER_ADMIN, "POC Super Admin"),
        (settings.seed_officer_username, settings.seed_officer_password, Role.INVESTIGATING_OFFICER, "POC Officer"),
        ("supervisor", "ChangeMe!Supervisor123", Role.SUPERVISOR, "POC Supervisor"),
        ("auditor", "ChangeMe!Auditor123", Role.AUDITOR, "POC Auditor"),
        ("operator", "ChangeMe!Operator123", Role.CALL_CENTER_OPERATOR, "POC Operator"),
        ("policeadmin", "ChangeMe!Police123", Role.POLICE_ADMIN, "POC Police Admin"),
    ]
    for username, password, role, name in seeds:
        existing = await db.execute(select(User).where(User.username == username))
        if existing.scalar_one_or_none() is None:
            db.add(
                User(
                    username=username,
                    password_hash=hash_password(password),
                    role=role,
                    full_name=name,
                )
            )
    await db.commit()
