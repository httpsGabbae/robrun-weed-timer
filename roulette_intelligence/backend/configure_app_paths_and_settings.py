import os
from pathlib import Path
from typing import Any


BACKEND_DIRECTORY = Path(__file__).resolve().parent
PROJECT_ROOT_DIRECTORY = BACKEND_DIRECTORY.parent

MAX_UPLOAD_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8765",
    "http://127.0.0.1:8765",
]

LEARNING_TARGET_VERIFIED_SPINS = 100

DEFAULT_ROBRUN_RECOGNITION_SETTINGS: dict[str, Any] = {
    "auto_accept_threshold": 95.0,
    "auto_threshold": 95.0,
    "confirm_threshold": 80.0,
    "stability_frames": 3,
    "duplicate_diff_threshold": 0.08,
    "min_spin_cooldown_seconds": 3.0,
    "preprocessing": {
        "grayscale": True,
        "clahe_contrast": True,
        "denoise": True,
        "upscale_factor": 2.0,
        "adaptive_threshold": False,
        "invert": False,
        "border_padding": 12,
        "color_mask": "none",
    },
    "regions": {
        "winning_number": {"x": 0.44, "y": 0.14, "width": 0.12, "height": 0.14},
        "countdown_timer": {"x": 0.44, "y": 0.02, "width": 0.12, "height": 0.08},
        "total_bet": {"x": 0.78, "y": 0.02, "width": 0.20, "height": 0.08},
        "betting_grid": {"x": 0.16, "y": 0.46, "width": 0.68, "height": 0.28},
        "dozens": {"x": 0.16, "y": 0.74, "width": 0.68, "height": 0.09},
        "outside_bets": {"x": 0.16, "y": 0.83, "width": 0.68, "height": 0.09},
        "payout_columns": {"x": 0.84, "y": 0.46, "width": 0.07, "height": 0.28},
        "chips": {"x": 0.10, "y": 0.42, "width": 0.82, "height": 0.52},
    },
    "custom_numbers": [],
    "payout_multipliers": {},
}


def get_data_directory() -> Path:
    configured_path = os.environ.get("ROULETTE_DATA_DIR")
    if configured_path:
        return Path(configured_path).resolve()
    return PROJECT_ROOT_DIRECTORY / "data"


def get_screenshots_directory() -> Path:
    configured_path = os.environ.get("ROULETTE_SCREENSHOTS_DIR")
    if configured_path:
        return Path(configured_path).resolve()
    return get_data_directory() / "screenshots"


def get_backups_directory() -> Path:
    configured_path = os.environ.get("ROULETTE_BACKUPS_DIR")
    if configured_path:
        return Path(configured_path).resolve()
    return get_data_directory() / "backups"


def get_database_url() -> str:
    configured_url = os.environ.get("ROULETTE_DATABASE_URL")
    if configured_url:
        return configured_url
    sqlite_path = get_data_directory() / "roulette_intelligence.sqlite3"
    return f"sqlite:///{sqlite_path.as_posix()}"


def get_sqlite_file_path_from_url(database_url: str | None = None) -> Path | None:
    effective_url = database_url or get_database_url()
    if not effective_url.startswith("sqlite:///"):
        return None
    raw_file_path = effective_url.replace("sqlite:///", "", 1)
    if raw_file_path == ":memory:":
        return None
    return Path(raw_file_path).resolve()


def ensure_storage_directories() -> dict[str, Path]:
    data_directory = get_data_directory()
    screenshots_directory = get_screenshots_directory()
    backups_directory = get_backups_directory()

    data_directory.mkdir(parents=True, exist_ok=True)
    screenshots_directory.mkdir(parents=True, exist_ok=True)
    backups_directory.mkdir(parents=True, exist_ok=True)

    return {
        "data": data_directory,
        "screenshots": screenshots_directory,
        "backups": backups_directory,
    }
