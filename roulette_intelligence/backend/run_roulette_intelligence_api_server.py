import asyncio
import base64
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import cv2
import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from broadcast_live_websocket_events import live_event_hub
from calculate_roulette_statistics_and_streaks import (
    calculate_analytics_overview,
    calculate_category_distributions,
    calculate_number_frequency_table,
    calculate_sessions_analytics_summary,
    calculate_streak_analysis,
    query_filtered_spins,
    resolve_variant_for_query,
)
from configure_app_paths_and_settings import (
    DEFAULT_ROBRUN_RECOGNITION_SETTINGS,
    DEFAULT_ROBRUN_TABLE_QUAD,
    DEFAULT_ZERO_COLUMN_RATIO,
    LEARNING_TARGET_VERIFIED_SPINS,
    MAX_UPLOAD_IMAGE_BYTES,
    calculate_screenshots_storage_used_mb,
    ensure_storage_directories,
    get_cors_allowed_origins,
    get_cors_origin_regex,
    get_database_url,
    get_max_screenshot_storage_mb,
    get_screenshots_directory,
    get_storage_persistence_status,
    is_passcode_auth_enabled,
)
from define_api_request_and_response_schemas import (
    BankrollSettingsUpdateRequest,
    BankrollTransactionCreateRequest,
    BetCreateRequest,
    BetResponse,
    BetSettleRequest,
    BetUpdateRequest,
    GameProfileCreateRequest,
    GameProfileResponse,
    GameProfileUpdateRequest,
    LearningSampleConfirmRequest,
    PrivatePasscodeLoginRequest,
    RecognitionConfirmRequest,
    RecognitionCorrectRequest,
    RecognitionResetRequest,
    RememberScreenLayoutRequest,
    SessionCreateRequest,
    SessionResponse,
    SessionUpdateRequest,
    SpinCreateRequest,
    SpinResponse,
    SpinUpdateRequest,
)
from define_roulette_variants_and_payout_rules import (
    classify_roulette_number,
    validate_number_for_variant,
)
import define_sqlite_database_models_and_connection as database_connection
from define_sqlite_database_models_and_connection import (
    Base,
    BetRecord,
    GameProfile,
    LearningSample,
    RecognitionLog,
    SessionRecord,
    SpinRecord,
    User,
    get_database_session,
    seed_default_user_and_robrun_profile,
)
from export_data_and_manage_backups import (
    build_labeled_dataset_zip,
    create_screenshots_archive_backup,
    create_sqlite_database_backup,
    export_bets_to_csv,
    export_sessions_to_csv,
    export_spins_to_csv,
    list_backup_files,
    resolve_safe_backup_download_path,
)
from manage_betting_and_bankroll_ledger import (
    calculate_bankroll_and_betting_summary,
    create_bet_and_record_wager,
    delete_bet_and_reverse_transactions,
    ensure_initial_starting_balance_if_empty,
    record_manual_bankroll_transaction,
    refund_bet_and_restore_wager,
    resettle_bets_linked_to_spin,
    settle_bet_against_number,
    sync_session_ending_bankroll,
    update_bankroll_settings,
    update_bet_and_reconcile_ledger,
)
from manage_private_passcode_auth import (
    check_request_auth_payload,
    create_signed_auth_token,
    extract_token_from_headers_or_query,
    is_public_api_path,
    sanitize_display_name,
    verify_signed_auth_token,
    verify_team_passcode,
)
from vision.detect_roulette_table_dolly_marker import (
    clear_cached_learned_dolly_color_profiles,
    learn_dolly_color_profile_from_cell_crop,
    merge_learned_dolly_color_profile,
    normalize_table_quad,
    set_cached_learned_dolly_color_profile,
)
from vision.evaluate_recognition_accuracy_and_templates import (
    assign_dataset_split,
    evaluate_learning_dataset,
)
from vision.preprocess_roulette_images_for_ocr import (
    decode_base64_image_safely,
    decode_image_bytes_safely,
)
from vision.recognize_roulette_table_regions import (
    analyze_robrun_table_frame,
    get_default_recognition_adapter,
    recognize_result,
)
from vision.track_spin_lifecycle_state_machine import SpinLifecycleRegistry


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


spin_lifecycle_registry = SpinLifecycleRegistry()
previous_full_frames_by_scope: dict[str, np.ndarray] = {}

MAX_STORED_CROP_EDGE_PX = 320
TINY_LOSSLESS_PNG_MAX_EDGE_PX = 220
TINY_LOSSLESS_PNG_MAX_BYTES = 20 * 1024
WEBSOCKET_HEARTBEAT_INTERVAL_SECONDS = 25.0


def _refresh_profile_template_bank(
    database_session: Session,
    profile_id: int | None,
) -> dict[str, Any]:
    resolved_profile_id = profile_id
    if resolved_profile_id is None:
        first_profile = database_session.execute(
            select(GameProfile).order_by(GameProfile.id.asc()).limit(1)
        ).scalar_one_or_none()
        resolved_profile_id = first_profile.id if first_profile is not None else None

    template_adapter = get_default_recognition_adapter().template_adapter
    if resolved_profile_id is None:
        return template_adapter.get_template_bank_summary(None)

    verified_samples = list(
        database_session.execute(
            select(LearningSample)
            .where(
                LearningSample.game_profile_id == resolved_profile_id,
                LearningSample.is_verified.is_(True),
                LearningSample.confirmed_number.is_not(None),
            )
            .order_by(LearningSample.verified_at.desc(), LearningSample.id.desc())
        ).scalars().all()
    )
    high_confidence_auto_samples = list(
        database_session.execute(
            select(LearningSample)
            .where(
                LearningSample.game_profile_id == resolved_profile_id,
                LearningSample.is_verified.is_(False),
                LearningSample.confidence > 95.0,
                LearningSample.detected_number.is_not(None),
            )
            .order_by(LearningSample.id.desc())
        ).scalars().all()
    )

    template_entries: list[dict[str, Any]] = []
    for sample in verified_samples:
        template_entries.append(
            {
                "is_verified": True,
                "confirmed_number": sample.confirmed_number,
                "screenshot_path": sample.screenshot_path,
            }
        )
    for sample in high_confidence_auto_samples:
        if sample.is_correct is False:
            continue
        template_entries.append(
            {
                "is_verified": True,
                "confirmed_number": sample.detected_number,
                "screenshot_path": sample.screenshot_path,
            }
        )

    return template_adapter.refresh_profile_templates_from_disk(
        resolved_profile_id,
        template_entries,
        screenshots_directory=get_screenshots_directory(),
    )


def _hydrate_all_profile_template_banks(database_session: Session) -> None:
    template_adapter = get_default_recognition_adapter().template_adapter
    template_adapter.clear_all_profile_templates()
    clear_cached_learned_dolly_color_profiles()
    profiles = list(
        database_session.execute(
            select(GameProfile).order_by(GameProfile.id.asc())
        ).scalars().all()
    )
    for profile in profiles:
        _refresh_profile_template_bank(database_session, profile.id)
        learned_dolly = (profile.recognition_settings or {}).get("learned_dolly_color_profile")
        if isinstance(learned_dolly, dict):
            set_cached_learned_dolly_color_profile(profile.id, learned_dolly)


def _refine_profile_dolly_color_from_sample(
    database_session: Session,
    profile_id: int | None,
    sample_record: LearningSample | None,
) -> dict[str, Any] | None:
    if sample_record is None or sample_record.recognition_method != "dolly_marker_cv":
        return None
    if not sample_record.screenshot_path:
        return None

    resolved_profile_id = profile_id or sample_record.game_profile_id
    if resolved_profile_id is None:
        return None

    screenshot_filename = Path(sample_record.screenshot_path).name
    if not screenshot_filename:
        return None
    screenshot_file_path = get_screenshots_directory() / screenshot_filename
    if not screenshot_file_path.is_file():
        return None

    crop_bgr = cv2.imread(str(screenshot_file_path))
    if crop_bgr is None or crop_bgr.size == 0:
        return None

    sampled_color_profile = learn_dolly_color_profile_from_cell_crop(crop_bgr)
    if sampled_color_profile is None:
        return None

    profile = database_session.get(GameProfile, resolved_profile_id)
    if profile is None:
        return None

    merged_settings = deepcopy(profile.recognition_settings or DEFAULT_ROBRUN_RECOGNITION_SETTINGS)
    updated_learned = merge_learned_dolly_color_profile(
        merged_settings.get("learned_dolly_color_profile"),
        sampled_color_profile,
    )
    merged_settings["learned_dolly_color_profile"] = updated_learned
    profile.recognition_settings = merged_settings
    profile.updated_at = utc_now()
    database_session.commit()
    set_cached_learned_dolly_color_profile(profile.id, updated_learned)
    return updated_learned


async def _refresh_and_broadcast_template_bank(
    database_session: Session,
    profile_id: int | None,
) -> dict[str, Any]:
    summary = _refresh_profile_template_bank(database_session, profile_id)
    await live_event_hub.broadcast_event("template_bank_updated", summary)
    return summary


@asynccontextmanager
async def application_lifespan(_app: FastAPI):
    ensure_storage_directories()
    Base.metadata.create_all(bind=database_connection.database_engine)
    session = database_connection.SessionFactory()
    try:
        seed_default_user_and_robrun_profile(session)
        _hydrate_all_profile_template_banks(session)
    finally:
        session.close()
    try:
        yield
    finally:
        database_connection.database_engine.dispose()


app = FastAPI(
    title="ROULETTE INTELLIGENCE API",
    description="Cloud & Local Live Roulette Recognition, Analytics, Betting, and Continuous Template Learning API",
    version="1.1.0",
    lifespan=application_lifespan,
)


@app.middleware("http")
async def enforce_private_passcode_auth(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)
    if not request.url.path.startswith("/api"):
        return await call_next(request)
    if is_public_api_path(request.url.path):
        return await call_next(request)
    if not is_passcode_auth_enabled():
        request.state.auth_user = "local_operator"
        return await call_next(request)

    is_authorized, auth_payload = check_request_auth_payload(
        request.headers.get("authorization"),
        request.query_params.get("token"),
    )
    if not is_authorized or auth_payload is None:
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required. Sign in with the team passcode."},
        )

    request.state.auth_user = auth_payload["username"]
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_allowed_origins(),
    allow_origin_regex=get_cors_origin_regex(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _build_scope_key(profile_id: int | None, session_id: int | None) -> str:
    return f"profile_{profile_id or 'default'}_session_{session_id or 'default'}"


def _build_screenshot_url(screenshot_path: str | None) -> str | None:
    if not screenshot_path:
        return None
    filename_only = Path(screenshot_path).name
    if not filename_only:
        return None
    return f"/api/screenshots/{filename_only}"


def prune_unverified_screenshots_if_over_cap(
    database_session: Session,
    *,
    protected_filenames: set[str] | None = None,
) -> dict[str, Any]:
    screenshots_directory = get_screenshots_directory()
    if not screenshots_directory.exists():
        return {"pruned_count": 0, "freed_bytes": 0, "remaining_bytes": 0}

    max_storage_mb = get_max_screenshot_storage_mb()
    max_allowed_bytes = int(max_storage_mb * 1024 * 1024)

    screenshot_entries: list[tuple[Path, int, float]] = []
    total_bytes = 0
    for file_path in screenshots_directory.iterdir():
        if not file_path.is_file():
            continue
        try:
            stat_result = file_path.stat()
        except OSError:
            continue
        screenshot_entries.append((file_path, stat_result.st_size, stat_result.st_mtime))
        total_bytes += stat_result.st_size

    if total_bytes <= max_allowed_bytes:
        return {
            "pruned_count": 0,
            "freed_bytes": 0,
            "remaining_bytes": total_bytes,
        }

    verified_paths = database_session.execute(
        select(LearningSample.screenshot_path).where(
            (LearningSample.is_verified.is_(True)) | (LearningSample.confidence > 95.0)
        )
    ).scalars().all()
    protected_set: set[str] = {
        Path(raw_path).name for raw_path in verified_paths if raw_path
    }
    if protected_filenames:
        protected_set.update(protected_filenames)

    screenshot_entries.sort(key=lambda item: (item[2], item[0].name))
    pruned_count = 0
    freed_bytes = 0
    for file_path, file_size, _mtime in screenshot_entries:
        if total_bytes <= max_allowed_bytes:
            break
        if file_path.name in protected_set:
            continue
        try:
            file_path.unlink(missing_ok=True)
            total_bytes -= file_size
            freed_bytes += file_size
            pruned_count += 1
        except OSError:
            continue

    return {
        "pruned_count": pruned_count,
        "freed_bytes": freed_bytes,
        "remaining_bytes": max(0, total_bytes),
    }


def _save_cropped_screenshot_compact(image_bgr: np.ndarray) -> str:
    ensure_storage_directories()
    screenshots_directory = get_screenshots_directory()

    image_to_save = image_bgr
    height, width = image_bgr.shape[:2]
    max_edge = max(height, width)
    if max_edge > MAX_STORED_CROP_EDGE_PX:
        scale_factor = MAX_STORED_CROP_EDGE_PX / float(max_edge)
        resized_width = max(1, int(round(width * scale_factor)))
        resized_height = max(1, int(round(height * scale_factor)))
        image_to_save = cv2.resize(
            image_bgr,
            (resized_width, resized_height),
            interpolation=cv2.INTER_AREA,
        )

    resized_height, resized_width = image_to_save.shape[:2]
    if max(resized_height, resized_width) <= TINY_LOSSLESS_PNG_MAX_EDGE_PX:
        png_ok, png_encoded = cv2.imencode(".png", image_to_save)
        if png_ok and len(png_encoded) <= TINY_LOSSLESS_PNG_MAX_BYTES:
            safe_filename = f"spin_{uuid4().hex}.png"
            (screenshots_directory / safe_filename).write_bytes(png_encoded.tobytes())
            return safe_filename

    jpeg_ok, jpeg_encoded = cv2.imencode(
        ".jpg",
        image_to_save,
        [int(cv2.IMWRITE_JPEG_QUALITY), 82],
    )
    if not jpeg_ok:
        raise HTTPException(status_code=500, detail="Failed to encode compact screenshot image.")

    safe_filename = f"spin_{uuid4().hex}.jpg"
    (screenshots_directory / safe_filename).write_bytes(jpeg_encoded.tobytes())
    return safe_filename


def _parse_bool_flag(raw_value: Any) -> bool:
    if isinstance(raw_value, bool):
        return raw_value
    if raw_value is None:
        return False
    return str(raw_value).strip().lower() in {"1", "true", "yes", "on"}


def _parse_optional_int(raw_value: Any) -> int | None:
    if raw_value is None or str(raw_value).strip() == "":
        return None
    return int(raw_value)


def _parse_optional_crop_bounds(raw_value: Any) -> dict[str, float] | None:
    if raw_value is None:
        return None
    parsed_value = raw_value
    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            return None
        try:
            parsed_value = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="crop_bounds must be valid JSON.") from exc

    if not isinstance(parsed_value, dict):
        raise HTTPException(status_code=400, detail="crop_bounds must be an object with x, y, width, height.")

    try:
        crop_x = float(parsed_value["x"])
        crop_y = float(parsed_value["y"])
        crop_w = float(parsed_value["width"])
        crop_h = float(parsed_value["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail="crop_bounds must contain numeric x, y, width, and height fields.",
        ) from exc

    if not (0.0 <= crop_x <= 1.0 and 0.0 <= crop_y <= 1.0 and 0.0 < crop_w <= 1.0 and 0.0 < crop_h <= 1.0):
        raise HTTPException(
            status_code=400,
            detail="crop_bounds coordinates must be normalized in [0, 1] with positive width and height.",
        )

    return {"x": crop_x, "y": crop_y, "width": crop_w, "height": crop_h}


def _parse_optional_detection_mode(raw_value: Any) -> str | None:
    if raw_value is None:
        return None
    cleaned = str(raw_value).strip().lower()
    if not cleaned:
        return None
    if cleaned not in {"dolly_marker", "ocr_badge"}:
        raise HTTPException(
            status_code=400,
            detail="detection_mode must be 'dolly_marker' or 'ocr_badge'.",
        )
    return cleaned


def _validate_optional_table_quad(raw_quad: Any) -> list[list[float]] | None:
    if raw_quad is None:
        return None
    if not isinstance(raw_quad, list) or len(raw_quad) != 4:
        raise HTTPException(status_code=400, detail="table_quad must contain exactly 4 [x, y] corner points.")
    validated: list[list[float]] = []
    for point in raw_quad:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise HTTPException(status_code=400, detail="Each table_quad corner must be a [x, y] pair.")
        try:
            px = float(point[0])
            py = float(point[1])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="table_quad corner coordinates must be numeric.") from exc
        if not (-0.1 <= px <= 1.1 and -0.1 <= py <= 1.1):
            raise HTTPException(status_code=400, detail="table_quad coordinates must be normalized near [0, 1].")
        validated.append([round(px, 5), round(py, 5)])
    return validated


async def _extract_frame_upload_payload(request: Request) -> dict[str, Any]:
    content_type = (request.headers.get("content-type") or "").lower()

    if "multipart/form-data" in content_type:
        form_data = await request.form()
        cropped_bgr: np.ndarray | None = None
        full_frame_bgr: np.ndarray | None = None

        cropped_upload = form_data.get("file") or form_data.get("cropped_image")
        if cropped_upload is not None and hasattr(cropped_upload, "read"):
            raw_bytes = await cropped_upload.read()
            if len(raw_bytes) > MAX_UPLOAD_IMAGE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Uploaded image exceeds maximum limit of {MAX_UPLOAD_IMAGE_BYTES} bytes.",
                )
            try:
                cropped_bgr = decode_image_bytes_safely(raw_bytes, max_bytes=MAX_UPLOAD_IMAGE_BYTES)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        full_upload = form_data.get("full_frame")
        if full_upload is not None and hasattr(full_upload, "read"):
            full_bytes = await full_upload.read()
            if len(full_bytes) > MAX_UPLOAD_IMAGE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Uploaded full frame exceeds maximum limit of {MAX_UPLOAD_IMAGE_BYTES} bytes.",
                )
            try:
                full_frame_bgr = decode_image_bytes_safely(full_bytes, max_bytes=MAX_UPLOAD_IMAGE_BYTES)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        if cropped_bgr is None and form_data.get("cropped_image_base64"):
            cropped_bgr = _decode_base64_with_limit(str(form_data.get("cropped_image_base64")))
        if full_frame_bgr is None and form_data.get("full_frame_base64"):
            full_frame_bgr = _decode_base64_with_limit(str(form_data.get("full_frame_base64")))

        return {
            "cropped_bgr": cropped_bgr,
            "full_frame_bgr": full_frame_bgr,
            "profile_id": _parse_optional_int(form_data.get("profile_id")),
            "session_id": _parse_optional_int(form_data.get("session_id")),
            "force_capture": _parse_bool_flag(form_data.get("force_capture")),
            "already_cropped": (
                _parse_bool_flag(form_data.get("already_cropped"))
                if form_data.get("already_cropped") is not None
                else None
            ),
            "run_table_analysis": _parse_bool_flag(form_data.get("run_table_analysis")),
            "frame_width": _parse_optional_int(form_data.get("frame_width")),
            "frame_height": _parse_optional_int(form_data.get("frame_height")),
            "crop_bounds": _parse_optional_crop_bounds(form_data.get("crop_bounds")),
            "detection_mode": _parse_optional_detection_mode(form_data.get("detection_mode")),
            "table_quad": _parse_optional_table_quad(form_data.get("table_quad")),
            "zero_column_ratio": _parse_optional_float(form_data.get("zero_column_ratio")),
        }

    try:
        json_body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Request must be JSON or multipart/form-data.") from exc

    if not isinstance(json_body, dict):
        raise HTTPException(status_code=400, detail="JSON body must be an object.")

    cropped_base64 = json_body.get("cropped_image_base64") or json_body.get("image_base64")
    full_base64 = json_body.get("full_frame_base64")

    cropped_bgr = _decode_base64_with_limit(cropped_base64) if cropped_base64 else None
    full_frame_bgr = _decode_base64_with_limit(full_base64) if full_base64 else None

    return {
        "cropped_bgr": cropped_bgr,
        "full_frame_bgr": full_frame_bgr,
        "profile_id": _parse_optional_int(json_body.get("profile_id")),
        "session_id": _parse_optional_int(json_body.get("session_id")),
        "force_capture": _parse_bool_flag(json_body.get("force_capture")),
        "already_cropped": (
            _parse_bool_flag(json_body.get("already_cropped"))
            if "already_cropped" in json_body
            else None
        ),
        "run_table_analysis": _parse_bool_flag(json_body.get("run_table_analysis")),
        "frame_width": _parse_optional_int(json_body.get("frame_width")),
        "frame_height": _parse_optional_int(json_body.get("frame_height")),
        "crop_bounds": _parse_optional_crop_bounds(json_body.get("crop_bounds")),
        "detection_mode": _parse_optional_detection_mode(json_body.get("detection_mode")),
        "table_quad": _parse_optional_table_quad(json_body.get("table_quad")),
        "zero_column_ratio": _parse_optional_float(json_body.get("zero_column_ratio")),
    }


def _parse_optional_float(raw_value: Any) -> float | None:
    if raw_value is None or raw_value == "":
        return None
    try:
        parsed = float(raw_value)
        return parsed if parsed > 0.0 else None
    except (TypeError, ValueError):
        return None


def _parse_optional_table_quad(raw_value: Any) -> list[list[float]] | None:
    if raw_value is None or raw_value == "":
        return None
    parsed = raw_value
    if isinstance(raw_value, str):
        try:
            parsed = json.loads(raw_value)
        except json.JSONDecodeError:
            return None
    if not isinstance(parsed, list) or len(parsed) != 4:
        return None
    quad: list[list[float]] = []
    for corner in parsed:
        if not isinstance(corner, (list, tuple)) or len(corner) != 2:
            return None
        try:
            quad.append([float(corner[0]), float(corner[1])])
        except (TypeError, ValueError):
            return None
    return quad


def _build_effective_profile_for_frame(
    profile: GameProfile | None,
    table_quad_override: list[list[float]] | None,
    zero_column_ratio_override: float | None,
) -> Any:
    if table_quad_override is None and zero_column_ratio_override is None:
        return profile
    merged_settings = deepcopy((profile.recognition_settings if profile else None) or DEFAULT_ROBRUN_RECOGNITION_SETTINGS)
    if table_quad_override is not None:
        merged_settings["table_quad"] = table_quad_override
    if zero_column_ratio_override is not None:
        merged_settings["zero_column_ratio"] = zero_column_ratio_override
    return {
        "id": profile.id if profile else None,
        "name": profile.name if profile else "Live Override Profile",
        "game_identifier": profile.game_identifier if profile else "robrun_roulette",
        "roulette_variant": profile.roulette_variant if profile else "european",
        "screen_width": profile.screen_width if profile else 1280,
        "screen_height": profile.screen_height if profile else 598,
        "region_x": profile.region_x if profile else 0.44,
        "region_y": profile.region_y if profile else 0.14,
        "region_width": profile.region_width if profile else 0.12,
        "region_height": profile.region_height if profile else 0.14,
        "recognition_settings": merged_settings,
    }


def _decode_base64_with_limit(base64_payload: str) -> np.ndarray:
    payload_text = base64_payload.strip()
    if "," in payload_text and payload_text.lower().startswith("data:"):
        payload_text = payload_text.split(",", 1)[1]

    try:
        raw_bytes = base64.b64decode(payload_text, validate=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 image payload.") from exc

    if len(raw_bytes) > MAX_UPLOAD_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded image exceeds maximum limit of {MAX_UPLOAD_IMAGE_BYTES} bytes.",
        )
    try:
        return decode_base64_image_safely(base64_payload, max_bytes=MAX_UPLOAD_IMAGE_BYTES)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _resolve_profile_and_variant(
    database_session: Session,
    profile_id: int | None = None,
    session_id: int | None = None,
) -> tuple[GameProfile | None, str, list[str] | None]:
    profile: GameProfile | None = None
    if profile_id is not None:
        profile = database_session.get(GameProfile, profile_id)
    elif session_id is not None:
        session_row = database_session.get(SessionRecord, session_id)
        if session_row and session_row.game_profile_id:
            profile = database_session.get(GameProfile, session_row.game_profile_id)

    if profile is None:
        profile = database_session.execute(
            select(GameProfile).order_by(GameProfile.id.asc()).limit(1)
        ).scalar_one_or_none()

    if profile is None:
        return None, "european", None

    custom_numbers = (profile.recognition_settings or {}).get("custom_numbers") or None
    return profile, profile.roulette_variant, custom_numbers


def _resolve_active_session(
    database_session: Session,
    session_id: int | None = None,
) -> SessionRecord | None:
    if session_id is not None:
        return database_session.get(SessionRecord, session_id)
    return database_session.execute(
        select(SessionRecord)
        .where(SessionRecord.status == "active")
        .order_by(SessionRecord.started_at.desc(), SessionRecord.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _serialize_spin(
    database_session: Session,
    spin: SpinRecord,
    variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> SpinResponse:
    try:
        classification = classify_roulette_number(
            spin.winning_number,
            roulette_variant=variant,
            custom_numbers=custom_numbers,
        )
    except ValueError:
        classification = classify_roulette_number(
            spin.winning_number,
            roulette_variant="american" if spin.winning_number == "00" else "european",
        )

    confidence: float | None = None
    recognition_method: str | None = None
    screenshot_url: str | None = None
    if spin.recognition_log_id is not None:
        log_row = database_session.get(RecognitionLog, spin.recognition_log_id)
        if log_row is not None:
            confidence = round(log_row.confidence, 2)
            recognition_method = log_row.recognition_method
            screenshot_url = _build_screenshot_url(log_row.screenshot_path)

    return SpinResponse(
        id=spin.id,
        session_id=spin.session_id,
        sequence_number=spin.sequence_number,
        winning_number=spin.winning_number,
        winning_color=spin.winning_color,
        parity=classification["parity"],
        range_group=classification["range_group"],
        dozen=classification["dozen"],
        column=classification["column"],
        detected_at=spin.detected_at,
        verified_at=spin.verified_at,
        verification_status=spin.verification_status,
        recognition_log_id=spin.recognition_log_id,
        confidence=confidence,
        recognition_method=recognition_method,
        screenshot_url=screenshot_url,
    )


def _serialize_session(database_session: Session, session_row: SessionRecord) -> SessionResponse:
    spin_count = (
        database_session.execute(
            select(func.count(SpinRecord.id)).where(SpinRecord.session_id == session_row.id)
        ).scalar_one()
        or 0
    )
    bets = list(
        database_session.execute(
            select(BetRecord).where(BetRecord.session_id == session_row.id)
        ).scalars().all()
    )
    net_profit = round(
        sum(bet.net_profit for bet in bets if bet.status in {"won", "lost"}),
        2,
    )
    return SessionResponse(
        id=session_row.id,
        name=session_row.name,
        game_profile_id=session_row.game_profile_id,
        starting_bankroll=round(session_row.starting_bankroll, 2),
        ending_bankroll=(
            round(session_row.ending_bankroll, 2)
            if session_row.ending_bankroll is not None
            else None
        ),
        currency=session_row.currency,
        session_budget=session_row.session_budget,
        status=session_row.status,
        started_at=session_row.started_at,
        ended_at=session_row.ended_at,
        spin_count=int(spin_count),
        bet_count=len(bets),
        net_profit=net_profit,
    )


def _get_next_sequence_number(database_session: Session, session_id: int) -> int:
    current_max = database_session.execute(
        select(func.max(SpinRecord.sequence_number)).where(SpinRecord.session_id == session_id)
    ).scalar_one_or_none()
    return int(current_max or 0) + 1


def _build_learning_progress_payload(database_session: Session) -> dict[str, Any]:
    all_samples = list(database_session.execute(select(LearningSample)).scalars().all())
    verified_samples = [
        sample
        for sample in all_samples
        if sample.is_verified and sample.confirmed_number is not None and str(sample.confirmed_number).strip() != ""
    ]
    verified_count = len(verified_samples)
    total_samples = len(all_samples)
    unverified_count = total_samples - verified_count
    progress_percent = round(min((verified_count / LEARNING_TARGET_VERIFIED_SPINS) * 100.0, 100.0), 2)

    milestones = [0, 25, 50, 75, 100]
    reached_milestones = [milestone for milestone in milestones if verified_count >= milestone]
    split_counts = {
        "train": sum(1 for sample in verified_samples if sample.dataset_split == "train"),
        "validation": sum(1 for sample in verified_samples if sample.dataset_split == "validation"),
        "test": sum(1 for sample in verified_samples if sample.dataset_split == "test"),
    }

    return {
        "verified_count": verified_count,
        "total_samples": total_samples,
        "unverified_count": unverified_count,
        "target_count": LEARNING_TARGET_VERIFIED_SPINS,
        "progress_percent": progress_percent,
        "milestones": milestones,
        "reached_milestones": reached_milestones,
        "split_counts": split_counts,
        "target_reached": verified_count >= LEARNING_TARGET_VERIFIED_SPINS,
    }


def _verify_learning_sample(
    database_session: Session,
    sample: LearningSample,
    confirmed_number: str,
) -> LearningSample:
    was_already_verified = bool(sample.is_verified and sample.confirmed_number)
    if not was_already_verified:
        existing_verified_count = (
            database_session.execute(
                select(func.count(LearningSample.id)).where(
                    LearningSample.is_verified.is_(True),
                    LearningSample.confirmed_number.is_not(None),
                )
            ).scalar_one()
            or 0
        )
        sample.dataset_split = assign_dataset_split(int(existing_verified_count) + 1)

    sample.confirmed_number = confirmed_number
    sample.is_verified = True
    sample.is_correct = (sample.detected_number or "").strip() == confirmed_number
    sample.verified_at = utc_now()
    return sample


def _serialize_learning_sample(sample: LearningSample) -> dict[str, Any]:
    return {
        "id": sample.id,
        "game_profile_id": sample.game_profile_id,
        "recognition_log_id": sample.recognition_log_id,
        "detected_number": sample.detected_number,
        "confirmed_number": sample.confirmed_number,
        "screenshot_path": Path(sample.screenshot_path).name,
        "screenshot_url": _build_screenshot_url(sample.screenshot_path),
        "confidence": round(sample.confidence, 2),
        "recognition_method": sample.recognition_method,
        "preprocessing_version": sample.preprocessing_version,
        "is_verified": sample.is_verified,
        "is_correct": sample.is_correct,
        "dataset_split": sample.dataset_split,
        "created_at": sample.created_at.isoformat(),
        "verified_at": sample.verified_at.isoformat() if sample.verified_at else None,
    }


def _collect_samples_for_evaluation(database_session: Session) -> list[dict[str, Any]]:
    samples = list(
        database_session.execute(
            select(LearningSample).order_by(LearningSample.created_at.asc(), LearningSample.id.asc())
        ).scalars().all()
    )
    log_ids = [sample.recognition_log_id for sample in samples if sample.recognition_log_id is not None]
    latency_by_log_id: dict[int, float] = {}
    if log_ids:
        logs = list(
            database_session.execute(
                select(RecognitionLog).where(RecognitionLog.id.in_(log_ids))
            ).scalars().all()
        )
        latency_by_log_id = {log.id: log.processing_time_ms for log in logs}

    evaluation_inputs: list[dict[str, Any]] = []
    for sample in samples:
        evaluation_inputs.append(
            {
                "id": sample.id,
                "detected_number": sample.detected_number,
                "confirmed_number": sample.confirmed_number,
                "confidence": sample.confidence,
                "is_verified": sample.is_verified,
                "is_correct": sample.is_correct,
                "dataset_split": sample.dataset_split,
                "processing_time_ms": latency_by_log_id.get(sample.recognition_log_id),
            }
        )
    return evaluation_inputs


# ---------------------------------------------------------------------------
# Health & Safe Static Screenshot Serving
# ---------------------------------------------------------------------------


@app.get("/api/health")
def get_health_status(database_session: Session = Depends(get_database_session)) -> dict[str, Any]:
    active_session = _resolve_active_session(database_session)
    persistence_status = get_storage_persistence_status()
    return {
        "status": "ok",
        "database": "connected",
        "database_scheme": get_database_url().split(":", 1)[0],
        "auth_enabled": is_passcode_auth_enabled(),
        "storage_used_mb": calculate_screenshots_storage_used_mb(),
        "storage_cap_mb": get_max_screenshot_storage_mb(),
        "storage_persistent": persistence_status["storage_persistent"],
        "storage_mode": persistence_status["storage_mode"],
        "storage_warning": persistence_status["storage_warning"],
        "websocket_connections": live_event_hub.connection_count,
        "active_session_id": active_session.id if active_session else None,
    }


@app.get("/api/auth/status")
def get_authentication_status(request: Request) -> dict[str, Any]:
    auth_enabled = is_passcode_auth_enabled()
    if not auth_enabled:
        return {
            "auth_enabled": False,
            "authenticated": True,
            "username": "local_operator",
            "expires_at": None,
        }

    extracted_token = extract_token_from_headers_or_query(
        request.headers.get("authorization"),
        request.query_params.get("token"),
    )
    verified_payload = verify_signed_auth_token(extracted_token)
    if verified_payload is None:
        return {
            "auth_enabled": True,
            "authenticated": False,
            "username": None,
            "expires_at": None,
        }

    return {
        "auth_enabled": True,
        "authenticated": True,
        "username": verified_payload["username"],
        "expires_at": verified_payload["expires_at"],
    }


@app.post("/api/auth/login")
def login_with_private_passcode(
    request_body: PrivatePasscodeLoginRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    auth_enabled = is_passcode_auth_enabled()
    if auth_enabled and not verify_team_passcode(request_body.passcode):
        raise HTTPException(status_code=401, detail="Invalid team passcode.")

    default_username = "team_member" if auth_enabled else "local_operator"
    username = sanitize_display_name(request_body.display_name, default_name=default_username)

    existing_user = database_session.execute(
        select(User).where(User.username == username)
    ).scalar_one_or_none()
    if existing_user is None:
        new_user = User(username=username)
        database_session.add(new_user)
        try:
            database_session.commit()
        except IntegrityError:
            database_session.rollback()

    signed_token, _issued_at, expires_at = create_signed_auth_token(username)
    return {
        "token": signed_token,
        "username": username,
        "auth_enabled": auth_enabled,
        "expires_at": expires_at,
    }


@app.post("/api/auth/logout")
def logout_private_session() -> dict[str, Any]:
    return {
        "status": "logged_out",
        "auth_enabled": is_passcode_auth_enabled(),
    }


@app.get("/api/screenshots/{filename:path}")
def serve_saved_screenshot(filename: str) -> FileResponse:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid screenshot filename.")

    screenshots_directory = get_screenshots_directory().resolve()
    candidate_path = (screenshots_directory / filename).resolve()
    if candidate_path.parent != screenshots_directory:
        raise HTTPException(status_code=400, detail="Path traversal is not permitted.")
    if not candidate_path.is_file():
        raise HTTPException(status_code=404, detail="Screenshot file not found.")

    return FileResponse(path=str(candidate_path))


# ---------------------------------------------------------------------------
# Recognition Endpoints
# ---------------------------------------------------------------------------


@app.post("/api/recognition/process-frame")
async def process_recognition_frame(
    request: Request,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    payload = await _extract_frame_upload_payload(request)
    cropped_bgr: np.ndarray | None = payload["cropped_bgr"]
    full_frame_bgr: np.ndarray | None = payload["full_frame_bgr"]

    if cropped_bgr is None and full_frame_bgr is None:
        raise HTTPException(
            status_code=400,
            detail="Provide a cropped image or full frame via base64 JSON or multipart upload.",
        )

    profile_id = payload["profile_id"]
    session_id = payload["session_id"]
    force_capture = payload["force_capture"]

    profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        profile_id=profile_id,
        session_id=session_id,
    )
    resolved_session = _resolve_active_session(database_session, session_id=session_id)
    effective_profile_id = profile.id if profile else profile_id
    effective_session_id = resolved_session.id if resolved_session else session_id

    scope_key = _build_scope_key(effective_profile_id, effective_session_id)
    settings = (profile.recognition_settings if profile else None) or DEFAULT_ROBRUN_RECOGNITION_SETTINGS
    detector = spin_lifecycle_registry.get_or_create(
        scope_key,
        stability_frames=int(settings.get("stability_frames", 3)),
        duplicate_diff_threshold=float(settings.get("duplicate_diff_threshold", 0.08)),
        min_spin_cooldown_seconds=float(settings.get("min_spin_cooldown_seconds", 2.0)),
    )

    source_frame_size = None
    if payload["frame_width"] and payload["frame_height"]:
        source_frame_size = (payload["frame_width"], payload["frame_height"])
    elif full_frame_bgr is not None:
        source_frame_size = (int(full_frame_bgr.shape[1]), int(full_frame_bgr.shape[0]))

    requested_crop_bounds = payload["crop_bounds"]
    requested_detection_mode = payload["detection_mode"]
    profile_detection_mode = str(settings.get("detection_mode") or "ocr_badge").strip().lower()
    is_dolly_full_frame_mode = (
        requested_detection_mode == "dolly_marker"
        or (requested_detection_mode is None and profile_detection_mode == "dolly_marker")
    )

    table_analysis: dict[str, Any] | None = None
    if full_frame_bgr is not None and (payload["run_table_analysis"] or not is_dolly_full_frame_mode):
        previous_full_frame = previous_full_frames_by_scope.get(scope_key)
        table_analysis = analyze_robrun_table_frame(
            full_frame_bgr,
            game_profile=profile,
            previous_frame_bgr=previous_full_frame,
        )
        previous_full_frames_by_scope[scope_key] = full_frame_bgr.copy()

    effective_profile_for_vision = _build_effective_profile_for_frame(
        profile,
        payload["table_quad"],
        payload["zero_column_ratio"],
    )

    if cropped_bgr is not None:
        already_cropped = True if payload["already_cropped"] is None else payload["already_cropped"]
        recognition_result = recognize_result(
            cropped_bgr,
            game_profile=effective_profile_for_vision,
            already_cropped=already_cropped,
            source_frame_size=source_frame_size,
            crop_bounds=requested_crop_bounds,
            detection_mode=requested_detection_mode,
            return_cell_crop=True,
        )
        dolly_cell_crop_bgr = recognition_result.pop("cell_crop_bgr", None)
        region_image_for_storage = (
            dolly_cell_crop_bgr if dolly_cell_crop_bgr is not None else cropped_bgr
        )
    elif is_dolly_full_frame_mode:
        assert full_frame_bgr is not None
        recognition_result = recognize_result(
            full_frame_bgr,
            game_profile=effective_profile_for_vision,
            already_cropped=False,
            source_frame_size=source_frame_size,
            crop_bounds=requested_crop_bounds,
            detection_mode="dolly_marker",
            return_cell_crop=True,
        )
        dolly_cell_crop_bgr = recognition_result.pop("cell_crop_bgr", None)
        region_image_for_storage = (
            dolly_cell_crop_bgr if dolly_cell_crop_bgr is not None else full_frame_bgr
        )
    else:
        assert table_analysis is not None
        recognition_result = table_analysis["winning_number"]
        region_image_for_storage = full_frame_bgr

    if force_capture:
        lifecycle_decision = detector.force_capture(
            recognition_result,
            region_image_bgr=region_image_for_storage,
        )
    else:
        lifecycle_decision = detector.process_frame(
            recognition_result,
            region_image_bgr=region_image_for_storage,
            table_analysis=table_analysis,
        )

    recorded_spin_response: SpinResponse | None = None
    recognition_log_id: int | None = None
    learning_sample_id: int | None = None
    screenshot_url: str | None = None
    template_bank_summary: dict[str, Any] | None = None

    should_persist = bool(
        lifecycle_decision["should_record_spin"] or lifecycle_decision["requires_confirmation"]
    )

    if should_persist and lifecycle_decision["detected_number"] is not None:
        saved_filename = _save_cropped_screenshot_compact(region_image_for_storage)
        screenshot_url = _build_screenshot_url(saved_filename)

        compact_table_metadata = None
        if table_analysis is not None:
            compact_table_metadata = {
                "countdown_seconds": table_analysis["countdown_timer"]["seconds"],
                "total_bet_amount": table_analysis["total_bet"]["amount"],
                "betting_phase": table_analysis["betting_phase"],
                "chip_count": table_analysis["chips"]["count"],
                "occupied_grid_numbers": table_analysis["betting_grid"]["occupied_numbers"],
            }

        recognition_log = RecognitionLog(
            game_profile_id=effective_profile_id,
            detected_number=recognition_result["detected_number"],
            confidence=float(recognition_result["confidence"]),
            recognition_method=str(recognition_result["recognition_method"]),
            processing_time_ms=float(recognition_result["processing_time_ms"]),
            screenshot_path=saved_filename,
            preprocessing_version=str(recognition_result["preprocessing_version"]),
            validation_status=str(recognition_result["validation_status"]),
            raw_text=str(recognition_result.get("raw_text", "")),
            table_metadata=compact_table_metadata,
        )
        database_session.add(recognition_log)
        database_session.flush()
        recognition_log_id = recognition_log.id

        # Learning samples always begin unverified until the operator explicitly confirms or corrects.
        learning_sample = LearningSample(
            game_profile_id=effective_profile_id,
            recognition_log_id=recognition_log.id,
            detected_number=recognition_result["detected_number"],
            confirmed_number=None,
            screenshot_path=saved_filename,
            confidence=float(recognition_result["confidence"]),
            recognition_method=str(recognition_result["recognition_method"]),
            preprocessing_version=str(recognition_result["preprocessing_version"]),
            is_verified=False,
            is_correct=None,
            dataset_split="train",
        )
        database_session.add(learning_sample)
        database_session.flush()
        learning_sample_id = learning_sample.id

        if resolved_session is not None:
            classification = classify_roulette_number(
                lifecycle_decision["detected_number"],
                roulette_variant=variant,
                custom_numbers=custom_numbers,
            )
            verification_status = (
                "auto_verified" if lifecycle_decision["should_record_spin"] else "pending"
            )
            spin_record = SpinRecord(
                session_id=resolved_session.id,
                sequence_number=_get_next_sequence_number(database_session, resolved_session.id),
                winning_number=classification["number"],
                winning_color=classification["color"],
                verified_at=utc_now() if verification_status == "auto_verified" else None,
                verification_status=verification_status,
                recognition_log_id=recognition_log.id,
            )
            database_session.add(spin_record)
            database_session.commit()
            database_session.refresh(spin_record)

            if verification_status == "auto_verified":
                detector.mark_result_recorded(confirmed_number=spin_record.winning_number)
                if str(recognition_result.get("recognition_method", "")) == "dolly_marker_cv":
                    _refine_profile_dolly_color_from_sample(
                        database_session,
                        profile_id=effective_profile_id,
                        sample_record=learning_sample,
                    )

            recorded_spin_response = _serialize_spin(
                database_session,
                spin_record,
                variant=variant,
                custom_numbers=custom_numbers,
            )
            await live_event_hub.broadcast_event(
                "new_spin",
                {
                    "spin": recorded_spin_response.model_dump(mode="json"),
                    "learning_sample_id": learning_sample_id,
                    "requires_confirmation": lifecycle_decision["requires_confirmation"],
                },
            )
        else:
            database_session.commit()

        prune_unverified_screenshots_if_over_cap(
            database_session,
            protected_filenames={saved_filename},
        )

        if float(recognition_result["confidence"]) > 95.0 and recognition_result.get("detected_number"):
            template_bank_summary = await _refresh_and_broadcast_template_bank(
                database_session,
                profile_id=effective_profile_id,
            )

    response_payload = {
        "recognition": recognition_result,
        "lifecycle_decision": lifecycle_decision,
        "detector_status": detector.get_status(),
        "table_analysis": table_analysis,
        "recognition_log_id": recognition_log_id,
        "learning_sample_id": learning_sample_id,
        "screenshot_url": screenshot_url,
        "spin": recorded_spin_response.model_dump(mode="json") if recorded_spin_response else None,
        "template_bank": template_bank_summary,
    }

    await live_event_hub.broadcast_event(
        "recognition_update",
        {
            "scope_key": scope_key,
            "recognition": recognition_result,
            "lifecycle_decision": lifecycle_decision,
            "detector_state": detector.detector_state,
            "lifecycle_state": detector.lifecycle_state,
            "table_summary": (
                {
                    "countdown_seconds": table_analysis["countdown_timer"]["seconds"],
                    "total_bet_amount": table_analysis["total_bet"]["amount"],
                    "betting_phase": table_analysis["betting_phase"],
                    "chip_count": table_analysis["chips"]["count"],
                }
                if table_analysis
                else None
            ),
        },
    )

    if recognition_result["validation_status"] in {"ocr_unavailable", "chip_occluded", "out_of_range"}:
        await live_event_hub.broadcast_event(
            "recognition_error",
            {
                "validation_status": recognition_result["validation_status"],
                "warnings": recognition_result.get("warnings", []),
                "raw_text": recognition_result.get("raw_text", ""),
            },
        )

    return response_payload


@app.post("/api/recognition/confirm")
async def confirm_recognition_result(
    request_body: RecognitionConfirmRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    spin_record: SpinRecord | None = None
    sample_record: LearningSample | None = None

    if request_body.spin_id is not None:
        spin_record = database_session.get(SpinRecord, request_body.spin_id)
        if spin_record is None:
            raise HTTPException(status_code=404, detail="Spin not found.")

    if request_body.learning_sample_id is not None:
        sample_record = database_session.get(LearningSample, request_body.learning_sample_id)
        if sample_record is None:
            raise HTTPException(status_code=404, detail="Learning sample not found.")

    log_id = (
        request_body.recognition_log_id
        or (spin_record.recognition_log_id if spin_record else None)
        or (sample_record.recognition_log_id if sample_record else None)
    )

    if spin_record is None and log_id is not None:
        spin_record = database_session.execute(
            select(SpinRecord).where(SpinRecord.recognition_log_id == log_id).limit(1)
        ).scalar_one_or_none()

    if sample_record is None and log_id is not None:
        sample_record = database_session.execute(
            select(LearningSample).where(LearningSample.recognition_log_id == log_id).limit(1)
        ).scalar_one_or_none()

    if spin_record is None and sample_record is None:
        raise HTTPException(
            status_code=400,
            detail="Provide a valid spin_id, learning_sample_id, or recognition_log_id to confirm.",
        )

    confirmed_number = (
        spin_record.winning_number
        if spin_record is not None
        else (sample_record.detected_number if sample_record else None)
    )
    if not confirmed_number:
        raise HTTPException(status_code=400, detail="No detected number available to confirm.")

    if spin_record is not None:
        spin_record.verification_status = "user_confirmed"
        spin_record.verified_at = utc_now()

    if sample_record is not None:
        _verify_learning_sample(database_session, sample_record, confirmed_number)

    database_session.commit()

    session_id_for_scope = spin_record.session_id if spin_record else request_body.session_id
    profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        profile_id=sample_record.game_profile_id if sample_record else None,
        session_id=session_id_for_scope,
    )
    scope_key = _build_scope_key(profile.id if profile else None, session_id_for_scope)
    detector = spin_lifecycle_registry.get_or_create(scope_key)
    detector.mark_result_recorded(confirmed_number=confirmed_number)

    serialized_spin = (
        _serialize_spin(database_session, spin_record, variant=variant, custom_numbers=custom_numbers).model_dump(mode="json")
        if spin_record is not None
        else None
    )
    progress = _build_learning_progress_payload(database_session)
    _refine_profile_dolly_color_from_sample(
        database_session,
        profile_id=profile.id if profile else None,
        sample_record=sample_record,
    )
    template_bank_summary = await _refresh_and_broadcast_template_bank(
        database_session,
        profile_id=profile.id if profile else None,
    )

    if serialized_spin is not None:
        await live_event_hub.broadcast_event("spin_updated", {"spin": serialized_spin})
    await live_event_hub.broadcast_event("dataset_progress", progress)

    return {
        "status": "confirmed",
        "confirmed_number": confirmed_number,
        "spin": serialized_spin,
        "learning_sample": _serialize_learning_sample(sample_record) if sample_record else None,
        "learning_progress": progress,
        "template_bank": template_bank_summary,
    }


@app.post("/api/recognition/correct")
async def correct_recognition_result(
    request_body: RecognitionCorrectRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    spin_record: SpinRecord | None = None
    sample_record: LearningSample | None = None

    if request_body.spin_id is not None:
        spin_record = database_session.get(SpinRecord, request_body.spin_id)
        if spin_record is None:
            raise HTTPException(status_code=404, detail="Spin not found.")

    if request_body.learning_sample_id is not None:
        sample_record = database_session.get(LearningSample, request_body.learning_sample_id)
        if sample_record is None:
            raise HTTPException(status_code=404, detail="Learning sample not found.")

    log_id = (
        request_body.recognition_log_id
        or (spin_record.recognition_log_id if spin_record else None)
        or (sample_record.recognition_log_id if sample_record else None)
    )

    if spin_record is None and log_id is not None:
        spin_record = database_session.execute(
            select(SpinRecord).where(SpinRecord.recognition_log_id == log_id).limit(1)
        ).scalar_one_or_none()

    if sample_record is None and log_id is not None:
        sample_record = database_session.execute(
            select(LearningSample).where(LearningSample.recognition_log_id == log_id).limit(1)
        ).scalar_one_or_none()

    session_id_for_scope = spin_record.session_id if spin_record else request_body.session_id
    profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        profile_id=sample_record.game_profile_id if sample_record else None,
        session_id=session_id_for_scope,
    )

    try:
        classification = classify_roulette_number(
            request_body.corrected_number,
            roulette_variant=variant,
            custom_numbers=custom_numbers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    canonical_number = classification["number"]

    if spin_record is not None:
        spin_record.winning_number = canonical_number
        spin_record.winning_color = classification["color"]
        spin_record.verification_status = "user_corrected"
        spin_record.verified_at = utc_now()
    elif session_id_for_scope is not None:
        target_session = database_session.get(SessionRecord, session_id_for_scope)
        if target_session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        spin_record = SpinRecord(
            session_id=target_session.id,
            sequence_number=_get_next_sequence_number(database_session, target_session.id),
            winning_number=canonical_number,
            winning_color=classification["color"],
            verification_status="user_corrected",
            verified_at=utc_now(),
            recognition_log_id=log_id,
        )
        database_session.add(spin_record)
        database_session.flush()

    if sample_record is not None:
        _verify_learning_sample(database_session, sample_record, canonical_number)

    database_session.commit()

    resettled_bet_count = 0
    if spin_record is not None:
        database_session.refresh(spin_record)
        resettled_bet_count = resettle_bets_linked_to_spin(database_session, spin_record)

    scope_key = _build_scope_key(profile.id if profile else None, session_id_for_scope)
    detector = spin_lifecycle_registry.get_or_create(scope_key)
    detector.mark_result_recorded(confirmed_number=canonical_number)

    serialized_spin = (
        _serialize_spin(database_session, spin_record, variant=variant, custom_numbers=custom_numbers).model_dump(mode="json")
        if spin_record is not None
        else None
    )
    progress = _build_learning_progress_payload(database_session)
    _refine_profile_dolly_color_from_sample(
        database_session,
        profile_id=profile.id if profile else None,
        sample_record=sample_record,
    )
    template_bank_summary = await _refresh_and_broadcast_template_bank(
        database_session,
        profile_id=profile.id if profile else None,
    )

    if serialized_spin is not None:
        await live_event_hub.broadcast_event("spin_updated", {"spin": serialized_spin})
    await live_event_hub.broadcast_event("dataset_progress", progress)

    return {
        "status": "corrected",
        "corrected_number": canonical_number,
        "resettled_bet_count": resettled_bet_count,
        "spin": serialized_spin,
        "learning_sample": _serialize_learning_sample(sample_record) if sample_record else None,
        "learning_progress": progress,
        "template_bank": template_bank_summary,
    }


@app.get("/api/recognition/status")
def get_recognition_status(
    profile_id: int | None = Query(default=None),
    session_id: int | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    scope_key = _build_scope_key(profile_id, session_id)
    detector = spin_lifecycle_registry.get_or_create(scope_key)
    latest_log = database_session.execute(
        select(RecognitionLog).order_by(RecognitionLog.created_at.desc(), RecognitionLog.id.desc()).limit(1)
    ).scalar_one_or_none()

    latest_log_payload = None
    if latest_log is not None:
        latest_log_payload = {
            "id": latest_log.id,
            "detected_number": latest_log.detected_number,
            "confidence": round(latest_log.confidence, 2),
            "recognition_method": latest_log.recognition_method,
            "processing_time_ms": round(latest_log.processing_time_ms, 2),
            "validation_status": latest_log.validation_status,
            "screenshot_url": _build_screenshot_url(latest_log.screenshot_path),
            "created_at": latest_log.created_at.isoformat(),
        }

    return {
        "scope_key": scope_key,
        "detector_status": detector.get_status(),
        "all_scopes": spin_lifecycle_registry.get_all_statuses(),
        "latest_recognition_log": latest_log_payload,
        "websocket_connections": live_event_hub.connection_count,
    }


@app.post("/api/recognition/test-crop")
async def test_recognition_crop(
    request: Request,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    payload = await _extract_frame_upload_payload(request)
    cropped_bgr: np.ndarray | None = payload["cropped_bgr"]
    full_frame_bgr: np.ndarray | None = payload["full_frame_bgr"]

    if cropped_bgr is None and full_frame_bgr is None:
        raise HTTPException(
            status_code=400,
            detail="Provide a cropped image or full frame to test recognition.",
        )

    profile, _variant, _custom = _resolve_profile_and_variant(
        database_session,
        profile_id=payload["profile_id"],
        session_id=payload["session_id"],
    )

    source_frame_size = None
    if payload["frame_width"] and payload["frame_height"]:
        source_frame_size = (payload["frame_width"], payload["frame_height"])
    elif full_frame_bgr is not None:
        source_frame_size = (int(full_frame_bgr.shape[1]), int(full_frame_bgr.shape[0]))

    settings = (profile.recognition_settings if profile else None) or DEFAULT_ROBRUN_RECOGNITION_SETTINGS
    requested_crop_bounds = payload["crop_bounds"]
    requested_detection_mode = payload["detection_mode"]
    profile_detection_mode = str(settings.get("detection_mode") or "ocr_badge").strip().lower()
    is_dolly_full_frame_mode = (
        requested_detection_mode == "dolly_marker"
        or (requested_detection_mode is None and profile_detection_mode == "dolly_marker")
    )

    table_analysis = None
    if full_frame_bgr is not None and (
        payload["run_table_analysis"] or (cropped_bgr is None and not is_dolly_full_frame_mode)
    ):
        table_analysis = analyze_robrun_table_frame(full_frame_bgr, game_profile=profile)

    effective_profile_for_vision = _build_effective_profile_for_frame(
        profile,
        payload["table_quad"],
        payload["zero_column_ratio"],
    )

    if cropped_bgr is not None:
        already_cropped = True if payload["already_cropped"] is None else payload["already_cropped"]
        recognition_result = recognize_result(
            cropped_bgr,
            game_profile=effective_profile_for_vision,
            already_cropped=already_cropped,
            source_frame_size=source_frame_size,
            crop_bounds=requested_crop_bounds,
            detection_mode=requested_detection_mode,
        )
    elif is_dolly_full_frame_mode:
        assert full_frame_bgr is not None
        recognition_result = recognize_result(
            full_frame_bgr,
            game_profile=effective_profile_for_vision,
            already_cropped=False,
            source_frame_size=source_frame_size,
            crop_bounds=requested_crop_bounds,
            detection_mode="dolly_marker",
        )
    else:
        assert table_analysis is not None
        recognition_result = table_analysis["winning_number"]

    recognition_result.pop("cell_crop_bgr", None)

    return {
        "recognition": recognition_result,
        "table_analysis": table_analysis,
        "profile_id": profile.id if profile else None,
    }


@app.post("/api/recognition/reset-state")
async def reset_recognition_state(
    request_body: RecognitionResetRequest | None = None,
) -> dict[str, Any]:
    if request_body and (request_body.profile_id is not None or request_body.session_id is not None):
        scope_key = _build_scope_key(request_body.profile_id, request_body.session_id)
        status_snapshot = spin_lifecycle_registry.reset(scope_key, reason="api_reset")
        previous_full_frames_by_scope.pop(scope_key, None)
        await live_event_hub.broadcast_event(
            "monitoring_status",
            {"scope_key": scope_key, "reset": True, "detector_status": status_snapshot},
        )
        return {"status": "reset", "scope_key": scope_key, "detector_status": status_snapshot}

    reset_scopes: dict[str, Any] = {}
    for existing_scope in list(spin_lifecycle_registry.get_all_statuses().keys()):
        reset_scopes[existing_scope] = spin_lifecycle_registry.reset(existing_scope, reason="api_reset_all")
    previous_full_frames_by_scope.clear()
    await live_event_hub.broadcast_event(
        "monitoring_status",
        {"scope_key": "all", "reset": True, "scopes": reset_scopes},
    )
    return {"status": "reset", "scopes": reset_scopes}


# ---------------------------------------------------------------------------
# Game Profiles CRUD
# ---------------------------------------------------------------------------


@app.get("/api/profiles", response_model=list[GameProfileResponse])
def list_game_profiles(database_session: Session = Depends(get_database_session)) -> list[GameProfile]:
    return list(
        database_session.execute(
            select(GameProfile).order_by(GameProfile.id.asc())
        ).scalars().all()
    )


@app.post("/api/profiles", response_model=GameProfileResponse, status_code=201)
def create_game_profile(
    request_body: GameProfileCreateRequest,
    database_session: Session = Depends(get_database_session),
) -> GameProfile:
    merged_settings = deepcopy(DEFAULT_ROBRUN_RECOGNITION_SETTINGS)
    if request_body.recognition_settings:
        merged_settings.update(request_body.recognition_settings)
    regions = dict(merged_settings.get("regions") or {})
    regions["winning_number"] = {
        "x": request_body.region_x,
        "y": request_body.region_y,
        "width": request_body.region_width,
        "height": request_body.region_height,
    }
    merged_settings["regions"] = regions

    profile = GameProfile(
        name=request_body.name.strip(),
        game_identifier=request_body.game_identifier.strip(),
        roulette_variant=request_body.roulette_variant,
        screen_width=request_body.screen_width,
        screen_height=request_body.screen_height,
        region_x=request_body.region_x,
        region_y=request_body.region_y,
        region_width=request_body.region_width,
        region_height=request_body.region_height,
        display_format=request_body.display_format,
        recognition_settings=merged_settings,
        calibration_status=request_body.calibration_status,
    )
    database_session.add(profile)
    try:
        database_session.commit()
    except IntegrityError as exc:
        database_session.rollback()
        raise HTTPException(status_code=409, detail="A profile with this name already exists.") from exc

    database_session.refresh(profile)
    return profile


@app.get("/api/profiles/{profile_id}", response_model=GameProfileResponse)
def get_game_profile(
    profile_id: int,
    database_session: Session = Depends(get_database_session),
) -> GameProfile:
    profile = database_session.get(GameProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Game profile not found.")
    return profile


@app.put("/api/profiles/{profile_id}", response_model=GameProfileResponse)
def update_game_profile(
    profile_id: int,
    request_body: GameProfileUpdateRequest,
    database_session: Session = Depends(get_database_session),
) -> GameProfile:
    profile = database_session.get(GameProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Game profile not found.")

    update_fields = request_body.model_dump(exclude_unset=True)
    incoming_settings = update_fields.pop("recognition_settings", None)

    for field_name, value in update_fields.items():
        setattr(profile, field_name, value)

    merged_settings = deepcopy(profile.recognition_settings or DEFAULT_ROBRUN_RECOGNITION_SETTINGS)
    if incoming_settings is not None:
        for key, value in incoming_settings.items():
            if isinstance(value, dict) and isinstance(merged_settings.get(key), dict):
                merged_settings[key] = {**merged_settings[key], **value}
            else:
                merged_settings[key] = value

    regions = dict(merged_settings.get("regions") or {})
    if any(field in update_fields for field in ("region_x", "region_y", "region_width", "region_height")):
        regions["winning_number"] = {
            "x": profile.region_x,
            "y": profile.region_y,
            "width": profile.region_width,
            "height": profile.region_height,
        }
    elif isinstance(regions.get("winning_number"), dict):
        win_region = regions["winning_number"]
        profile.region_x = float(win_region.get("x", profile.region_x))
        profile.region_y = float(win_region.get("y", profile.region_y))
        profile.region_width = float(win_region.get("width", profile.region_width))
        profile.region_height = float(win_region.get("height", profile.region_height))

    merged_settings["regions"] = regions
    profile.recognition_settings = merged_settings
    profile.updated_at = utc_now()

    try:
        database_session.commit()
    except IntegrityError as exc:
        database_session.rollback()
        raise HTTPException(status_code=409, detail="A profile with this name already exists.") from exc

    database_session.refresh(profile)
    return profile


@app.delete("/api/profiles/{profile_id}")
def delete_game_profile(
    profile_id: int,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    profile = database_session.get(GameProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Game profile not found.")
    database_session.delete(profile)
    database_session.commit()
    return {"status": "deleted", "profile_id": profile_id}


@app.post("/api/profiles/{profile_id}/remember-screen-layout")
def remember_profile_screen_layout(
    profile_id: int,
    request_body: RememberScreenLayoutRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    profile = database_session.get(GameProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Game profile not found.")

    layout_key = f"{request_body.screen_width}x{request_body.screen_height}"
    aspect_ratio = round(request_body.screen_width / float(request_body.screen_height), 4)
    cleaned_source_label = (
        request_body.source_label.strip()
        if isinstance(request_body.source_label, str) and request_body.source_label.strip()
        else None
    )

    merged_settings = deepcopy(profile.recognition_settings or DEFAULT_ROBRUN_RECOGNITION_SETTINGS)
    validated_table_quad = _validate_optional_table_quad(request_body.table_quad)
    effective_table_quad = (
        validated_table_quad
        if validated_table_quad is not None
        else normalize_table_quad(merged_settings.get("table_quad") or DEFAULT_ROBRUN_TABLE_QUAD)
    )
    effective_zero_column_ratio = (
        float(request_body.zero_column_ratio)
        if request_body.zero_column_ratio is not None
        else float(merged_settings.get("zero_column_ratio", DEFAULT_ZERO_COLUMN_RATIO))
    )
    effective_detection_mode = (
        request_body.detection_mode
        if request_body.detection_mode is not None
        else str(merged_settings.get("detection_mode") or "dolly_marker")
    )

    effective_region_x = request_body.region_x if request_body.region_x is not None else profile.region_x
    effective_region_y = request_body.region_y if request_body.region_y is not None else profile.region_y
    effective_region_width = (
        request_body.region_width if request_body.region_width is not None else profile.region_width
    )
    effective_region_height = (
        request_body.region_height if request_body.region_height is not None else profile.region_height
    )

    layout_entry = {
        "layout_key": layout_key,
        "screen_width": request_body.screen_width,
        "screen_height": request_body.screen_height,
        "aspect_ratio": aspect_ratio,
        "region_x": effective_region_x,
        "region_y": effective_region_y,
        "region_width": effective_region_width,
        "region_height": effective_region_height,
        "secondary_regions": request_body.secondary_regions or {},
        "table_quad": effective_table_quad,
        "zero_column_ratio": effective_zero_column_ratio,
        "detection_mode": effective_detection_mode,
        "source_label": cleaned_source_label,
        "updated_at": utc_now().isoformat(),
    }

    learned_layouts = dict(merged_settings.get("learned_screen_layouts") or {})
    learned_layouts[layout_key] = layout_entry
    merged_settings["learned_screen_layouts"] = learned_layouts
    merged_settings["table_quad"] = effective_table_quad
    merged_settings["zero_column_ratio"] = effective_zero_column_ratio
    merged_settings["detection_mode"] = effective_detection_mode

    regions = dict(merged_settings.get("regions") or {})
    regions["winning_number"] = {
        "x": effective_region_x,
        "y": effective_region_y,
        "width": effective_region_width,
        "height": effective_region_height,
    }
    if isinstance(request_body.secondary_regions, dict):
        for region_name, region_box in request_body.secondary_regions.items():
            if region_name != "winning_number" and isinstance(region_box, dict):
                regions[region_name] = region_box
    merged_settings["regions"] = regions

    profile.screen_width = request_body.screen_width
    profile.screen_height = request_body.screen_height
    profile.region_x = effective_region_x
    profile.region_y = effective_region_y
    profile.region_width = effective_region_width
    profile.region_height = effective_region_height
    profile.calibration_status = "calibrated"
    profile.recognition_settings = merged_settings
    profile.updated_at = utc_now()

    database_session.commit()
    database_session.refresh(profile)

    return {
        "status": "remembered",
        "profile_id": profile.id,
        "layout_key": layout_key,
        "layout": layout_entry,
        "remembered_count": len(learned_layouts),
        "profile": GameProfileResponse.model_validate(profile).model_dump(mode="json"),
    }


@app.get("/api/profiles/{profile_id}/match-screen-layout")
def match_profile_screen_layout(
    profile_id: int,
    width: int = Query(ge=100, le=10000),
    height: int = Query(ge=100, le=10000),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    profile = database_session.get(GameProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Game profile not found.")

    settings = profile.recognition_settings or {}
    learned_layouts = settings.get("learned_screen_layouts")
    requested_key = f"{width}x{height}"
    requested_ratio = width / float(height)
    requested_area = width * height
    profile_table_quad = normalize_table_quad(settings.get("table_quad") or DEFAULT_ROBRUN_TABLE_QUAD)
    profile_zero_ratio = float(settings.get("zero_column_ratio", DEFAULT_ZERO_COLUMN_RATIO))
    profile_detection_mode = str(settings.get("detection_mode") or "dolly_marker")

    def _enrich_layout_with_dolly_fields(raw_layout: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(raw_layout)
        enriched.setdefault("table_quad", profile_table_quad)
        enriched.setdefault("zero_column_ratio", profile_zero_ratio)
        enriched.setdefault("detection_mode", profile_detection_mode)
        return enriched

    if isinstance(learned_layouts, dict) and requested_key in learned_layouts:
        exact_layout = learned_layouts[requested_key]
        if isinstance(exact_layout, dict):
            return {
                "matched": True,
                "match_type": "exact",
                "profile_id": profile.id,
                "requested_width": width,
                "requested_height": height,
                "layout": _enrich_layout_with_dolly_fields(exact_layout),
            }

    best_ratio_match: dict[str, Any] | None = None
    best_ratio_rank: tuple[float, int] | None = None
    if isinstance(learned_layouts, dict):
        for candidate_layout in learned_layouts.values():
            if not isinstance(candidate_layout, dict):
                continue
            cand_w = int(candidate_layout.get("screen_width") or 0)
            cand_h = int(candidate_layout.get("screen_height") or 0)
            if cand_w <= 0 or cand_h <= 0:
                continue
            cand_ratio = cand_w / float(cand_h)
            relative_ratio_diff = abs(cand_ratio - requested_ratio) / requested_ratio
            if relative_ratio_diff <= 0.08:
                area_distance = abs((cand_w * cand_h) - requested_area)
                rank = (relative_ratio_diff, area_distance)
                if best_ratio_rank is None or rank < best_ratio_rank:
                    best_ratio_rank = rank
                    best_ratio_match = candidate_layout

    if best_ratio_match is not None:
        return {
            "matched": True,
            "match_type": "aspect_ratio",
            "profile_id": profile.id,
            "requested_width": width,
            "requested_height": height,
            "layout": _enrich_layout_with_dolly_fields(best_ratio_match),
        }

    regions_map = settings.get("regions") if isinstance(settings.get("regions"), dict) else {}
    default_secondary_regions = {
        region_name: region_box
        for region_name, region_box in regions_map.items()
        if region_name != "winning_number"
    }
    default_layout = {
        "layout_key": f"{profile.screen_width}x{profile.screen_height}",
        "screen_width": profile.screen_width,
        "screen_height": profile.screen_height,
        "aspect_ratio": round(profile.screen_width / float(max(1, profile.screen_height)), 4),
        "region_x": profile.region_x,
        "region_y": profile.region_y,
        "region_width": profile.region_width,
        "region_height": profile.region_height,
        "secondary_regions": default_secondary_regions,
        "table_quad": profile_table_quad,
        "zero_column_ratio": profile_zero_ratio,
        "detection_mode": profile_detection_mode,
        "source_label": None,
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }
    return {
        "matched": False,
        "match_type": "default",
        "profile_id": profile.id,
        "requested_width": width,
        "requested_height": height,
        "layout": default_layout,
    }


# ---------------------------------------------------------------------------
# Sessions Lifecycle
# ---------------------------------------------------------------------------


@app.get("/api/sessions", response_model=list[SessionResponse])
def list_sessions(database_session: Session = Depends(get_database_session)) -> list[SessionResponse]:
    sessions = list(
        database_session.execute(
            select(SessionRecord).order_by(SessionRecord.started_at.desc(), SessionRecord.id.desc())
        ).scalars().all()
    )
    return [_serialize_session(database_session, item) for item in sessions]


@app.post("/api/sessions", response_model=SessionResponse, status_code=201)
async def create_session(
    request_body: SessionCreateRequest,
    database_session: Session = Depends(get_database_session),
) -> SessionResponse:
    if request_body.game_profile_id is not None:
        profile = database_session.get(GameProfile, request_body.game_profile_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Selected game profile not found.")

    session_row = SessionRecord(
        name=request_body.name.strip(),
        game_profile_id=request_body.game_profile_id,
        starting_bankroll=round(request_body.starting_bankroll, 2),
        ending_bankroll=round(request_body.starting_bankroll, 2),
        currency=request_body.currency.strip().upper(),
        session_budget=(
            round(request_body.session_budget, 2) if request_body.session_budget is not None else None
        ),
        status="active",
    )
    database_session.add(session_row)
    database_session.flush()

    ensure_initial_starting_balance_if_empty(
        database_session,
        session_id=session_row.id,
        starting_bankroll=session_row.starting_bankroll,
    )
    database_session.commit()
    database_session.refresh(session_row)

    response = _serialize_session(database_session, session_row)
    await live_event_hub.broadcast_event("session_updated", response.model_dump(mode="json"))
    return response


@app.get("/api/sessions/{session_id}", response_model=SessionResponse)
def get_session(
    session_id: int,
    database_session: Session = Depends(get_database_session),
) -> SessionResponse:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return _serialize_session(database_session, session_row)


@app.put("/api/sessions/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: int,
    request_body: SessionUpdateRequest,
    database_session: Session = Depends(get_database_session),
) -> SessionResponse:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    update_fields = request_body.model_dump(exclude_unset=True)
    if "game_profile_id" in update_fields and update_fields["game_profile_id"] is not None:
        if database_session.get(GameProfile, update_fields["game_profile_id"]) is None:
            raise HTTPException(status_code=404, detail="Selected game profile not found.")

    for field_name, value in update_fields.items():
        setattr(session_row, field_name, value)

    if session_row.status == "ended" and session_row.ended_at is None:
        session_row.ended_at = utc_now()

    sync_session_ending_bankroll(database_session, session_id)
    database_session.commit()
    database_session.refresh(session_row)

    response = _serialize_session(database_session, session_row)
    await live_event_hub.broadcast_event("session_updated", response.model_dump(mode="json"))
    return response


@app.post("/api/sessions/{session_id}/pause", response_model=SessionResponse)
async def pause_session(
    session_id: int,
    database_session: Session = Depends(get_database_session),
) -> SessionResponse:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    if session_row.status == "ended":
        raise HTTPException(status_code=400, detail="Cannot pause an ended session.")

    session_row.status = "paused"
    sync_session_ending_bankroll(database_session, session_id)
    database_session.commit()
    database_session.refresh(session_row)

    response = _serialize_session(database_session, session_row)
    await live_event_hub.broadcast_event("session_updated", response.model_dump(mode="json"))
    return response


@app.post("/api/sessions/{session_id}/resume", response_model=SessionResponse)
async def resume_session(
    session_id: int,
    database_session: Session = Depends(get_database_session),
) -> SessionResponse:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    if session_row.status == "ended":
        raise HTTPException(status_code=400, detail="Cannot resume an ended session.")

    session_row.status = "active"
    database_session.commit()
    database_session.refresh(session_row)

    response = _serialize_session(database_session, session_row)
    await live_event_hub.broadcast_event("session_updated", response.model_dump(mode="json"))
    return response


@app.post("/api/sessions/{session_id}/end", response_model=SessionResponse)
async def end_session(
    session_id: int,
    database_session: Session = Depends(get_database_session),
) -> SessionResponse:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    session_row.status = "ended"
    session_row.ended_at = utc_now()
    sync_session_ending_bankroll(database_session, session_id)
    database_session.commit()
    database_session.refresh(session_row)

    response = _serialize_session(database_session, session_row)
    await live_event_hub.broadcast_event("session_updated", response.model_dump(mode="json"))
    return response


# ---------------------------------------------------------------------------
# Spins CRUD
# ---------------------------------------------------------------------------


@app.get("/api/spins", response_model=list[SpinResponse])
def list_spins(
    session_id: int | None = Query(default=None),
    verification_status: str | None = Query(default=None),
    winning_number: str | None = Query(default=None),
    winning_color: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    order: str = Query(default="desc"),
    database_session: Session = Depends(get_database_session),
) -> list[SpinResponse]:
    query = select(SpinRecord)
    if session_id is not None:
        query = query.where(SpinRecord.session_id == session_id)
    if verification_status:
        query = query.where(SpinRecord.verification_status == verification_status)
    if winning_number is not None and winning_number != "":
        query = query.where(SpinRecord.winning_number == winning_number.strip())
    if winning_color:
        query = query.where(SpinRecord.winning_color == winning_color.strip().lower())

    if order.lower() == "asc":
        query = query.order_by(SpinRecord.detected_at.asc(), SpinRecord.id.asc())
    else:
        query = query.order_by(SpinRecord.detected_at.desc(), SpinRecord.id.desc())

    spins = list(database_session.execute(query.offset(offset).limit(limit)).scalars().all())
    _profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        session_id=session_id,
    )
    return [
        _serialize_spin(database_session, spin, variant=variant, custom_numbers=custom_numbers)
        for spin in spins
    ]


@app.post("/api/spins", response_model=SpinResponse, status_code=201)
async def create_spin(
    request_body: SpinCreateRequest,
    database_session: Session = Depends(get_database_session),
) -> SpinResponse:
    session_row = database_session.get(SessionRecord, request_body.session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    _profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        session_id=request_body.session_id,
    )
    try:
        classification = classify_roulette_number(
            request_body.winning_number,
            roulette_variant=variant,
            custom_numbers=custom_numbers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    verified_at = (
        utc_now()
        if request_body.verification_status in {"auto_verified", "user_confirmed", "user_corrected", "manual"}
        else None
    )

    spin = SpinRecord(
        session_id=request_body.session_id,
        sequence_number=_get_next_sequence_number(database_session, request_body.session_id),
        winning_number=classification["number"],
        winning_color=classification["color"],
        detected_at=request_body.detected_at or utc_now(),
        verified_at=verified_at,
        verification_status=request_body.verification_status,
        recognition_log_id=request_body.recognition_log_id,
    )
    database_session.add(spin)
    database_session.commit()
    database_session.refresh(spin)

    response = _serialize_spin(database_session, spin, variant=variant, custom_numbers=custom_numbers)
    await live_event_hub.broadcast_event("new_spin", {"spin": response.model_dump(mode="json")})
    return response


@app.get("/api/spins/{spin_id}", response_model=SpinResponse)
def get_spin(
    spin_id: int,
    database_session: Session = Depends(get_database_session),
) -> SpinResponse:
    spin = database_session.get(SpinRecord, spin_id)
    if spin is None:
        raise HTTPException(status_code=404, detail="Spin not found.")
    _profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        session_id=spin.session_id,
    )
    return _serialize_spin(database_session, spin, variant=variant, custom_numbers=custom_numbers)


@app.put("/api/spins/{spin_id}", response_model=SpinResponse)
async def update_spin(
    spin_id: int,
    request_body: SpinUpdateRequest,
    database_session: Session = Depends(get_database_session),
) -> SpinResponse:
    spin = database_session.get(SpinRecord, spin_id)
    if spin is None:
        raise HTTPException(status_code=404, detail="Spin not found.")

    _profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        session_id=spin.session_id,
    )

    number_changed = False
    if request_body.winning_number is not None:
        try:
            classification = classify_roulette_number(
                request_body.winning_number,
                roulette_variant=variant,
                custom_numbers=custom_numbers,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        spin.winning_number = classification["number"]
        spin.winning_color = classification["color"]
        number_changed = True

    if request_body.verification_status is not None:
        spin.verification_status = request_body.verification_status
    elif number_changed:
        spin.verification_status = "user_corrected"

    if spin.verification_status in {"auto_verified", "user_confirmed", "user_corrected", "manual"}:
        spin.verified_at = utc_now()

    verified_linked_profile_id: int | None = None
    verified_linked_sample: LearningSample | None = None
    if spin.recognition_log_id is not None and spin.verification_status in {"user_confirmed", "user_corrected"}:
        linked_sample = database_session.execute(
            select(LearningSample).where(LearningSample.recognition_log_id == spin.recognition_log_id).limit(1)
        ).scalar_one_or_none()
        if linked_sample is not None:
            _verify_learning_sample(database_session, linked_sample, spin.winning_number)
            verified_linked_sample = linked_sample
            verified_linked_profile_id = linked_sample.game_profile_id or (
                _profile.id if _profile is not None else None
            )

    database_session.commit()
    database_session.refresh(spin)

    if number_changed:
        resettle_bets_linked_to_spin(database_session, spin)

    if verified_linked_profile_id is not None:
        _refine_profile_dolly_color_from_sample(
            database_session,
            profile_id=verified_linked_profile_id,
            sample_record=verified_linked_sample,
        )
        await _refresh_and_broadcast_template_bank(database_session, verified_linked_profile_id)

    response = _serialize_spin(database_session, spin, variant=variant, custom_numbers=custom_numbers)
    await live_event_hub.broadcast_event("spin_updated", {"spin": response.model_dump(mode="json")})
    return response


@app.delete("/api/spins/{spin_id}")
async def delete_spin(
    spin_id: int,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    spin = database_session.get(SpinRecord, spin_id)
    if spin is None:
        raise HTTPException(status_code=404, detail="Spin not found.")
    session_id = spin.session_id
    database_session.delete(spin)
    database_session.commit()
    await live_event_hub.broadcast_event("spin_deleted", {"spin_id": spin_id, "session_id": session_id})
    return {"status": "deleted", "spin_id": spin_id}


# ---------------------------------------------------------------------------
# Learning Center Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/learning/progress")
def get_learning_progress(database_session: Session = Depends(get_database_session)) -> dict[str, Any]:
    return _build_learning_progress_payload(database_session)


@app.get("/api/learning/samples")
def list_learning_samples(
    is_verified: bool | None = Query(default=None),
    dataset_split: str | None = Query(default=None),
    game_profile_id: int | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    database_session: Session = Depends(get_database_session),
) -> list[dict[str, Any]]:
    query = select(LearningSample).order_by(LearningSample.created_at.desc(), LearningSample.id.desc())
    if is_verified is not None:
        query = query.where(LearningSample.is_verified.is_(is_verified))
    if dataset_split:
        query = query.where(LearningSample.dataset_split == dataset_split.strip().lower())
    if game_profile_id is not None:
        query = query.where(LearningSample.game_profile_id == game_profile_id)

    samples = list(database_session.execute(query.offset(offset).limit(limit)).scalars().all())
    return [_serialize_learning_sample(sample) for sample in samples]


@app.post("/api/learning/samples/confirm")
async def confirm_learning_sample(
    request_body: LearningSampleConfirmRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    sample = database_session.get(LearningSample, request_body.sample_id)
    if sample is None:
        raise HTTPException(status_code=404, detail="Learning sample not found.")

    raw_confirmed = (
        request_body.confirmed_number
        if request_body.confirmed_number is not None and request_body.confirmed_number.strip() != ""
        else sample.detected_number
    )
    if not raw_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Provide a confirmed_number because this sample has no detected_number.",
        )

    _profile, variant, custom_numbers = _resolve_profile_and_variant(
        database_session,
        profile_id=sample.game_profile_id,
    )
    try:
        canonical_number = validate_number_for_variant(
            raw_confirmed,
            roulette_variant=variant,
            custom_numbers=custom_numbers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _verify_learning_sample(database_session, sample, canonical_number)

    if sample.recognition_log_id is not None:
        linked_spin = database_session.execute(
            select(SpinRecord).where(SpinRecord.recognition_log_id == sample.recognition_log_id).limit(1)
        ).scalar_one_or_none()
        if linked_spin is not None:
            classification = classify_roulette_number(
                canonical_number,
                roulette_variant=variant,
                custom_numbers=custom_numbers,
            )
            linked_spin.winning_number = classification["number"]
            linked_spin.winning_color = classification["color"]
            linked_spin.verification_status = (
                "user_confirmed" if sample.is_correct else "user_corrected"
            )
            linked_spin.verified_at = utc_now()

    database_session.commit()
    database_session.refresh(sample)

    progress = _build_learning_progress_payload(database_session)
    resolved_sample_profile_id = sample.game_profile_id or (_profile.id if _profile is not None else None)
    _refine_profile_dolly_color_from_sample(
        database_session,
        profile_id=resolved_sample_profile_id,
        sample_record=sample,
    )
    template_bank_summary = await _refresh_and_broadcast_template_bank(
        database_session,
        profile_id=resolved_sample_profile_id,
    )
    await live_event_hub.broadcast_event("dataset_progress", progress)

    return {
        "sample": _serialize_learning_sample(sample),
        "learning_progress": progress,
        "template_bank": template_bank_summary,
    }


@app.get("/api/learning/templates")
def get_live_template_bank_summary(
    profile_id: int | None = Query(default=None),
) -> dict[str, Any]:
    template_adapter = get_default_recognition_adapter().template_adapter
    return template_adapter.get_template_bank_summary(profile_id=profile_id)


@app.get("/api/learning/accuracy")
def get_learning_accuracy(database_session: Session = Depends(get_database_session)) -> dict[str, Any]:
    evaluation_inputs = _collect_samples_for_evaluation(database_session)
    return evaluate_learning_dataset(evaluation_inputs)


@app.get("/api/learning/dataset")
def get_learning_dataset(database_session: Session = Depends(get_database_session)) -> dict[str, Any]:
    samples = list(
        database_session.execute(
            select(LearningSample).order_by(LearningSample.created_at.desc(), LearningSample.id.desc())
        ).scalars().all()
    )
    return {
        "progress": _build_learning_progress_payload(database_session),
        "samples": [_serialize_learning_sample(sample) for sample in samples],
    }


@app.get("/api/learning/evaluation")
def get_learning_evaluation(database_session: Session = Depends(get_database_session)) -> dict[str, Any]:
    evaluation_inputs = _collect_samples_for_evaluation(database_session)
    evaluation = evaluate_learning_dataset(evaluation_inputs)
    evaluation["progress"] = _build_learning_progress_payload(database_session)
    return evaluation


# ---------------------------------------------------------------------------
# Betting & Bankroll Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/bets", response_model=list[BetResponse])
def list_bets(
    session_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    bet_type: str | None = Query(default=None),
    associated_spin_id: int | None = Query(default=None),
    limit: int = Query(default=300, ge=1, le=2000),
    database_session: Session = Depends(get_database_session),
) -> list[BetRecord]:
    query = select(BetRecord).order_by(BetRecord.created_at.desc(), BetRecord.id.desc())
    if session_id is not None:
        query = query.where(BetRecord.session_id == session_id)
    if status:
        query = query.where(BetRecord.status == status.strip().lower())
    if bet_type:
        query = query.where(BetRecord.bet_type == bet_type.strip().lower())
    if associated_spin_id is not None:
        query = query.where(BetRecord.associated_spin_id == associated_spin_id)
    return list(database_session.execute(query.limit(limit)).scalars().all())


@app.post("/api/bets", response_model=BetResponse, status_code=201)
async def create_bet(
    request_body: BetCreateRequest,
    database_session: Session = Depends(get_database_session),
) -> BetRecord:
    try:
        bet = create_bet_and_record_wager(
            database_session,
            session_id=request_body.session_id,
            bet_type=request_body.bet_type,
            selection=request_body.selection,
            amount=request_body.amount,
            associated_spin_id=request_body.associated_spin_id,
            custom_multipliers=request_body.custom_multipliers,
            auto_settle_if_spin_linked=request_body.auto_settle_if_spin_linked,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await live_event_hub.broadcast_event(
        "bet_updated",
        {"bet": BetResponse.model_validate(bet).model_dump(mode="json")},
    )
    return bet


@app.put("/api/bets/{bet_id}", response_model=BetResponse)
async def update_bet(
    bet_id: int,
    request_body: BetUpdateRequest,
    database_session: Session = Depends(get_database_session),
) -> BetRecord:
    bet = database_session.get(BetRecord, bet_id)
    if bet is None:
        raise HTTPException(status_code=404, detail="Bet not found.")
    try:
        updated = update_bet_and_reconcile_ledger(
            database_session,
            bet=bet,
            bet_type=request_body.bet_type,
            selection=request_body.selection,
            amount=request_body.amount,
            associated_spin_id=request_body.associated_spin_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await live_event_hub.broadcast_event(
        "bet_updated",
        {"bet": BetResponse.model_validate(updated).model_dump(mode="json")},
    )
    return updated


@app.delete("/api/bets/{bet_id}")
async def delete_bet(
    bet_id: int,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    bet = database_session.get(BetRecord, bet_id)
    if bet is None:
        raise HTTPException(status_code=404, detail="Bet not found.")
    delete_bet_and_reverse_transactions(database_session, bet)
    await live_event_hub.broadcast_event("bet_updated", {"deleted_bet_id": bet_id})
    return {"status": "deleted", "bet_id": bet_id}


@app.post("/api/bets/{bet_id}/settle", response_model=BetResponse)
async def settle_bet(
    bet_id: int,
    request_body: BetSettleRequest,
    database_session: Session = Depends(get_database_session),
) -> BetRecord:
    bet = database_session.get(BetRecord, bet_id)
    if bet is None:
        raise HTTPException(status_code=404, detail="Bet not found.")
    try:
        settled = settle_bet_against_number(
            database_session,
            bet=bet,
            winning_number=request_body.winning_number,
            spin_id=request_body.spin_id,
            custom_multipliers=request_body.custom_multipliers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await live_event_hub.broadcast_event(
        "bet_updated",
        {"bet": BetResponse.model_validate(settled).model_dump(mode="json")},
    )
    return settled


@app.post("/api/bets/{bet_id}/refund", response_model=BetResponse)
async def refund_bet(
    bet_id: int,
    database_session: Session = Depends(get_database_session),
) -> BetRecord:
    bet = database_session.get(BetRecord, bet_id)
    if bet is None:
        raise HTTPException(status_code=404, detail="Bet not found.")
    refunded = refund_bet_and_restore_wager(database_session, bet)
    await live_event_hub.broadcast_event(
        "bet_updated",
        {"bet": BetResponse.model_validate(refunded).model_dump(mode="json")},
    )
    return refunded


@app.get("/api/bankroll")
def get_bankroll_summary(
    session_id: int | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    return calculate_bankroll_and_betting_summary(database_session, session_id=session_id)


@app.post("/api/bankroll/transactions", status_code=201)
def create_bankroll_transaction(
    request_body: BankrollTransactionCreateRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    try:
        transaction = record_manual_bankroll_transaction(
            database_session,
            transaction_type=request_body.transaction_type,
            amount=request_body.amount,
            description=request_body.description,
            session_id=request_body.session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "transaction": {
            "id": transaction.id,
            "session_id": transaction.session_id,
            "bet_id": transaction.bet_id,
            "transaction_type": transaction.transaction_type,
            "amount": round(transaction.amount, 2),
            "description": transaction.description,
            "created_at": transaction.created_at.isoformat(),
        },
        "bankroll": calculate_bankroll_and_betting_summary(
            database_session,
            session_id=request_body.session_id,
        ),
    }


@app.put("/api/bankroll/settings")
def update_bankroll_configuration(
    request_body: BankrollSettingsUpdateRequest,
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    try:
        return update_bankroll_settings(
            database_session,
            starting_bankroll=request_body.starting_bankroll,
            currency=request_body.currency,
            session_budget=request_body.session_budget,
            session_id=request_body.session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Analytics Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/analytics/overview")
def get_analytics_overview(
    session_id: int | None = Query(default=None),
    last_n: int | None = Query(default=None, ge=1, le=5000),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    variant: str | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    return calculate_analytics_overview(
        database_session,
        session_id=session_id,
        last_n=last_n,
        start_date=start_date,
        end_date=end_date,
        requested_variant=variant,
    )


@app.get("/api/analytics/frequency")
def get_analytics_frequency(
    session_id: int | None = Query(default=None),
    last_n: int | None = Query(default=None, ge=1, le=5000),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    variant: str | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    resolved_variant, custom_numbers = resolve_variant_for_query(
        database_session,
        session_id=session_id,
        requested_variant=variant,
    )
    spins = query_filtered_spins(
        database_session,
        session_id=session_id,
        last_n=last_n,
        start_date=start_date,
        end_date=end_date,
    )
    return calculate_number_frequency_table(
        spins,
        roulette_variant=resolved_variant,
        custom_numbers=custom_numbers,
    )


@app.get("/api/analytics/distribution")
def get_analytics_distribution(
    session_id: int | None = Query(default=None),
    last_n: int | None = Query(default=None, ge=1, le=5000),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    variant: str | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    resolved_variant, custom_numbers = resolve_variant_for_query(
        database_session,
        session_id=session_id,
        requested_variant=variant,
    )
    spins = query_filtered_spins(
        database_session,
        session_id=session_id,
        last_n=last_n,
        start_date=start_date,
        end_date=end_date,
    )
    return calculate_category_distributions(
        spins,
        roulette_variant=resolved_variant,
        custom_numbers=custom_numbers,
    )


@app.get("/api/analytics/streaks")
def get_analytics_streaks(
    session_id: int | None = Query(default=None),
    last_n: int | None = Query(default=None, ge=1, le=5000),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    variant: str | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> dict[str, Any]:
    resolved_variant, custom_numbers = resolve_variant_for_query(
        database_session,
        session_id=session_id,
        requested_variant=variant,
    )
    spins = query_filtered_spins(
        database_session,
        session_id=session_id,
        last_n=last_n,
        start_date=start_date,
        end_date=end_date,
    )
    return calculate_streak_analysis(
        spins,
        roulette_variant=resolved_variant,
        custom_numbers=custom_numbers,
    )


@app.get("/api/analytics/sessions")
def get_analytics_sessions(database_session: Session = Depends(get_database_session)) -> dict[str, Any]:
    return {"sessions": calculate_sessions_analytics_summary(database_session)}


# ---------------------------------------------------------------------------
# Exports & Backups Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/exports/spins.csv")
def download_spins_csv(
    session_id: int | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> Response:
    csv_text = export_spins_to_csv(database_session, session_id=session_id)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="roulette_spins.csv"'},
    )


@app.get("/api/exports/bets.csv")
def download_bets_csv(
    session_id: int | None = Query(default=None),
    database_session: Session = Depends(get_database_session),
) -> Response:
    csv_text = export_bets_to_csv(database_session, session_id=session_id)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="roulette_bets.csv"'},
    )


@app.get("/api/exports/sessions.csv")
def download_sessions_csv(
    database_session: Session = Depends(get_database_session),
) -> Response:
    csv_text = export_sessions_to_csv(database_session)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="roulette_sessions.csv"'},
    )


@app.get("/api/exports/dataset.zip")
def download_labeled_dataset_zip(
    verified_only: bool = Query(default=True),
    database_session: Session = Depends(get_database_session),
) -> Response:
    zip_bytes = build_labeled_dataset_zip(database_session, verified_only=verified_only)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="roulette_labeled_dataset.zip"'},
    )


@app.post("/api/backups/database")
def trigger_database_backup() -> dict[str, Any]:
    try:
        active_url = database_connection.database_engine.url.render_as_string(hide_password=False)
        return create_sqlite_database_backup(database_url=active_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/backups/screenshots")
def trigger_screenshots_backup() -> dict[str, Any]:
    return create_screenshots_archive_backup()


@app.get("/api/backups/list")
def get_backups_list() -> dict[str, Any]:
    return {"backups": list_backup_files()}


@app.get("/api/backups/download/{filename:path}")
def download_backup_file(filename: str) -> FileResponse:
    safe_path = resolve_safe_backup_download_path(filename)
    if safe_path is None:
        raise HTTPException(status_code=404, detail="Backup file not found or invalid filename.")
    return FileResponse(path=str(safe_path), filename=safe_path.name)


# ---------------------------------------------------------------------------
# Live WebSocket Endpoint
# ---------------------------------------------------------------------------


@app.websocket("/ws/live")
async def live_updates_websocket(websocket: WebSocket) -> None:
    if is_passcode_auth_enabled():
        ws_token = extract_token_from_headers_or_query(
            websocket.headers.get("authorization"),
            websocket.query_params.get("token"),
        )
        if verify_signed_auth_token(ws_token) is None:
            await websocket.accept()
            await websocket.close(code=4401, reason="Unauthorized")
            return

    await live_event_hub.connect(websocket)
    try:
        await websocket.send_json(
            {
                "event_type": "monitoring_status",
                "timestamp": utc_now().isoformat(),
                "payload": {
                    "connected": True,
                    "websocket_connections": live_event_hub.connection_count,
                    "scopes": spin_lifecycle_registry.get_all_statuses(),
                },
            }
        )
        while True:
            try:
                incoming_text = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=WEBSOCKET_HEARTBEAT_INTERVAL_SECONDS,
                )
            except asyncio.TimeoutError:
                heartbeat_sent = await live_event_hub.send_heartbeat_ping(websocket)
                if not heartbeat_sent:
                    break
                continue

            is_ping_message = incoming_text.strip().lower() == "ping"
            if not is_ping_message:
                try:
                    parsed_message = json.loads(incoming_text)
                    if isinstance(parsed_message, dict) and (
                        str(parsed_message.get("type", "")).lower() == "ping"
                        or str(parsed_message.get("event_type", "")).lower() == "ping"
                    ):
                        is_ping_message = True
                except Exception:
                    is_ping_message = False

            if is_ping_message:
                await websocket.send_json(
                    {
                        "event_type": "pong",
                        "timestamp": utc_now().isoformat(),
                        "payload": {"status": "ok"},
                    }
                )
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        live_event_hub.disconnect(websocket)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "run_roulette_intelligence_api_server:app",
        host="127.0.0.1",
        port=8765,
        reload=False,
    )
