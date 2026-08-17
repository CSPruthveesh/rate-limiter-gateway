import uuid
from sqlalchemy import Column, String, Integer, Float, Boolean, ForeignKey, DateTime, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Tier(Base):
    """SQLAlchemy model representing rate limit Quota Tiers (Free, Pro, Enterprise)."""

    __tablename__ = "tiers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), unique=True, nullable=False)
    capacity = Column(Integer, nullable=False)
    refill_rate = Column(Float, nullable=False)
    window_seconds = Column(Integer, nullable=False, default=60)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    api_keys = relationship("APIKey", back_populates="tier", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Tier(name='{self.name}', capacity={self.capacity}, refill_rate={self.refill_rate})>"


class APIKey(Base):
    """SQLAlchemy model representing client API Key authentication metadata."""

    __tablename__ = "api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key_hash = Column(String(64), unique=True, nullable=False, index=True)
    owner_name = Column(String(100), nullable=False)
    tier_id = Column(Integer, ForeignKey("tiers.id", ondelete="CASCADE"), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    tier = relationship("Tier", back_populates="api_keys")

    def __repr__(self):
        return f"<APIKey(owner='{self.owner_name}', active={self.is_active})>"
