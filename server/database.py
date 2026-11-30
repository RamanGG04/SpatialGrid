"""Database setup with SQLAlchemy and SQLite."""

from datetime import datetime, timezone
from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    Text,
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from typing import Generator

from server.config import DATABASE_URL, DEFAULT_USERS
from server.auth import hash_password

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# ── Table Definitions ──────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(16), nullable=False, default="user")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Telemetry(Base):
    __tablename__ = "telemetry"
    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(String(32), nullable=False, index=True)
    rssi = Column(Float, nullable=False)
    std_dev = Column(Float, nullable=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    node_id = Column(String(64), nullable=True)


class OccupancyLog(Base):
    __tablename__ = "occupancy_logs"
    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(String(32), nullable=False, index=True)
    estimated_count = Column(Integer, nullable=False, default=0)
    presence = Column(Boolean, nullable=False, default=False)
    confidence = Column(Float, nullable=False, default=0.0)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class AnomalyLog(Base):
    __tablename__ = "anomaly_logs"
    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(String(32), nullable=False, index=True)
    type = Column(String(64), nullable=False)
    severity = Column(String(16), nullable=False, default="low")
    description = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class SecurityIncident(Base):
    __tablename__ = "security_incidents"
    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(String(32), nullable=False, index=True)
    estimated_count = Column(Integer, nullable=False, default=1)
    description = Column(Text, nullable=False)
    acknowledged = Column(Boolean, nullable=False, default=False)
    acknowledged_by = Column(String(64), nullable=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class EmailConfig(Base):
    __tablename__ = "email_config"
    id = Column(Integer, primary_key=True, index=True)
    enabled = Column(Boolean, nullable=False, default=False)
    sender_email = Column(String(128), nullable=False, default="SpatialGridOfficial@gmail.com")
    receiver_email = Column(String(128), nullable=False, default="ramanghadi04@gmail.com")
    saved_receivers = Column(Text, nullable=False, default='["ramanghadi04@gmail.com"]')
    interval_minutes = Column(Float, nullable=False, default=2.0)
    smtp_app_password = Column(String(128), nullable=True, default="")
    last_sent_at = Column(DateTime, nullable=True)
    last_status = Column(String(256), nullable=True, default="Scheduled (waiting for first interval)")


class AutomationConfig(Base):
    __tablename__ = "automation_config"
    id = Column(Integer, primary_key=True, index=True)
    # 1. Crowd Limit & Overcrowding Guard (OFF by default)
    crowd_guard_enabled = Column(Boolean, nullable=False, default=False)
    crowd_limits_json = Column(Text, nullable=False, default='{"ZONE_A": 2, "ZONE_B": 2, "ZONE_C": 2, "ZONE_D": 2}')
    # 2. Usage-Based Cleaning Trigger (OFF by default)
    cleaning_enabled = Column(Boolean, nullable=False, default=False)
    cleaning_thresholds_json = Column(Text, nullable=False, default='{"ZONE_A": 5, "ZONE_B": 5, "ZONE_C": 5, "ZONE_D": 5}')
    cleaning_counts_json = Column(Text, nullable=False, default='{"ZONE_A": 0, "ZONE_B": 0, "ZONE_C": 0, "ZONE_D": 0}')
    cleaning_last_cleaned_json = Column(Text, nullable=False, default='{}')
    # 3. After-Hours Watch & Auto-Email (OFF by default)
    night_watch_enabled = Column(Boolean, nullable=False, default=False)
    night_open_hour = Column(Integer, nullable=False, default=8)
    night_close_hour = Column(Integer, nullable=False, default=20)
    night_alert_active = Column(Boolean, nullable=False, default=False)
    night_alert_message = Column(Text, nullable=False, default="")
    # 4. Stillness / Safety Check Timer (OFF by default)
    safety_enabled = Column(Boolean, nullable=False, default=False)
    safety_minutes = Column(Float, nullable=False, default=2.0)
    safety_emergency_email = Column(String(128), nullable=False, default="ramanghadi04@gmail.com")
    safety_flat_std_threshold = Column(Float, nullable=False, default=0.8)
    # Shared notification settings
    housekeeping_email = Column(String(128), nullable=False, default="ramanghadi04@gmail.com")
    alert_cooldown_seconds = Column(Integer, nullable=False, default=120)


class AutomationEvent(Base):
    __tablename__ = "automation_events"
    id = Column(Integer, primary_key=True, index=True)
    feature = Column(String(32), nullable=False, index=True)
    zone_id = Column(String(32), nullable=False, index=True)
    severity = Column(String(16), nullable=False, default="warning")
    message = Column(Text, nullable=False)
    acknowledged = Column(Boolean, nullable=False, default=False)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class TriangulationConfig(Base):
    __tablename__ = "triangulation_config"
    id = Column(Integer, primary_key=True, index=True)
    enabled = Column(Boolean, nullable=False, default=False)
    path_loss_exponent = Column(Float, nullable=False, default=2.7)
    routers_json = Column(Text, nullable=False, default='[]')


class AIConfig(Base):
    __tablename__ = "ai_config"
    id = Column(Integer, primary_key=True, index=True)
    enabled = Column(Boolean, nullable=False, default=True)
    model_name = Column(String(64), nullable=False, default="gemini-flash-lite-latest")
    api_key = Column(String(256), nullable=True, default="")


# ── Helpers ────────────────────────────────────────────────────────

def init_db() -> None:
    """Create all tables and seed default users if they don't exist."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        for user_data in DEFAULT_USERS:
            existing = db.query(User).filter(User.username == user_data["username"]).first()
            if not existing:
                user = User(
                    username=user_data["username"],
                    password_hash=hash_password(user_data["password"]),
                    role=user_data["role"],
                )
                db.add(user)
        db.commit()
    finally:
        db.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
