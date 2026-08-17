from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.session import get_db
from app.models.orm import Role, User

bearer = HTTPBearer(auto_error=False)
settings = get_settings()

ROLE_RANK = {
    Role.AUDITOR: 1,
    Role.CALL_CENTER_OPERATOR: 2,
    Role.INVESTIGATING_OFFICER: 3,
    Role.SUPERVISOR: 4,
    Role.POLICE_ADMIN: 5,
    Role.SUPER_ADMIN: 6,
}


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))


def create_token(user: User) -> str:
    payload = {
        "sub": user.id,
        "username": user.username,
        "role": user.role.value,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.app_secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc


async def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    service = request.headers.get("X-Service-Token")
    if service and service == settings.service_token:
        user = User(
            id="service",
            username="voice-agent",
            password_hash="",
            full_name="Voice Agent Service",
            role=Role.SUPER_ADMIN,
            is_active=True,
        )
        request.state.user = user
        return user
    if creds is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = decode_token(creds.credentials)
    result = await db.execute(select(User).where(User.id == payload["sub"]))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    request.state.user = user
    return user


def require_roles(*roles: Role):
    async def _inner(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles and user.role != Role.SUPER_ADMIN:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return user

    return _inner


def can_mutate(user: User) -> bool:
    return user.role in {
        Role.SUPER_ADMIN,
        Role.POLICE_ADMIN,
        Role.SUPERVISOR,
        Role.INVESTIGATING_OFFICER,
    }
