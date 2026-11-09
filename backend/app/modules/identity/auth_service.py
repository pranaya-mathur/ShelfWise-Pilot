import uuid
from typing import Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.modules.identity.models import Membership, Organization, User
from app.modules.identity.schemas import LoginRequest, RegisterRequest, TokenResponse
from app.modules.identity.security import create_access_token, hash_password, verify_password


class AuthService:
    @staticmethod
    async def register(db: AsyncSession, payload: RegisterRequest) -> TokenResponse:
        email = payload.email.lower().strip()
        existing = await db.execute(select(User).where(User.email == email))
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            )

        org_name = (payload.org_name or f"{email.split('@')[0]}'s Store").strip()
        org = Organization(
            id=uuid.uuid4(),
            name=org_name,
            status="active",
            plan="trial",
        )
        user = User(
            id=uuid.uuid4(),
            identity_id=email,
            email=email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            status="active",
        )
        membership = Membership(
            id=uuid.uuid4(),
            org_id=org.id,
            user_id=user.id,
            role="admin",
            status="active",
        )
        db.add_all([org, user, membership])
        await db.commit()

        token = create_access_token(
            user_id=user.id,
            org_id=org.id,
            email=user.email,
            role=membership.role,
        )
        return TokenResponse(
            access_token=token,
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            org_id=org.id,
            org_name=org.name,
            user_id=user.id,
            email=user.email,
            role=membership.role,
        )

    @staticmethod
    async def login(db: AsyncSession, payload: LoginRequest) -> TokenResponse:
        email = payload.email.lower().strip()
        stmt = (
            select(User)
            .where(User.email == email)
            .options(selectinload(User.memberships).selectinload(Membership.organization))
        )
        res = await db.execute(stmt)
        user = res.scalar_one_or_none()
        if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        if user.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is not active",
            )

        memberships = [m for m in user.memberships if m.status == "active"]
        if not memberships:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User has no active organization membership",
            )

        # Prefer oldest membership as default active org
        membership = sorted(memberships, key=lambda m: m.created_at)[0]
        org = membership.organization

        token = create_access_token(
            user_id=user.id,
            org_id=org.id,
            email=user.email,
            role=membership.role,
        )
        return TokenResponse(
            access_token=token,
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            org_id=org.id,
            org_name=org.name,
            user_id=user.id,
            email=user.email,
            role=membership.role,
        )

    @staticmethod
    async def get_user_with_memberships(
        db: AsyncSession,
        user_id: uuid.UUID,
    ) -> Tuple[User, list]:
        stmt = (
            select(User)
            .where(User.id == user_id)
            .options(selectinload(User.memberships).selectinload(Membership.organization))
        )
        res = await db.execute(stmt)
        user = res.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        return user, [m for m in user.memberships if m.status == "active"]
