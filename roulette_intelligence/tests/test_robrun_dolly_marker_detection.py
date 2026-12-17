import base64
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

PROJECT_ROOT_DIRECTORY = Path(__file__).resolve().parent.parent
BACKEND_DIRECTORY = PROJECT_ROOT_DIRECTORY / "backend"
TESTS_DIRECTORY = Path(__file__).resolve().parent

for import_path in (str(BACKEND_DIRECTORY), str(TESTS_DIRECTORY)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

import define_sqlite_database_models_and_connection as database_connection
import run_roulette_intelligence_api_server as api_server
from define_sqlite_database_models_and_connection import (
    GameProfile,
    SessionRecord,
    SpinRecord,
    seed_default_user_and_robrun_profile,
)
from vision.detect_roulette_table_dolly_marker import (
    CANONICAL_CELL_HEIGHT,
    CANONICAL_CELL_WIDTH,
    CANONICAL_HEADSPACE_TOP,
    DEFAULT_DOLLY_COLOR_PROFILE,
    DEFAULT_ROBRUN_TABLE_QUAD,
    DEFAULT_ZERO_COLUMN_RATIO,
    RED_ROULETTE_NUMBERS,
    ROBRUN_TABLE_GRID_ROWS,
    clear_cached_learned_dolly_color_profiles,
    detect_dolly_marker_on_table,
)
from vision.recognize_roulette_table_regions import get_default_recognition_adapter


SYNTHETIC_FRAME_WIDTH = 1024
SYNTHETIC_FRAME_HEIGHT = 575


def render_synthetic_robrun_perspective_table(
    dolly_winning_number: str | None = None,
    brightness_scale: float = 1.0,
    gamma_exponent: float = 1.0,
    table_quad: list[list[float]] | None = None,
    frame_width: int = SYNTHETIC_FRAME_WIDTH,
    frame_height: int = SYNTHETIC_FRAME_HEIGHT,
) -> np.ndarray:
    """Build a perspective-warped synthetic ROB RUN green felt table with chips and optional gold dolly."""
    active_quad = table_quad or DEFAULT_ROBRUN_TABLE_QUAD
    zero_column_width = CANONICAL_CELL_WIDTH
    canonical_width = zero_column_width + 12 * CANONICAL_CELL_WIDTH
    canonical_height = CANONICAL_HEADSPACE_TOP + 3 * CANONICAL_CELL_HEIGHT

    # Dark green roulette felt canvas in canonical top-down space
    canonical_table_bgr = np.full((canonical_height, canonical_width, 3), (38, 86, 30), dtype=np.uint8)

    # Felt grid border lines in muted tan/cream
    felt_line_color_bgr = (128, 174, 186)
    tan_text_color_bgr = (126, 178, 198)
    red_oval_color_bgr = (34, 34, 152)
    black_oval_color_bgr = (30, 30, 32)
    green_zero_oval_color_bgr = (48, 128, 44)

    # Draw the Zero zone on the left (x: 0..100, y: 40..400)
    cv2.rectangle(
        canonical_table_bgr,
        (4, CANONICAL_HEADSPACE_TOP),
        (zero_column_width, canonical_height - 2),
        felt_line_color_bgr,
        2,
    )
    cv2.ellipse(
        canonical_table_bgr,
        (zero_column_width // 2, CANONICAL_HEADSPACE_TOP + (3 * CANONICAL_CELL_HEIGHT) // 2),
        (30, 44),
        0,
        0,
        360,
        green_zero_oval_color_bgr,
        -1,
        cv2.LINE_AA,
    )
    cv2.putText(
        canonical_table_bgr,
        "0",
        (zero_column_width // 2 - 12, CANONICAL_HEADSPACE_TOP + (3 * CANONICAL_CELL_HEIGHT) // 2 + 12),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.1,
        tan_text_color_bgr,
        2,
        cv2.LINE_AA,
    )

    # Draw the 3x12 ROB RUN number grid (TOP: 3..36, MID: 2..35, BOT: 1..34)
    cell_centers_by_number: dict[str, tuple[int, int]] = {
        "0": (zero_column_width // 2, CANONICAL_HEADSPACE_TOP + (3 * CANONICAL_CELL_HEIGHT) // 2)
    }
    for row_index, row_numbers in enumerate(ROBRUN_TABLE_GRID_ROWS):
        for column_index, cell_number in enumerate(row_numbers):
            cell_left = zero_column_width + column_index * CANONICAL_CELL_WIDTH
            cell_top = CANONICAL_HEADSPACE_TOP + row_index * CANONICAL_CELL_HEIGHT
            cell_right = cell_left + CANONICAL_CELL_WIDTH
            cell_bottom = cell_top + CANONICAL_CELL_HEIGHT
            center_x = (cell_left + cell_right) // 2
            center_y = (cell_top + cell_bottom) // 2
            cell_centers_by_number[cell_number] = (center_x, center_y)

            cv2.rectangle(canonical_table_bgr, (cell_left, cell_top), (cell_right, cell_bottom), felt_line_color_bgr, 2)
            oval_color = red_oval_color_bgr if cell_number in RED_ROULETTE_NUMBERS else black_oval_color_bgr
            cv2.ellipse(canonical_table_bgr, (center_x, center_y), (34, 42), 0, 0, 360, oval_color, -1, cv2.LINE_AA)
            cv2.ellipse(canonical_table_bgr, (center_x, center_y), (34, 42), 0, 0, 360, felt_line_color_bgr, 1, cv2.LINE_AA)

            text_size, _ = cv2.getTextSize(cell_number, cv2.FONT_HERSHEY_SIMPLEX, 0.95, 2)
            text_x = center_x - text_size[0] // 2
            text_y = center_y + text_size[1] // 2
            cv2.putText(
                canonical_table_bgr,
                cell_number,
                (text_x, text_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.95,
                tan_text_color_bgr,
                2,
                cv2.LINE_AA,
            )

    # Scatter realistic green "5k" chips and red/white "100k" chips across multiple betting squares
    green_chip_squares = ["5", "11", "14", "20", "26", "32"]
    for chip_square in green_chip_squares:
        if chip_square == dolly_winning_number:
            continue
        chip_x, chip_y = cell_centers_by_number[chip_square]
        cv2.circle(canonical_table_bgr, (chip_x, chip_y + 10), 22, (40, 140, 48), -1, cv2.LINE_AA)
        cv2.circle(canonical_table_bgr, (chip_x, chip_y + 10), 22, (235, 235, 235), 3, cv2.LINE_AA)
        cv2.circle(canonical_table_bgr, (chip_x, chip_y + 10), 14, (240, 244, 240), -1, cv2.LINE_AA)
        cv2.putText(
            canonical_table_bgr,
            "5k",
            (chip_x - 10, chip_y + 15),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (28, 95, 32),
            2,
            cv2.LINE_AA,
        )

    red_chip_squares = ["4", "9", "18", "22", "28", "35"]
    for chip_square in red_chip_squares:
        if chip_square == dolly_winning_number:
            continue
        chip_x, chip_y = cell_centers_by_number[chip_square]
        cv2.circle(canonical_table_bgr, (chip_x, chip_y + 8), 23, (35, 35, 198), -1, cv2.LINE_AA)
        cv2.circle(canonical_table_bgr, (chip_x, chip_y + 8), 23, (245, 245, 245), 3, cv2.LINE_AA)
        cv2.circle(canonical_table_bgr, (chip_x, chip_y + 8), 15, (242, 242, 246), -1, cv2.LINE_AA)
        cv2.putText(
            canonical_table_bgr,
            "100k",
            (chip_x - 15, chip_y + 13),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.36,
            (30, 30, 175),
            1,
            cv2.LINE_AA,
        )

    # Optionally place a 3D metallic golden roulette dolly pawn onto the winning square
    if dolly_winning_number is not None:
        base_center_x, base_center_y = cell_centers_by_number[dolly_winning_number]

        # Subtle dark drop shadow beneath dolly base
        cv2.ellipse(
            canonical_table_bgr,
            (base_center_x + 4, base_center_y + 12),
            (22, 10),
            0,
            0,
            360,
            (16, 36, 14),
            -1,
            cv2.LINE_AA,
        )

        # Metallic gold pawn body (median BGR close to real ROB RUN dolly [32, 84, 143], aspect ~1.55)
        gold_base_bgr = (28, 86, 152)
        gold_mid_bgr = (34, 104, 178)
        gold_highlight_bgr = (46, 134, 218)
        gold_rim_shadow_bgr = (22, 68, 122)

        # Flared circular base seated inside the cell
        cv2.ellipse(
            canonical_table_bgr,
            (base_center_x, base_center_y + 6),
            (19, 12),
            0,
            0,
            360,
            gold_base_bgr,
            -1,
            cv2.LINE_AA,
        )
        # Tapered stem rising upward from the base
        pawn_stem_polygon = np.array(
            [
                [base_center_x - 14, base_center_y + 4],
                [base_center_x + 14, base_center_y + 4],
                [base_center_x + 8, base_center_y - 26],
                [base_center_x - 8, base_center_y - 26],
            ],
            dtype=np.int32,
        )
        cv2.fillConvexPoly(canonical_table_bgr, pawn_stem_polygon, gold_mid_bgr, cv2.LINE_AA)

        # Rounded top pawn knob/head (extends slightly into top headspace on top-row squares)
        cv2.circle(canonical_table_bgr, (base_center_x, base_center_y - 34), 14, gold_mid_bgr, -1, cv2.LINE_AA)
        cv2.circle(canonical_table_bgr, (base_center_x - 3, base_center_y - 37), 6, gold_highlight_bgr, -1, cv2.LINE_AA)

        # Specular metallic streak + shadow rim for realistic contrast
        cv2.line(
            canonical_table_bgr,
            (base_center_x - 4, base_center_y - 22),
            (base_center_x - 6, base_center_y + 2),
            gold_highlight_bgr,
            4,
            cv2.LINE_AA,
        )
        cv2.line(
            canonical_table_bgr,
            (base_center_x + 8, base_center_y - 20),
            (base_center_x + 12, base_center_y + 4),
            gold_rim_shadow_bgr,
            3,
            cv2.LINE_AA,
        )

    # Warp canonical table into the full 1024x575 screen perspective using the inverse homography
    canonical_quad_points = np.array(
        [
            [float(zero_column_width), float(CANONICAL_HEADSPACE_TOP)],
            [float(zero_column_width + 12 * CANONICAL_CELL_WIDTH), float(CANONICAL_HEADSPACE_TOP)],
            [float(zero_column_width + 12 * CANONICAL_CELL_WIDTH), float(CANONICAL_HEADSPACE_TOP + 3 * CANONICAL_CELL_HEIGHT)],
            [float(zero_column_width), float(CANONICAL_HEADSPACE_TOP + 3 * CANONICAL_CELL_HEIGHT)],
        ],
        dtype=np.float32,
    )
    screen_quad_points = np.array(
        [[corner_x * frame_width, corner_y * frame_height] for corner_x, corner_y in active_quad],
        dtype=np.float32,
    )
    canonical_to_screen_matrix = cv2.getPerspectiveTransform(canonical_quad_points, screen_quad_points)

    # Dark table surround background simulating ROB RUN screen outside the felt
    screen_frame_bgr = np.full((frame_height, frame_width, 3), (24, 34, 24), dtype=np.uint8)
    warped_felt_bgr = cv2.warpPerspective(
        canonical_table_bgr,
        canonical_to_screen_matrix,
        (frame_width, frame_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    felt_alpha_mask = cv2.warpPerspective(
        np.full((canonical_height, canonical_width), 255, dtype=np.uint8),
        canonical_to_screen_matrix,
        (frame_width, frame_height),
        flags=cv2.INTER_NEAREST,
    )
    screen_frame_bgr[felt_alpha_mask > 0] = warped_felt_bgr[felt_alpha_mask > 0]

    # Apply optional brightness / gamma shifts to test lighting resilience
    if brightness_scale != 1.0 or gamma_exponent != 1.0:
        normalized_float = np.clip(screen_frame_bgr.astype(np.float32) / 255.0, 0.0, 1.0)
        if gamma_exponent != 1.0:
            normalized_float = np.power(normalized_float, gamma_exponent)
        adjusted_float = np.clip(normalized_float * brightness_scale * 255.0, 0.0, 255.0)
        screen_frame_bgr = adjusted_float.astype(np.uint8)

    return screen_frame_bgr


def compute_tight_table_crop_bounds(table_quad: list[list[float]]) -> dict[str, float]:
    """Compute tight normalized bounding box covering the 0 zone, 1-36 quad, and 8% top headspace."""
    x_coordinates = [corner[0] for corner in table_quad]
    y_coordinates = [corner[1] for corner in table_quad]
    top_column_width = (table_quad[1][0] - table_quad[0][0]) / 12.0

    crop_x = max(0.0, min(x_coordinates) - top_column_width * 1.25)
    crop_y = max(0.0, min(y_coordinates) - 0.08)
    crop_right = min(1.0, max(x_coordinates) + 0.02)
    crop_bottom = min(1.0, max(y_coordinates) + 0.02)

    return {
        "x": round(crop_x, 4),
        "y": round(crop_y, 4),
        "width": round(crop_right - crop_x, 4),
        "height": round(crop_bottom - crop_y, 4),
    }


def slice_image_with_crop_bounds(
    full_frame_bgr: np.ndarray,
    crop_bounds: dict[str, float],
) -> np.ndarray:
    frame_height, frame_width = full_frame_bgr.shape[:2]
    x1 = max(0, int(round(crop_bounds["x"] * frame_width)))
    y1 = max(0, int(round(crop_bounds["y"] * frame_height)))
    x2 = min(frame_width, int(round((crop_bounds["x"] + crop_bounds["width"]) * frame_width)))
    y2 = min(frame_height, int(round((crop_bounds["y"] + crop_bounds["height"]) * frame_height)))
    return full_frame_bgr[y1:y2, x1:x2].copy()


def encode_bgr_to_jpeg_base64(image_bgr: np.ndarray) -> str:
    success, encoded_buffer = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    assert success
    return base64.b64encode(encoded_buffer.tobytes()).decode("ascii")


@pytest.fixture()
def isolated_dolly_api_environment(tmp_path, monkeypatch):
    data_directory = tmp_path / "dolly_data"
    screenshots_directory = data_directory / "screenshots"
    backups_directory = data_directory / "backups"
    sqlite_file_path = data_directory / "dolly_test.sqlite3"
    database_url = f"sqlite:///{sqlite_file_path.as_posix()}"

    monkeypatch.setenv("ROULETTE_DATA_DIR", str(data_directory))
    monkeypatch.setenv("ROULETTE_SCREENSHOTS_DIR", str(screenshots_directory))
    monkeypatch.setenv("ROULETTE_BACKUPS_DIR", str(backups_directory))
    monkeypatch.setenv("ROULETTE_DATABASE_URL", database_url)
    monkeypatch.delenv("ROULETTE_ACCESS_PASSCODE", raising=False)

    database_connection.reconfigure_database_connection(database_url)
    api_server.spin_lifecycle_registry._detectors.clear()
    api_server.previous_full_frames_by_scope.clear()
    clear_cached_learned_dolly_color_profiles()
    get_default_recognition_adapter().template_adapter.clear_all_profile_templates()

    with TestClient(api_server.app) as client:
        yield {
            "client": client,
            "data_directory": data_directory,
            "screenshots_directory": screenshots_directory,
            "sqlite_file_path": sqlite_file_path,
            "database_url": database_url,
        }

    clear_cached_learned_dolly_color_profiles()
    get_default_recognition_adapter().template_adapter.clear_all_profile_templates()
    database_connection.database_engine.dispose()


def test_no_dolly_present_with_chips_and_tan_text_produces_zero_false_positives():
    table_without_dolly = render_synthetic_robrun_perspective_table(dolly_winning_number=None)
    result = detect_dolly_marker_on_table(table_without_dolly, None)

    assert result["dolly_found"] is False
    assert result["detected_number"] is None
    assert result["validation_status"] == "no_dolly_present"
    assert result["confidence"] == 0.0
    assert result["recognition_method"] == "dolly_marker_cv"
    assert result["detection_mode"] == "dolly_marker"
    assert result["dolly_bbox_normalized"] is None
    assert result["dolly_stats"]["candidate_count"] == 0


@pytest.mark.parametrize(
    "expected_number,expected_color",
    [
        ("0", "green"),
        ("1", "red"),
        ("3", "red"),
        ("17", "black"),
        ("30", "red"),
        ("34", "red"),
        ("36", "red"),
    ],
)
def test_dolly_marker_detected_accurately_across_representative_table_cells(
    expected_number: str,
    expected_color: str,
):
    synthetic_frame = render_synthetic_robrun_perspective_table(dolly_winning_number=expected_number)
    result = detect_dolly_marker_on_table(synthetic_frame, None)

    assert result["dolly_found"] is True
    assert result["detected_number"] == expected_number
    assert result["detected_color_hint"] == expected_color
    assert result["recognition_method"] == "dolly_marker_cv"
    assert result["detection_mode"] == "dolly_marker"
    assert result["confidence"] >= 95.0
    assert result["validation_status"] == "valid_auto_eligible"
    assert result["dolly_bbox_normalized"] is not None
    assert 0.0 <= result["dolly_bbox_normalized"]["x"] <= 1.0
    assert 0.0 <= result["dolly_bbox_normalized"]["y"] <= 1.0
    assert result["dolly_bbox_normalized"]["width"] > 0.0
    assert result["dolly_bbox_normalized"]["height"] > 0.0
    assert result["cell_crop_bgr"] is not None and result["cell_crop_bgr"].size > 0


@pytest.mark.parametrize("expected_number", ["0", "30", "34"])
def test_tight_crop_bounds_subcrop_detects_exact_same_number_and_bbox(expected_number: str):
    full_frame = render_synthetic_robrun_perspective_table(dolly_winning_number=expected_number)
    full_result = detect_dolly_marker_on_table(full_frame, None)

    crop_bounds = compute_tight_table_crop_bounds(DEFAULT_ROBRUN_TABLE_QUAD)
    tight_subcrop = slice_image_with_crop_bounds(full_frame, crop_bounds)
    cropped_result = detect_dolly_marker_on_table(tight_subcrop, None, crop_bounds=crop_bounds)

    assert full_result["detected_number"] == expected_number
    assert cropped_result["dolly_found"] is True
    assert cropped_result["detected_number"] == expected_number
    assert cropped_result["recognition_method"] == "dolly_marker_cv"
    assert cropped_result["confidence"] >= 95.0

    # Normalized dolly bounding box must project back to the same full-screen coordinates
    full_box = full_result["dolly_bbox_normalized"]
    cropped_box = cropped_result["dolly_bbox_normalized"]
    assert full_box is not None and cropped_box is not None
    assert abs(full_box["x"] - cropped_box["x"]) <= 0.01
    assert abs(full_box["y"] - cropped_box["y"]) <= 0.01
    assert abs(full_box["width"] - cropped_box["width"]) <= 0.01
    assert abs(full_box["height"] - cropped_box["height"]) <= 0.01


@pytest.mark.parametrize(
    "brightness_scale,gamma_exponent",
    [
        (0.82, 1.0),
        (1.18, 1.0),
        (0.90, 1.12),
        (1.10, 0.88),
    ],
)
def test_brightness_and_gamma_shift_resilience_still_detects_golden_dolly(
    brightness_scale: float,
    gamma_exponent: float,
):
    shifted_frame = render_synthetic_robrun_perspective_table(
        dolly_winning_number="30",
        brightness_scale=brightness_scale,
        gamma_exponent=gamma_exponent,
    )
    result = detect_dolly_marker_on_table(shifted_frame, None)

    assert result["dolly_found"] is True
    assert result["detected_number"] == "30"
    assert result["recognition_method"] == "dolly_marker_cv"
    assert result["confidence"] >= 95.0
    assert result["validation_status"] == "valid_auto_eligible"


def test_consecutive_identical_winning_numbers_via_api_record_two_separate_spins(
    isolated_dolly_api_environment,
):
    client = isolated_dolly_api_environment["client"]

    profiles = client.get("/api/profiles").json()
    default_profile_id = profiles[0]["id"]
    session_response = client.post(
        "/api/sessions",
        json={
            "name": "Dolly Repeat 30 Session",
            "game_profile_id": default_profile_id,
            "starting_bankroll": 500.0,
        },
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]

    crop_bounds = compute_tight_table_crop_bounds(DEFAULT_ROBRUN_TABLE_QUAD)
    frame_with_dolly_30 = slice_image_with_crop_bounds(
        render_synthetic_robrun_perspective_table(dolly_winning_number="30"),
        crop_bounds,
    )
    frame_without_dolly = slice_image_with_crop_bounds(
        render_synthetic_robrun_perspective_table(dolly_winning_number=None),
        crop_bounds,
    )

    dolly_30_base64 = encode_bgr_to_jpeg_base64(frame_with_dolly_30)
    clear_table_base64 = encode_bgr_to_jpeg_base64(frame_without_dolly)

    # First spin: 3 stable frames of dolly on "30" -> records spin #1
    first_recorded_spin_id = None
    for _ in range(3):
        response = client.post(
            "/api/recognition/process-frame",
            json={
                "cropped_image_base64": dolly_30_base64,
                "profile_id": default_profile_id,
                "session_id": session_id,
                "already_cropped": True,
                "crop_bounds": crop_bounds,
                "detection_mode": "dolly_marker",
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["recognition"]["detected_number"] == "30"
        assert payload["recognition"]["dolly_found"] is True
        assert payload["recognition"]["detection_mode"] == "dolly_marker"
        assert payload["recognition"]["dolly_bbox_normalized"] is not None
        if payload["spin"] is not None:
            first_recorded_spin_id = payload["spin"]["id"]
            assert payload["screenshot_url"] and payload["screenshot_url"].startswith("/api/screenshots/")

    assert first_recorded_spin_id is not None

    # Between rounds: dolly removed -> no_dolly_present clears the lifecycle detector
    clear_response = client.post(
        "/api/recognition/process-frame",
        json={
            "cropped_image_base64": clear_table_base64,
            "profile_id": default_profile_id,
            "session_id": session_id,
            "already_cropped": True,
            "crop_bounds": crop_bounds,
            "detection_mode": "dolly_marker",
        },
    )
    assert clear_response.status_code == 200
    clear_payload = clear_response.json()
    assert clear_payload["recognition"]["dolly_found"] is False
    assert clear_payload["recognition"]["validation_status"] == "no_dolly_present"
    assert clear_payload["spin"] is None

    # Second spin: dolly returns on "30" again -> records a brand-new 2nd spin in SQLite
    second_recorded_spin_id = None
    for _ in range(3):
        response = client.post(
            "/api/recognition/process-frame",
            json={
                "cropped_image_base64": dolly_30_base64,
                "profile_id": default_profile_id,
                "session_id": session_id,
                "already_cropped": True,
                "crop_bounds": crop_bounds,
                "detection_mode": "dolly_marker",
            },
        )
        assert response.status_code == 200
        payload = response.json()
        if payload["spin"] is not None:
            second_recorded_spin_id = payload["spin"]["id"]

    assert second_recorded_spin_id is not None
    assert second_recorded_spin_id != first_recorded_spin_id

    spins_response = client.get(f"/api/spins?session_id={session_id}")
    assert spins_response.status_code == 200
    recorded_spins = spins_response.json()
    assert len(recorded_spins) == 2
    assert [spin["winning_number"] for spin in recorded_spins] == ["30", "30"]


def test_layout_auto_memory_persists_and_recalls_table_quad_and_dolly_mode(
    isolated_dolly_api_environment,
):
    client = isolated_dolly_api_environment["client"]
    default_profile_id = client.get("/api/profiles").json()[0]["id"]

    custom_table_quad = [
        [0.192, 0.162],
        [0.812, 0.160],
        [0.864, 0.574],
        [0.114, 0.572],
    ]

    remember_response = client.post(
        f"/api/profiles/{default_profile_id}/remember-screen-layout",
        json={
            "screen_width": 1920,
            "screen_height": 1080,
            "table_quad": custom_table_quad,
            "zero_column_ratio": 1.05,
            "detection_mode": "dolly_marker",
            "source_label": "ROBRUN 1080p Table",
        },
    )
    assert remember_response.status_code == 200
    remembered_payload = remember_response.json()
    assert remembered_payload["layout"]["table_quad"] == custom_table_quad
    assert remembered_payload["layout"]["zero_column_ratio"] == pytest.approx(1.05)
    assert remembered_payload["layout"]["detection_mode"] == "dolly_marker"

    # Exact resolution recall
    exact_match_response = client.get(
        f"/api/profiles/{default_profile_id}/match-screen-layout",
        params={"width": 1920, "height": 1080},
    )
    assert exact_match_response.status_code == 200
    exact_match = exact_match_response.json()
    assert exact_match["matched"] is True
    assert exact_match["match_type"] == "exact"
    assert exact_match["layout"]["table_quad"] == custom_table_quad
    assert exact_match["layout"]["zero_column_ratio"] == pytest.approx(1.05)
    assert exact_match["layout"]["detection_mode"] == "dolly_marker"

    # Scaled 16:9 aspect-ratio recall (1280x720 matches 1920x1080 layout)
    aspect_match_response = client.get(
        f"/api/profiles/{default_profile_id}/match-screen-layout",
        params={"width": 1280, "height": 720},
    )
    assert aspect_match_response.status_code == 200
    aspect_match = aspect_match_response.json()
    assert aspect_match["matched"] is True
    assert aspect_match["match_type"] == "aspect_ratio"
    assert aspect_match["layout"]["table_quad"] == custom_table_quad
    assert aspect_match["layout"]["detection_mode"] == "dolly_marker"


def test_existing_robrun_profile_without_table_quad_is_safely_backfilled_on_startup(
    tmp_path,
    monkeypatch,
):
    data_directory = tmp_path / "legacy_upgrade_data"
    sqlite_file_path = data_directory / "legacy_robrun.sqlite3"
    database_url = f"sqlite:///{sqlite_file_path.as_posix()}"

    monkeypatch.setenv("ROULETTE_DATA_DIR", str(data_directory))
    monkeypatch.setenv("ROULETTE_SCREENSHOTS_DIR", str(data_directory / "screenshots"))
    monkeypatch.setenv("ROULETTE_BACKUPS_DIR", str(data_directory / "backups"))
    monkeypatch.setenv("ROULETTE_DATABASE_URL", database_url)
    monkeypatch.delenv("ROULETTE_ACCESS_PASSCODE", raising=False)

    database_connection.reconfigure_database_connection(database_url)
    database_connection.Base.metadata.create_all(bind=database_connection.database_engine)

    # Seed a legacy ROB RUN profile missing table_quad & detection_mode, plus existing spin data
    with database_connection.SessionFactory() as setup_session:
        legacy_profile = GameProfile(
            name="Legacy ROB RUN Profile",
            game_identifier="robrun_roulette",
            roulette_variant="european",
            screen_width=1280,
            screen_height=598,
            region_x=0.45,
            region_y=0.05,
            region_width=0.10,
            region_height=0.08,
            display_format="numeric_badge",
            recognition_settings={
                "stability_frames": 4,
                "custom_operator_note": "keep-this-untouched",
            },
            calibration_status="calibrated",
        )
        setup_session.add(legacy_profile)
        setup_session.flush()

        existing_session = SessionRecord(
            name="Historical Legacy Session",
            game_profile_id=legacy_profile.id,
            starting_bankroll=1000.0,
            currency="USD",
        )
        setup_session.add(existing_session)
        setup_session.flush()

        existing_spin = SpinRecord(
            session_id=existing_session.id,
            sequence_number=1,
            winning_number="17",
            winning_color="black",
            verification_status="confirmed",
        )
        setup_session.add(existing_spin)
        setup_session.commit()
        legacy_profile_id = legacy_profile.id

    # Run startup seeding/upgrade (same path executed during FastAPI lifespan boot)
    with database_connection.SessionFactory() as upgrade_session:
        seed_default_user_and_robrun_profile(upgrade_session)

    # Verify table_quad & dolly_marker were backfilled while preserving all pre-existing data
    with database_connection.SessionFactory() as verify_session:
        upgraded_profile = verify_session.get(GameProfile, legacy_profile_id)
        assert upgraded_profile is not None
        upgraded_settings = upgraded_profile.recognition_settings
        assert upgraded_settings["table_quad"] == DEFAULT_ROBRUN_TABLE_QUAD
        assert upgraded_settings["detection_mode"] == "dolly_marker"
        assert upgraded_settings["zero_column_ratio"] == DEFAULT_ZERO_COLUMN_RATIO
        assert upgraded_settings["dolly_color_profile"] == DEFAULT_DOLLY_COLOR_PROFILE
        # Existing settings and database rows must remain intact
        assert upgraded_settings["stability_frames"] == 4
        assert upgraded_settings["custom_operator_note"] == "keep-this-untouched"
        assert upgraded_profile.calibration_status == "calibrated"

        preserved_spins = list(verify_session.execute(select(SpinRecord)).scalars().all())
        assert len(preserved_spins) == 1
        assert preserved_spins[0].winning_number == "17"

    database_connection.database_engine.dispose()


def test_wheel_spin_camera_view_rejected_and_transitions_lifecycle_to_spinning():
    from vision.track_spin_lifecycle_state_machine import SpinLifecycleDetector

    # Synthesize a wooden/brass roulette wheel close-up (brown wood + gold turret + red cone, minimal green felt)
    wheel_frame = np.full((575, 1024, 3), (28, 48, 86), dtype=np.uint8)
    cv2.circle(wheel_frame, (512, 310), 210, (36, 86, 150), thickness=28)
    cv2.circle(wheel_frame, (512, 310), 115, (28, 36, 175), thickness=-1)
    cv2.circle(wheel_frame, (512, 310), 34, (32, 118, 185), thickness=-1)
    # Small green felt sliver in top-right corner like ROB RUN's wheel camera angle
    wheel_frame[0:140, 740:1024] = (54, 118, 42)

    profile = {
        "roulette_variant": "european",
        "recognition_settings": {"detection_mode": "dolly_marker"},
    }
    result = detect_dolly_marker_on_table(wheel_frame, profile)
    assert result["dolly_found"] is False
    assert result["detected_number"] is None
    assert result["validation_status"] == "wheel_or_camera_away"
    assert result["dolly_stats"]["table_visible"] is False

    detector = SpinLifecycleDetector()
    decision = detector.process_frame(result, region_image_bgr=wheel_frame, timestamp=10.0)
    assert decision["should_record_spin"] is False
    assert decision["lifecycle_state"] == "SPINNING"


def test_stationary_dolly_with_pulsing_glow_or_chip_sweep_does_not_double_record():
    from vision.track_spin_lifecycle_state_machine import SpinLifecycleDetector

    detector = SpinLifecycleDetector(stability_frames=3, min_spin_cooldown_seconds=3.0)
    dolly_obs = {
        "detected_number": "29",
        "confidence": 99.2,
        "validation_status": "valid_auto_eligible",
        "detection_mode": "dolly_marker",
        "recognition_method": "dolly_marker_cv",
    }
    bright_cell = np.full((120, 100, 3), (60, 180, 140), dtype=np.uint8)
    dim_cell = np.full((120, 100, 3), (40, 105, 50), dtype=np.uint8)

    recorded = []
    # 3 frames to lock spin #1 (t=1.0, 1.5, 2.0)
    for t in (1.0, 1.5, 2.0):
        dec = detector.process_frame(dolly_obs, region_image_bgr=bright_cell, timestamp=t)
        if dec["should_record_spin"]:
            recorded.append(dec["detected_number"])
    assert recorded == ["29"]

    # Highlight fades / chips swept while same dolly remains on 29 well past 3s cooldown
    for t in (5.5, 6.0, 6.5, 7.0):
        dec = detector.process_frame(dolly_obs, region_image_bgr=dim_cell, timestamp=t)
        assert dec["should_record_spin"] is False
        assert dec["is_duplicate_frame"] is True

    # Only after dolly actually lifts (no_dolly_present) can another 29 record
    clear_obs = {
        "detected_number": None,
        "confidence": 0.0,
        "validation_status": "no_dolly_present",
        "detection_mode": "dolly_marker",
        "recognition_method": "dolly_marker_cv",
    }
    detector.process_frame(clear_obs, region_image_bgr=dim_cell, timestamp=8.0)
    for t in (12.0, 12.5, 13.0):
        dec = detector.process_frame(dolly_obs, region_image_bgr=bright_cell, timestamp=t)
        if dec["should_record_spin"]:
            recorded.append(dec["detected_number"])
    assert recorded == ["29", "29"]


def test_hot_cold_and_most_overdue_frequency_calculations_are_exact():
    from types import SimpleNamespace
    from calculate_roulette_statistics_and_streaks import calculate_number_frequency_table

    # Chronological oldest -> newest: 17, 29, 17, 0, 29, 17 (6 spins total)
    # 17: count=3, last index=5 -> spins_since_last_seen=0 (just hit)
    # 29: count=2, last index=4 -> spins_since_last_seen=1
    # 0:  count=1, last index=3 -> spins_since_last_seen=2
    # All other 34 numbers: count=0, never_seen=True, spins_since_last_seen=None
    spins = [SimpleNamespace(winning_number=num) for num in ["17", "29", "17", "0", "29", "17"]]
    table = calculate_number_frequency_table(spins, roulette_variant="european")

    assert table["total_spins"] == 6
    by_number = {entry["number"]: entry for entry in table["frequencies"]}
    assert by_number["17"]["count"] == 3
    assert by_number["17"]["spins_since_last_seen"] == 0
    assert by_number["17"]["never_seen"] is False
    assert by_number["29"]["count"] == 2
    assert by_number["29"]["spins_since_last_seen"] == 1
    assert by_number["0"]["count"] == 1
    assert by_number["0"]["spins_since_last_seen"] == 2
    assert by_number["5"]["count"] == 0
    assert by_number["5"]["spins_since_last_seen"] is None
    assert by_number["5"]["never_seen"] is True

    hot_nums = [entry["number"] for entry in table["hot_numbers"]]
    assert hot_nums == ["17", "29", "0"]

    cold_nums = [entry["number"] for entry in table["cold_numbers"]]
    assert len(cold_nums) == 5
    assert all(entry["count"] == 0 for entry in table["cold_numbers"])

    overdue_nums = [entry["number"] for entry in table["most_overdue_numbers"]]
    assert len(overdue_nums) == 5
    assert all(entry["never_seen"] is True for entry in table["most_overdue_numbers"])



