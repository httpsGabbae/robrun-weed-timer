from copy import deepcopy
from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from configure_app_paths_and_settings import (
    DEFAULT_DOLLY_COLOR_PROFILE,
    DEFAULT_ROBRUN_RECOGNITION_SETTINGS,
    DEFAULT_ROBRUN_TABLE_QUAD,
    DEFAULT_ZERO_COLUMN_RATIO,
    ensure_storage_directories,
    get_database_url,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class GameProfile(Base):
    __tablename__ = "game_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    game_identifier: Mapped[str] = mapped_column(String(160), nullable=False, default="robrun_roulette")
    roulette_variant: Mapped[str] = mapped_column(String(32), nullable=False, default="european")
    screen_width: Mapped[int] = mapped_column(Integer, nullable=False, default=1280)
    screen_height: Mapped[int] = mapped_column(Integer, nullable=False, default=598)
    region_x: Mapped[float] = mapped_column(Float, nullable=False, default=0.44)
    region_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.14)
    region_width: Mapped[float] = mapped_column(Float, nullable=False, default=0.12)
    region_height: Mapped[float] = mapped_column(Float, nullable=False, default=0.14)
    display_format: Mapped[str] = mapped_column(String(64), nullable=False, default="numeric_badge")
    recognition_settings: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=lambda: deepcopy(DEFAULT_ROBRUN_RECOGNITION_SETTINGS),
    )
    calibration_status: Mapped[str] = mapped_column(String(32), nullable=False, default="uncalibrated")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    sessions: Mapped[list["SessionRecord"]] = relationship(back_populates="game_profile")


class SessionRecord(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    game_profile_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("game_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    starting_bankroll: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ending_bankroll: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD")
    session_budget: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    game_profile: Mapped["GameProfile | None"] = relationship(back_populates="sessions")
    spins: Mapped[list["SpinRecord"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
    )
    bets: Mapped[list["BetRecord"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
    )


class RecognitionLog(Base):
    __tablename__ = "recognition_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    game_profile_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("game_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    detected_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    recognition_method: Mapped[str] = mapped_column(String(64), nullable=False, default="rapidocr")
    processing_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    screenshot_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    preprocessing_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    validation_status: Mapped[str] = mapped_column(String(64), nullable=False, default="unreadable")
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    table_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)


class SpinRecord(Base):
    __tablename__ = "spins"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence_number", name="uq_spins_session_sequence"),
        Index("ix_spins_session_detected_at", "session_id", "detected_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    winning_number: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    winning_color: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    recognition_log_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("recognition_logs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    session: Mapped["SessionRecord"] = relationship(back_populates="spins")
    recognition_log: Mapped["RecognitionLog | None"] = relationship()


class LearningSample(Base):
    __tablename__ = "learning_samples"
    __table_args__ = (
        Index("ix_learning_samples_verified_split", "is_verified", "dataset_split"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    game_profile_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("game_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    recognition_log_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("recognition_logs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    detected_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    confirmed_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    screenshot_path: Mapped[str] = mapped_column(String(512), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    recognition_method: Mapped[str] = mapped_column(String(64), nullable=False, default="rapidocr")
    preprocessing_version: Mapped[str] = mapped_column(String(64), nullable=False, default="v1")
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    dataset_split: Mapped[str] = mapped_column(String(24), nullable=False, default="train")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BetRecord(Base):
    __tablename__ = "bets"
    __table_args__ = (
        Index("ix_bets_session_status", "session_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    associated_spin_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("spins.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bet_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    selection: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    payout: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    net_profit: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["SessionRecord"] = relationship(back_populates="bets")


class BankrollTransaction(Base):
    __tablename__ = "bankroll_transactions"
    __table_args__ = (
        Index("ix_bankroll_tx_bet_type", "bet_id", "transaction_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bet_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("bets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    transaction_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def create_database_engine(database_url: str | None = None) -> Engine:
    effective_url = database_url or get_database_url()
    ensure_storage_directories()

    connect_args = {}
    if effective_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(effective_url, connect_args=connect_args, future=True)

    if effective_url.startswith("sqlite"):
        event.listen(engine, "connect", _configure_sqlite_pragmas)

    return engine


database_engine = create_database_engine()
SessionFactory = sessionmaker(bind=database_engine, autoflush=False, autocommit=False, expire_on_commit=False)


def reconfigure_database_connection(database_url: str) -> Engine:
    global database_engine, SessionFactory
    database_engine.dispose()
    database_engine = create_database_engine(database_url)
    SessionFactory = sessionmaker(bind=database_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return database_engine


def get_database_session() -> Generator[Session, None, None]:
    session = SessionFactory()
    try:
        yield session
    finally:
        session.close()


def seed_default_user_and_robrun_profile(database_session: Session) -> dict[str, int]:
    existing_user = database_session.execute(
        select(User).where(User.username == "local_operator")
    ).scalar_one_or_none()
    if existing_user is None:
        existing_user = User(username="local_operator")
        database_session.add(existing_user)
        database_session.flush()

    default_profile_name = "ROB RUN Roulette (1280x598 Reference)"
    existing_profile = database_session.execute(
        select(GameProfile).where(GameProfile.name == default_profile_name)
    ).scalar_one_or_none()
    if existing_profile is None:
        default_settings = deepcopy(DEFAULT_ROBRUN_RECOGNITION_SETTINGS)
        winning_region = default_settings["regions"]["winning_number"]
        existing_profile = GameProfile(
            name=default_profile_name,
            game_identifier="robrun_roulette_1280x598",
            roulette_variant="european",
            screen_width=1280,
            screen_height=598,
            region_x=winning_region["x"],
            region_y=winning_region["y"],
            region_width=winning_region["width"],
            region_height=winning_region["height"],
            display_format="numeric_badge",
            recognition_settings=default_settings,
            calibration_status="uncalibrated",
        )
        database_session.add(existing_profile)
        database_session.flush()

    # Backfill dolly-marker settings onto existing ROB RUN profiles on upgrade without overwriting data.
    all_profiles = list(database_session.execute(select(GameProfile)).scalars().all())
    for profile in all_profiles:
        identifier_lower = (profile.game_identifier or "").strip().lower()
        if not identifier_lower.startswith("robrun_roulette"):
            continue
        current_settings = deepcopy(profile.recognition_settings or {})
        existing_quad = current_settings.get("table_quad")
        has_valid_quad = isinstance(existing_quad, list) and len(existing_quad) == 4
        if not has_valid_quad:
            current_settings["table_quad"] = deepcopy(DEFAULT_ROBRUN_TABLE_QUAD)
            current_settings.setdefault("zero_column_ratio", DEFAULT_ZERO_COLUMN_RATIO)
            current_settings.setdefault("dolly_color_profile", deepcopy(DEFAULT_DOLLY_COLOR_PROFILE))
            current_settings["detection_mode"] = "dolly_marker"
            profile.recognition_settings = current_settings

    database_session.commit()
    return {
        "user_id": existing_user.id,
        "profile_id": existing_profile.id,
    }
