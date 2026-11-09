from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.auth_service import AuthService
from app.modules.identity.dependencies import AuthContext, require_auth
from app.modules.identity.schemas import (
    LoginRequest,
    MeResponse,
    MembershipInfo,
    RegisterRequest,
    TokenResponse,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    """Create a user + organization and return a JWT access token."""
    return await AuthService.register(db=db, payload=payload)


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_async_db),
) -> TokenResponse:
    """Authenticate with email/password and return a JWT access token."""
    return await AuthService.login(db=db, payload=payload)


@router.get("/me", response_model=MeResponse)
async def me(
    auth: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_async_db),
) -> MeResponse:
    """Return the authenticated user and organization memberships."""
    user, memberships = await AuthService.get_user_with_memberships(db, auth.user.id)
    return MeResponse(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        active_org_id=auth.org.id,
        active_org_name=auth.org.name,
        role=auth.role,
        memberships=[
            MembershipInfo(
                org_id=m.org_id,
                org_name=m.organization.name,
                role=m.role,
                status=m.status,
            )
            for m in memberships
        ],
    )
