from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class GameProfileCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    game_identifier: str = Field(default="robrun_roulette", max_length=160)
    roulette_variant: Literal["european", "american", "custom"] = "european"
    screen_width: int = Field(default=1280, ge=100, le=10000)
    screen_height: int = Field(default=598, ge=100, le=10000)
    region_x: float = Field(default=0.44, ge=0.0, le=1.0)
    region_y: float = Field(default=0.08, ge=0.0, le=1.0)
    region_width: float = Field(default=0.12, gt=0.0, le=1.0)
    region_height: float = Field(default=0.12, gt=0.0, le=1.0)
    display_format: str = Field(default="numeric_badge", max_length=64)
    recognition_settings: dict[str, Any] | None = None
    calibration_status: Literal["uncalibrated", "calibrated", "needs_recalibration"] = "uncalibrated"


class GameProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    game_identifier: str | None = Field(default=None, max_length=160)
    roulette_variant: Literal["european", "american", "custom"] | None = None
    screen_width: int | None = Field(default=None, ge=100, le=10000)
    screen_height: int | None = Field(default=None, ge=100, le=10000)
    region_x: float | None = Field(default=None, ge=0.0, le=1.0)
    region_y: float | None = Field(default=None, ge=0.0, le=1.0)
    region_width: float | None = Field(default=None, gt=0.0, le=1.0)
    region_height: float | None = Field(default=None, gt=0.0, le=1.0)
    display_format: str | None = Field(default=None, max_length=64)
    recognition_settings: dict[str, Any] | None = None
    calibration_status: Literal["uncalibrated", "calibrated", "needs_recalibration"] | None = None


class GameProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    game_identifier: str
    roulette_variant: str
    screen_width: int
    screen_height: int
    region_x: float
    region_y: float
    region_width: float
    region_height: float
    display_format: str
    recognition_settings: dict[str, Any]
    calibration_status: str
    created_at: datetime
    updated_at: datetime


class SessionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    game_profile_id: int | None = None
    starting_bankroll: float = Field(default=0.0, ge=0.0)
    currency: str = Field(default="USD", min_length=1, max_length=16)
    session_budget: float | None = Field(default=None, ge=0.0)


class SessionUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    game_profile_id: int | None = None
    starting_bankroll: float | None = Field(default=None, ge=0.0)
    ending_bankroll: float | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=16)
    session_budget: float | None = Field(default=None, ge=0.0)
    status: Literal["active", "paused", "ended"] | None = None


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    game_profile_id: int | None
    starting_bankroll: float
    ending_bankroll: float | None
    currency: str
    session_budget: float | None
    status: str
    started_at: datetime
    ended_at: datetime | None
    spin_count: int = 0
    bet_count: int = 0
    net_profit: float = 0.0


class SpinCreateRequest(BaseModel):
    session_id: int
    winning_number: str
    verification_status: Literal[
        "auto_verified",
        "user_confirmed",
        "user_corrected",
        "pending",
        "manual",
    ] = "manual"
    recognition_log_id: int | None = None
    detected_at: datetime | None = None


class SpinUpdateRequest(BaseModel):
    winning_number: str | None = None
    verification_status: Literal[
        "auto_verified",
        "user_confirmed",
        "user_corrected",
        "pending",
        "manual",
    ] | None = None


class SpinResponse(BaseModel):
    id: int
    session_id: int
    sequence_number: int
    winning_number: str
    winning_color: str
    parity: str | None
    range_group: str | None
    dozen: str | None
    column: str | None
    detected_at: datetime
    verified_at: datetime | None
    verification_status: str
    recognition_log_id: int | None
    confidence: float | None = None
    recognition_method: str | None = None
    screenshot_url: str | None = None


class CropBoundsSchema(BaseModel):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(gt=0.0, le=1.0)
    height: float = Field(gt=0.0, le=1.0)


class ProcessFrameJsonRequest(BaseModel):
    cropped_image_base64: str | None = None
    full_frame_base64: str | None = None
    profile_id: int | None = None
    session_id: int | None = None
    force_capture: bool = False
    already_cropped: bool | None = None
    run_table_analysis: bool = False
    frame_width: int | None = None
    frame_height: int | None = None
    crop_bounds: CropBoundsSchema | None = None
    detection_mode: Literal["dolly_marker", "ocr_badge"] | None = None


class RecognitionConfirmRequest(BaseModel):
    spin_id: int | None = None
    recognition_log_id: int | None = None
    learning_sample_id: int | None = None
    session_id: int | None = None


class RecognitionCorrectRequest(BaseModel):
    corrected_number: str
    spin_id: int | None = None
    recognition_log_id: int | None = None
    learning_sample_id: int | None = None
    session_id: int | None = None


class RecognitionResetRequest(BaseModel):
    profile_id: int | None = None
    session_id: int | None = None


class LearningSampleConfirmRequest(BaseModel):
    sample_id: int
    confirmed_number: str | None = None


class BetCreateRequest(BaseModel):
    session_id: int
    associated_spin_id: int | None = None
    bet_type: str
    selection: str = Field(min_length=1, max_length=120)
    amount: float = Field(gt=0.0)
    custom_multipliers: dict[str, float] | None = None
    auto_settle_if_spin_linked: bool = True


class BetUpdateRequest(BaseModel):
    associated_spin_id: int | None = None
    bet_type: str | None = None
    selection: str | None = Field(default=None, min_length=1, max_length=120)
    amount: float | None = Field(default=None, gt=0.0)


class BetSettleRequest(BaseModel):
    winning_number: str | None = None
    spin_id: int | None = None
    custom_multipliers: dict[str, float] | None = None


class BetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    associated_spin_id: int | None
    bet_type: str
    selection: str
    amount: float
    payout: float
    net_profit: float
    status: str
    created_at: datetime
    settled_at: datetime | None


class BankrollTransactionCreateRequest(BaseModel):
    session_id: int | None = None
    transaction_type: Literal["starting_balance", "deposit", "withdrawal", "adjustment"]
    amount: float
    description: str = Field(default="", max_length=255)


class BankrollSettingsUpdateRequest(BaseModel):
    starting_bankroll: float = Field(ge=0.0)
    currency: str = Field(default="USD", min_length=1, max_length=16)
    session_budget: float | None = Field(default=None, ge=0.0)
    session_id: int | None = None


class PrivatePasscodeLoginRequest(BaseModel):
    passcode: str = Field(default="", max_length=256)
    display_name: str | None = Field(default=None, max_length=120)


class RememberScreenLayoutRequest(BaseModel):
    screen_width: int = Field(ge=100, le=10000)
    screen_height: int = Field(ge=100, le=10000)
    region_x: float | None = Field(default=None, ge=0.0, le=1.0)
    region_y: float | None = Field(default=None, ge=0.0, le=1.0)
    region_width: float | None = Field(default=None, gt=0.0, le=1.0)
    region_height: float | None = Field(default=None, gt=0.0, le=1.0)
    secondary_regions: dict[str, Any] | None = None
    table_quad: list[list[float]] | None = None
    zero_column_ratio: float | None = Field(default=None, gt=0.1, le=3.0)
    detection_mode: Literal["dolly_marker", "ocr_badge"] | None = None
    source_label: str | None = Field(default=None, max_length=160)
