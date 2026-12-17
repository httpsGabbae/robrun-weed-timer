"""Initial Roulette Intelligence 8-table schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-17 00:15:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "game_profiles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("game_identifier", sa.String(length=160), nullable=False),
        sa.Column("roulette_variant", sa.String(length=32), nullable=False),
        sa.Column("screen_width", sa.Integer(), nullable=False),
        sa.Column("screen_height", sa.Integer(), nullable=False),
        sa.Column("region_x", sa.Float(), nullable=False),
        sa.Column("region_y", sa.Float(), nullable=False),
        sa.Column("region_width", sa.Float(), nullable=False),
        sa.Column("region_height", sa.Float(), nullable=False),
        sa.Column("display_format", sa.String(length=64), nullable=False),
        sa.Column("recognition_settings", sa.JSON(), nullable=False),
        sa.Column("calibration_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_game_profiles_name", "game_profiles", ["name"], unique=True)

    op.create_table(
        "sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("game_profile_id", sa.Integer(), nullable=True),
        sa.Column("starting_bankroll", sa.Float(), nullable=False),
        sa.Column("ending_bankroll", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("session_budget", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["game_profile_id"], ["game_profiles.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sessions_game_profile_id", "sessions", ["game_profile_id"])
    op.create_index("ix_sessions_status", "sessions", ["status"])

    op.create_table(
        "recognition_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("game_profile_id", sa.Integer(), nullable=True),
        sa.Column("detected_number", sa.String(length=16), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("recognition_method", sa.String(length=64), nullable=False),
        sa.Column("processing_time_ms", sa.Float(), nullable=False),
        sa.Column("screenshot_path", sa.String(length=512), nullable=True),
        sa.Column("preprocessing_version", sa.String(length=64), nullable=False),
        sa.Column("validation_status", sa.String(length=64), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("table_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["game_profile_id"], ["game_profiles.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recognition_logs_game_profile_id", "recognition_logs", ["game_profile_id"])
    op.create_index("ix_recognition_logs_created_at", "recognition_logs", ["created_at"])

    op.create_table(
        "spins",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("winning_number", sa.String(length=16), nullable=False),
        sa.Column("winning_color", sa.String(length=16), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("recognition_log_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["recognition_log_id"], ["recognition_logs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "sequence_number", name="uq_spins_session_sequence"),
    )
    op.create_index("ix_spins_session_id", "spins", ["session_id"])
    op.create_index("ix_spins_winning_number", "spins", ["winning_number"])
    op.create_index("ix_spins_winning_color", "spins", ["winning_color"])
    op.create_index("ix_spins_detected_at", "spins", ["detected_at"])
    op.create_index("ix_spins_recognition_log_id", "spins", ["recognition_log_id"])
    op.create_index("ix_spins_session_detected_at", "spins", ["session_id", "detected_at"])

    op.create_table(
        "learning_samples",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("game_profile_id", sa.Integer(), nullable=True),
        sa.Column("recognition_log_id", sa.Integer(), nullable=True),
        sa.Column("detected_number", sa.String(length=16), nullable=True),
        sa.Column("confirmed_number", sa.String(length=16), nullable=True),
        sa.Column("screenshot_path", sa.String(length=512), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("recognition_method", sa.String(length=64), nullable=False),
        sa.Column("preprocessing_version", sa.String(length=64), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=True),
        sa.Column("dataset_split", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["game_profile_id"], ["game_profiles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recognition_log_id"], ["recognition_logs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_learning_samples_game_profile_id", "learning_samples", ["game_profile_id"])
    op.create_index("ix_learning_samples_recognition_log_id", "learning_samples", ["recognition_log_id"])
    op.create_index("ix_learning_samples_is_verified", "learning_samples", ["is_verified"])
    op.create_index("ix_learning_samples_created_at", "learning_samples", ["created_at"])
    op.create_index("ix_learning_samples_verified_split", "learning_samples", ["is_verified", "dataset_split"])

    op.create_table(
        "bets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("associated_spin_id", sa.Integer(), nullable=True),
        sa.Column("bet_type", sa.String(length=32), nullable=False),
        sa.Column("selection", sa.String(length=120), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("payout", sa.Float(), nullable=False),
        sa.Column("net_profit", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["associated_spin_id"], ["spins.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bets_session_id", "bets", ["session_id"])
    op.create_index("ix_bets_associated_spin_id", "bets", ["associated_spin_id"])
    op.create_index("ix_bets_bet_type", "bets", ["bet_type"])
    op.create_index("ix_bets_status", "bets", ["status"])
    op.create_index("ix_bets_created_at", "bets", ["created_at"])
    op.create_index("ix_bets_session_status", "bets", ["session_id", "status"])

    op.create_table(
        "bankroll_transactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("bet_id", sa.Integer(), nullable=True),
        sa.Column("transaction_type", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["bet_id"], ["bets.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bankroll_transactions_session_id", "bankroll_transactions", ["session_id"])
    op.create_index("ix_bankroll_transactions_bet_id", "bankroll_transactions", ["bet_id"])
    op.create_index("ix_bankroll_transactions_transaction_type", "bankroll_transactions", ["transaction_type"])
    op.create_index("ix_bankroll_transactions_created_at", "bankroll_transactions", ["created_at"])
    op.create_index("ix_bankroll_tx_bet_type", "bankroll_transactions", ["bet_id", "transaction_type"])


def downgrade() -> None:
    op.drop_table("bankroll_transactions")
    op.drop_table("bets")
    op.drop_table("learning_samples")
    op.drop_table("spins")
    op.drop_table("recognition_logs")
    op.drop_table("sessions")
    op.drop_table("game_profiles")
    op.drop_table("users")
