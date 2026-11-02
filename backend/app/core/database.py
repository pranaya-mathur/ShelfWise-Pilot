import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator, Generator
from sqlalchemy import create_engine, DateTime, Uuid
from sqlalchemy.orm import declarative_base, sessionmaker, Session, DeclarativeBase, Mapped, mapped_column
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings


# Production-grade SQLAlchemy 2.0 Base with standardized audit columns
class Base(DeclarativeBase):
    pass


class TimestampMixin:
    """Standardized timestamp mixin for entity traceability."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


# 1. Synchronous Engine & Session (for Alembic migrations and background worker jobs)
sync_engine = create_engine(
    settings.SQLALCHEMY_DATABASE_URI,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=True,  # Disconnect detection
)
SyncSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=sync_engine)


def get_sync_db() -> Generator[Session, None, None]:
    """Dependency for synchronous database operations (workers & CLI)."""
    db = SyncSessionLocal()
    try:
        yield db
    finally:
        db.close()


# 2. Asynchronous Engine & Session (for interactive FastAPI endpoints)
async_engine = create_async_engine(
    settings.ASYNC_DATABASE_URI,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=True,
)
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency for non-blocking async DB sessions."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()

