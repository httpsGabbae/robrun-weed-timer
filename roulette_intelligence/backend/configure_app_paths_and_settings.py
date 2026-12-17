import hashlib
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

DEFAULT_ROBRUN_TABLE_QUAD: list[list[float]] = [
    [0.180, 0.155],
    [0.818, 0.155],
    [0.870, 0.568],
    [0.105, 0.568],
]
DEFAULT_ZERO_COLUMN_RATIO: float = 1.0
DEFAULT_DOLLY_COLOR_PROFILE: dict[str, int] = {
    "h_min": 11,
    "h_max": 26,
    "s_min": 162,
    "v_min": 80,
    "r_minus_g_min": 20,
    "g_minus_b_min": 26,
    "r_min": 95,
}

DEFAULT_ROBRUN_RECOGNITION_SETTINGS: dict[str, Any] = {
    "detection_mode": "dolly_marker",
    "table_quad": [
        [0.180, 0.155],
        [0.818, 0.155],
        [0.870, 0.568],
        [0.105, 0.568],
    ],
    "zero_column_ratio": DEFAULT_ZERO_COLUMN_RATIO,
    "dolly_color_profile": dict(DEFAULT_DOLLY_COLOR_PROFILE),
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


DEFAULT_MAX_SCREENSHOT_STORAGE_MB = 200.0
DEFAULT_MAX_TEMPLATES_PER_NUMBER = 5


def get_data_directory() -> Path:
    configured_path = (
        os.environ.get("ROULETTE_DATA_DIR")
        or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
        or os.environ.get("DATA_DIR")
    )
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


def normalize_database_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def get_database_url() -> str:
    configured_url = os.environ.get("ROULETTE_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if configured_url:
        return normalize_database_url(configured_url)
    sqlite_path = get_data_directory() / "roulette_intelligence.sqlite3"
    return f"sqlite:///{sqlite_path.as_posix()}"


def get_storage_persistence_status() -> dict[str, Any]:
    effective_url = get_database_url()
    if not effective_url.startswith("sqlite"):
        return {
            "storage_persistent": True,
            "storage_mode": "external_database",
            "storage_warning": None,
        }
    is_railway = bool(
        os.environ.get("RAILWAY_ENVIRONMENT")
        or os.environ.get("RAILWAY_PROJECT_ID")
        or os.environ.get("RAILWAY_SERVICE_ID")
    )
    if is_railway:
        volume_mount = (os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or "").strip()
        if volume_mount:
            return {
                "storage_persistent": True,
                "storage_mode": "railway_volume_sqlite",
                "storage_warning": None,
            }
        return {
            "storage_persistent": False,
            "storage_mode": "railway_ephemeral_sqlite",
            "storage_warning": (
                "Railway ephemeral storage active: spins will reset on redeploy until you attach a "
                "Railway Volume at /data or set ROULETTE_DATABASE_URL to a free Neon/Supabase Postgres DB."
            ),
        }
    return {
        "storage_persistent": True,
        "storage_mode": "local_sqlite",
        "storage_warning": None,
    }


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


def get_cors_allowed_origins() -> list[str]:
    merged_origins: list[str] = list(ALLOWED_CORS_ORIGINS)
    raw_extra_origins = os.environ.get("ROULETTE_CORS_ORIGINS", "")
    for candidate_origin in raw_extra_origins.split(","):
        cleaned_origin = candidate_origin.strip().rstrip("/")
        if cleaned_origin and cleaned_origin not in merged_origins:
            merged_origins.append(cleaned_origin)
    return merged_origins


def get_cors_origin_regex() -> str | None:
    raw_regex = os.environ.get("ROULETTE_CORS_ORIGIN_REGEX", "").strip()
    return raw_regex or None


def get_access_passcode() -> str:
    return os.environ.get("ROULETTE_ACCESS_PASSCODE", "").strip()


def is_passcode_auth_enabled() -> bool:
    return bool(get_access_passcode())


def get_auth_signing_secret() -> str:
    configured_secret = os.environ.get("ROULETTE_AUTH_SECRET", "").strip()
    if configured_secret:
        return configured_secret
    passcode = get_access_passcode()
    seed_material = f"roulette-intelligence-auth-v1:{passcode or 'local-dev-unlocked'}"
    return hashlib.sha256(seed_material.encode("utf-8")).hexdigest()


def get_max_screenshot_storage_mb() -> float:
    raw_value = os.environ.get("ROULETTE_MAX_SCREENSHOT_STORAGE_MB", "").strip()
    if not raw_value:
        return DEFAULT_MAX_SCREENSHOT_STORAGE_MB
    try:
        parsed_value = float(raw_value)
        return parsed_value if parsed_value > 0.0 else DEFAULT_MAX_SCREENSHOT_STORAGE_MB
    except ValueError:
        return DEFAULT_MAX_SCREENSHOT_STORAGE_MB


def get_max_templates_per_number() -> int:
    raw_value = os.environ.get("ROULETTE_MAX_TEMPLATES_PER_NUMBER", "").strip()
    if not raw_value:
        return DEFAULT_MAX_TEMPLATES_PER_NUMBER
    try:
        parsed_value = int(raw_value)
        return parsed_value if parsed_value >= 1 else DEFAULT_MAX_TEMPLATES_PER_NUMBER
    except ValueError:
        return DEFAULT_MAX_TEMPLATES_PER_NUMBER


def calculate_screenshots_storage_used_mb() -> float:
    screenshots_directory = get_screenshots_directory()
    if not screenshots_directory.exists():
        return 0.0
    total_bytes = 0
    for item in screenshots_directory.iterdir():
        if item.is_file():
            try:
                total_bytes += item.stat().st_size
            except OSError:
                continue
    return round(total_bytes / (1024.0 * 1024.0), 4)
