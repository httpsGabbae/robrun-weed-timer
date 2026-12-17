import time
from typing import Any

import cv2
import numpy as np

from .preprocess_roulette_images_for_ocr import (
    ensure_three_channel_bgr,
    extract_recognition_settings,
    read_profile_field,
    validate_resolution_drift,
)
from .run_pluggable_ocr_and_template_adapters import get_valid_numbers_for_variant


ROBRUN_TABLE_GRID_ROWS: list[list[str]] = [
    ["3", "6", "9", "12", "15", "18", "21", "24", "27", "30", "33", "36"],
    ["2", "5", "8", "11", "14", "17", "20", "23", "26", "29", "32", "35"],
    ["1", "4", "7", "10", "13", "16", "19", "22", "25", "28", "31", "34"],
]

RED_ROULETTE_NUMBERS: set[str] = {
    "1", "3", "5", "7", "9", "12", "14", "16", "18",
    "19", "21", "23", "25", "27", "30", "32", "34", "36",
}

# Normalized [x, y] corners of ROB RUN's 1-36 betting grid: TL (3), TR (36), BR (34), BL (1).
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

CANONICAL_CELL_WIDTH = 100
CANONICAL_CELL_HEIGHT = 120
CANONICAL_HEADSPACE_TOP = 40

MIN_DOLLY_AREA_PIXELS = 150
MAX_DOLLY_AREA_PIXELS = 12000
MIN_DOLLY_BOX_WIDTH = 12
MIN_DOLLY_BOX_HEIGHT = 18

_LEARNED_DOLLY_COLOR_CACHE: dict[int, dict[str, Any]] = {}


def set_cached_learned_dolly_color_profile(
    profile_id: int,
    learned_color_profile: dict[str, Any] | None,
) -> None:
    if learned_color_profile is None:
        _LEARNED_DOLLY_COLOR_CACHE.pop(int(profile_id), None)
    else:
        _LEARNED_DOLLY_COLOR_CACHE[int(profile_id)] = dict(learned_color_profile)


def get_cached_learned_dolly_color_profile(profile_id: int | None) -> dict[str, Any] | None:
    if profile_id is None:
        return None
    cached = _LEARNED_DOLLY_COLOR_CACHE.get(int(profile_id))
    return dict(cached) if cached is not None else None


def clear_cached_learned_dolly_color_profiles() -> None:
    _LEARNED_DOLLY_COLOR_CACHE.clear()


def normalize_table_quad(raw_table_quad: Any) -> list[list[float]]:
    if not isinstance(raw_table_quad, (list, tuple)) or len(raw_table_quad) != 4:
        return [list(corner) for corner in DEFAULT_ROBRUN_TABLE_QUAD]

    normalized_corners: list[list[float]] = []
    for corner in raw_table_quad:
        if not isinstance(corner, (list, tuple)) or len(corner) != 2:
            return [list(default_corner) for default_corner in DEFAULT_ROBRUN_TABLE_QUAD]
        try:
            corner_x = float(corner[0])
            corner_y = float(corner[1])
        except (TypeError, ValueError):
            return [list(default_corner) for default_corner in DEFAULT_ROBRUN_TABLE_QUAD]
        normalized_corners.append([corner_x, corner_y])

    return normalized_corners


def resolve_effective_dolly_color_profile(
    base_color_profile: dict[str, Any] | None,
    learned_color_profile: dict[str, Any] | None = None,
) -> dict[str, int]:
    merged = dict(DEFAULT_DOLLY_COLOR_PROFILE)
    if isinstance(base_color_profile, dict):
        for key in DEFAULT_DOLLY_COLOR_PROFILE:
            if key in base_color_profile and base_color_profile[key] is not None:
                merged[key] = int(round(float(base_color_profile[key])))

    # Adaptive widening from confirmed samples stays within hard guardrails so felt/chips never leak in.
    if isinstance(learned_color_profile, dict):
        if learned_color_profile.get("h_min") is not None:
            merged["h_min"] = max(9, min(merged["h_min"], int(round(float(learned_color_profile["h_min"])))))
        if learned_color_profile.get("h_max") is not None:
            merged["h_max"] = min(29, max(merged["h_max"], int(round(float(learned_color_profile["h_max"])))))
        if learned_color_profile.get("s_min") is not None:
            merged["s_min"] = max(155, min(merged["s_min"], int(round(float(learned_color_profile["s_min"])))))
        if learned_color_profile.get("v_min") is not None:
            merged["v_min"] = max(65, min(merged["v_min"], int(round(float(learned_color_profile["v_min"])))))
        if learned_color_profile.get("r_minus_g_min") is not None:
            merged["r_minus_g_min"] = max(
                15, min(merged["r_minus_g_min"], int(round(float(learned_color_profile["r_minus_g_min"]))))
            )
        if learned_color_profile.get("g_minus_b_min") is not None:
            merged["g_minus_b_min"] = max(
                20, min(merged["g_minus_b_min"], int(round(float(learned_color_profile["g_minus_b_min"]))))
            )
        if learned_color_profile.get("r_min") is not None:
            merged["r_min"] = max(75, min(merged["r_min"], int(round(float(learned_color_profile["r_min"])))))

    return merged


def learn_dolly_color_profile_from_cell_crop(cell_crop_bgr: np.ndarray) -> dict[str, Any] | None:
    if cell_crop_bgr is None or cell_crop_bgr.size == 0:
        return None

    validated_crop = ensure_three_channel_bgr(cell_crop_bgr)
    hsv_crop = cv2.cvtColor(validated_crop, cv2.COLOR_BGR2HSV)

    blue_channel = validated_crop[:, :, 0].astype(np.int16)
    green_channel = validated_crop[:, :, 1].astype(np.int16)
    red_channel = validated_crop[:, :, 2].astype(np.int16)
    hue_channel = hsv_crop[:, :, 0]
    saturation_channel = hsv_crop[:, :, 1]
    value_channel = hsv_crop[:, :, 2]

    broad_gold_mask = (
        (hue_channel >= 9)
        & (hue_channel <= 29)
        & (saturation_channel >= 120)
        & (value_channel >= 60)
        & ((red_channel - green_channel) >= 14)
        & ((green_channel - blue_channel) >= 18)
        & (red_channel >= 75)
    )
    gold_pixel_count = int(np.count_nonzero(broad_gold_mask))
    if gold_pixel_count < 80:
        return None

    gold_hues = hue_channel[broad_gold_mask].astype(np.float32)
    gold_saturations = saturation_channel[broad_gold_mask].astype(np.float32)
    gold_values = value_channel[broad_gold_mask].astype(np.float32)
    gold_reds = red_channel[broad_gold_mask].astype(np.float32)
    gold_greens = green_channel[broad_gold_mask].astype(np.float32)
    gold_blues = blue_channel[broad_gold_mask].astype(np.float32)
    gold_r_minus_g = gold_reds - gold_greens
    gold_g_minus_b = gold_greens - gold_blues

    learned_h_min = max(9, min(14, int(round(float(np.percentile(gold_hues, 10)) - 2.0))))
    learned_h_max = max(23, min(29, int(round(float(np.percentile(gold_hues, 90)) + 2.0))))
    learned_s_min = max(155, min(175, int(round(float(np.percentile(gold_saturations, 15)) - 8.0))))
    learned_v_min = max(65, min(100, int(round(float(np.percentile(gold_values, 15)) - 10.0))))
    learned_rg_min = max(15, min(28, int(round(float(np.percentile(gold_r_minus_g, 15)) - 5.0))))
    learned_gb_min = max(20, min(35, int(round(float(np.percentile(gold_g_minus_b, 15)) - 5.0))))
    learned_r_min = max(75, min(115, int(round(float(np.percentile(gold_reds, 15)) - 10.0))))

    return {
        "h_min": learned_h_min,
        "h_max": learned_h_max,
        "s_min": learned_s_min,
        "v_min": learned_v_min,
        "r_minus_g_min": learned_rg_min,
        "g_minus_b_min": learned_gb_min,
        "r_min": learned_r_min,
        "sample_pixel_count": gold_pixel_count,
        "median_hsv": [
            int(round(float(np.median(gold_hues)))),
            int(round(float(np.median(gold_saturations)))),
            int(round(float(np.median(gold_values)))),
        ],
        "median_bgr": [
            int(round(float(np.median(gold_blues)))),
            int(round(float(np.median(gold_greens)))),
            int(round(float(np.median(gold_reds)))),
        ],
    }


def merge_learned_dolly_color_profile(
    existing_profile: dict[str, Any] | None,
    new_sample_profile: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(existing_profile, dict) or not existing_profile.get("sample_count"):
        merged = dict(new_sample_profile)
        merged["sample_count"] = 1
        return merged

    previous_count = max(1, int(existing_profile.get("sample_count", 1)))
    new_count = previous_count + 1
    blend_weight = max(0.15, 1.0 / float(new_count))

    merged: dict[str, Any] = {"sample_count": new_count}
    for key in DEFAULT_DOLLY_COLOR_PROFILE:
        old_value = float(existing_profile.get(key, DEFAULT_DOLLY_COLOR_PROFILE[key]))
        incoming_value = float(new_sample_profile.get(key, DEFAULT_DOLLY_COLOR_PROFILE[key]))
        merged[key] = int(round(old_value * (1.0 - blend_weight) + incoming_value * blend_weight))

    merged["median_hsv"] = new_sample_profile.get("median_hsv")
    merged["median_bgr"] = new_sample_profile.get("median_bgr")
    merged["sample_pixel_count"] = new_sample_profile.get("sample_pixel_count")
    return merged


def _classify_number_color_hint(detected_number: str | None) -> str:
    if detected_number is None:
        return "unknown"
    if detected_number in {"0", "00"}:
        return "green"
    if detected_number in RED_ROULETTE_NUMBERS:
        return "red"
    return "black"


def _map_canonical_point_to_number(
    base_x: float,
    base_y: float,
    pad_left: int,
    canonical_width: int,
    canonical_height: int,
) -> tuple[str | None, int | None, int | None]:
    # Require the dolly's base (80% down its body) to sit inside the felt grid, never on the top wooden rail.
    if base_y < (CANONICAL_HEADSPACE_TOP + 4) or base_y > canonical_height:
        return None, None, None

    if 0.0 <= base_x < float(pad_left):
        return "0", None, -1

    if float(pad_left) <= base_x < float(canonical_width):
        column_index = min(11, max(0, int((base_x - float(pad_left)) / float(CANONICAL_CELL_WIDTH))))
        row_index = min(2, max(0, int((base_y - float(CANONICAL_HEADSPACE_TOP)) / float(CANONICAL_CELL_HEIGHT))))
        return ROBRUN_TABLE_GRID_ROWS[row_index][column_index], row_index, column_index

    return None, None, None


def _extract_canonical_cell_crop(
    warped_table_bgr: np.ndarray,
    mapped_number: str,
    row_index: int | None,
    column_index: int | None,
    pad_left: int,
    dolly_box: tuple[int, int, int, int],
) -> np.ndarray:
    warped_height, warped_width = warped_table_bgr.shape[:2]
    box_x, box_y, box_width, box_height = dolly_box

    if mapped_number == "0" or column_index == -1:
        cell_left = 0
        cell_right = pad_left + 20
        cell_top = max(0, min(box_y - 16, CANONICAL_HEADSPACE_TOP))
        cell_bottom = min(warped_height, max(box_y + box_height + 24, cell_top + 200))
    else:
        assert row_index is not None and column_index is not None
        cell_left = pad_left + column_index * CANONICAL_CELL_WIDTH - 24
        cell_right = pad_left + (column_index + 1) * CANONICAL_CELL_WIDTH + 24
        cell_top = CANONICAL_HEADSPACE_TOP + row_index * CANONICAL_CELL_HEIGHT - 40
        cell_bottom = CANONICAL_HEADSPACE_TOP + (row_index + 1) * CANONICAL_CELL_HEIGHT + 16

    crop_x1 = max(0, min(cell_left, box_x - 16))
    crop_y1 = max(0, min(cell_top, box_y - 16))
    crop_x2 = min(warped_width, max(cell_right, box_x + box_width + 16))
    crop_y2 = min(warped_height, max(cell_bottom, box_y + box_height + 16))

    return warped_table_bgr[crop_y1:crop_y2, crop_x1:crop_x2].copy()


def _project_dolly_box_to_normalized_screen(
    homography_matrix: np.ndarray,
    dolly_box: tuple[int, int, int, int],
    image_width: int,
    image_height: int,
    crop_bounds: dict[str, float] | None,
) -> dict[str, float] | None:
    box_x, box_y, box_width, box_height = dolly_box
    try:
        inverse_homography = np.linalg.inv(homography_matrix)
    except np.linalg.LinAlgError:
        return None

    canonical_corners = np.array(
        [
            [[float(box_x), float(box_y)]],
            [[float(box_x + box_width), float(box_y)]],
            [[float(box_x + box_width), float(box_y + box_height)]],
            [[float(box_x), float(box_y + box_height)]],
        ],
        dtype=np.float32,
    )
    projected_corners = cv2.perspectiveTransform(canonical_corners, inverse_homography).reshape(4, 2)

    local_x1 = float(np.min(projected_corners[:, 0])) / float(max(1, image_width))
    local_y1 = float(np.min(projected_corners[:, 1])) / float(max(1, image_height))
    local_x2 = float(np.max(projected_corners[:, 0])) / float(max(1, image_width))
    local_y2 = float(np.max(projected_corners[:, 1])) / float(max(1, image_height))

    if crop_bounds is not None:
        crop_x = float(crop_bounds["x"])
        crop_y = float(crop_bounds["y"])
        crop_w = float(crop_bounds["width"])
        crop_h = float(crop_bounds["height"])
        full_x1 = crop_x + local_x1 * crop_w
        full_y1 = crop_y + local_y1 * crop_h
        full_x2 = crop_x + local_x2 * crop_w
        full_y2 = crop_y + local_y2 * crop_h
    else:
        full_x1, full_y1, full_x2, full_y2 = local_x1, local_y1, local_x2, local_y2

    clamped_x1 = max(0.0, min(1.0, full_x1))
    clamped_y1 = max(0.0, min(1.0, full_y1))
    clamped_x2 = max(clamped_x1, min(1.0, full_x2))
    clamped_y2 = max(clamped_y1, min(1.0, full_y2))

    return {
        "x": round(clamped_x1, 4),
        "y": round(clamped_y1, 4),
        "width": round(max(0.001, clamped_x2 - clamped_x1), 4),
        "height": round(max(0.001, clamped_y2 - clamped_y1), 4),
    }


def detect_dolly_marker_on_table(
    image_bgr: np.ndarray,
    game_profile: Any = None,
    *,
    crop_bounds: dict[str, float] | None = None,
    learned_color_profile: dict[str, Any] | None = None,
    source_frame_size: tuple[int, int] | None = None,
) -> dict[str, Any]:
    start_clock = time.perf_counter()
    validated_image = ensure_three_channel_bgr(image_bgr)
    image_height, image_width = validated_image.shape[:2]

    settings = extract_recognition_settings(game_profile)
    auto_threshold = float(
        settings.get(
            "auto_accept_threshold",
            settings.get(
                "auto_threshold",
                settings.get("auto_verify_confidence_threshold", 95.0),
            ),
        )
    )
    confirm_threshold = float(
        settings.get(
            "confirm_threshold",
            settings.get("confirm_confidence_threshold", 80.0),
        )
    )

    roulette_variant = str(read_profile_field(game_profile, "roulette_variant", "european") or "european")
    custom_numbers = settings.get("custom_numbers")
    valid_numbers = get_valid_numbers_for_variant(roulette_variant, custom_numbers)

    warnings: list[str] = []
    calibrated_width = read_profile_field(game_profile, "screen_width", None)
    calibrated_height = read_profile_field(game_profile, "screen_height", None)
    if source_frame_size is not None and len(source_frame_size) == 2:
        drift_report = validate_resolution_drift(
            int(source_frame_size[0]),
            int(source_frame_size[1]),
            calibrated_width,
            calibrated_height,
        )
        warnings.extend(drift_report["warnings"])
    elif crop_bounds is None:
        drift_report = validate_resolution_drift(
            image_width,
            image_height,
            calibrated_width,
            calibrated_height,
        )
        warnings.extend(drift_report["warnings"])

    table_quad = normalize_table_quad(settings.get("table_quad"))
    raw_zero_ratio = settings.get("zero_column_ratio", DEFAULT_ZERO_COLUMN_RATIO)
    try:
        zero_column_ratio = max(0.3, min(2.5, float(raw_zero_ratio)))
    except (TypeError, ValueError):
        zero_column_ratio = DEFAULT_ZERO_COLUMN_RATIO

    pad_left = int(round(zero_column_ratio * CANONICAL_CELL_WIDTH))
    canonical_width = pad_left + 12 * CANONICAL_CELL_WIDTH
    canonical_height = CANONICAL_HEADSPACE_TOP + 3 * CANONICAL_CELL_HEIGHT

    source_quad_pixels: list[list[float]] = []
    if crop_bounds is not None:
        crop_x = float(crop_bounds["x"])
        crop_y = float(crop_bounds["y"])
        crop_w = max(1e-6, float(crop_bounds["width"]))
        crop_h = max(1e-6, float(crop_bounds["height"]))
        for corner_x, corner_y in table_quad:
            local_x = (corner_x - crop_x) / crop_w
            local_y = (corner_y - crop_y) / crop_h
            source_quad_pixels.append([local_x * float(image_width), local_y * float(image_height)])
    else:
        for corner_x, corner_y in table_quad:
            source_quad_pixels.append([corner_x * float(image_width), corner_y * float(image_height)])

    source_points = np.array(source_quad_pixels, dtype=np.float32)
    destination_points = np.array(
        [
            [float(pad_left), float(CANONICAL_HEADSPACE_TOP)],
            [float(pad_left + 12 * CANONICAL_CELL_WIDTH), float(CANONICAL_HEADSPACE_TOP)],
            [float(pad_left + 12 * CANONICAL_CELL_WIDTH), float(CANONICAL_HEADSPACE_TOP + 3 * CANONICAL_CELL_HEIGHT)],
            [float(pad_left), float(CANONICAL_HEADSPACE_TOP + 3 * CANONICAL_CELL_HEIGHT)],
        ],
        dtype=np.float32,
    )

    homography_matrix = cv2.getPerspectiveTransform(source_points, destination_points)
    warped_table_bgr = cv2.warpPerspective(
        validated_image,
        homography_matrix,
        (canonical_width, canonical_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )

    raw_profile_id = read_profile_field(game_profile, "id", None)
    profile_id_int = int(raw_profile_id) if raw_profile_id is not None else None
    effective_learned_profile = (
        learned_color_profile
        or settings.get("learned_dolly_color_profile")
        or get_cached_learned_dolly_color_profile(profile_id_int)
    )
    color_profile = resolve_effective_dolly_color_profile(
        settings.get("dolly_color_profile"),
        effective_learned_profile,
    )

    warped_hsv = cv2.cvtColor(warped_table_bgr, cv2.COLOR_BGR2HSV)
    hue_channel = warped_hsv[:, :, 0]
    saturation_channel = warped_hsv[:, :, 1]
    value_channel = warped_hsv[:, :, 2]

    # Verify the green roulette felt is actually in view across both halves of the 1-36 grid.
    # During ROB RUN wheel spins or camera pans, the wooden/brass wheel replaces the felt.
    grid_hue = hue_channel[CANONICAL_HEADSPACE_TOP:, pad_left:]
    grid_sat = saturation_channel[CANONICAL_HEADSPACE_TOP:, pad_left:]
    grid_val = value_channel[CANONICAL_HEADSPACE_TOP:, pad_left:]
    felt_green_mask = (
        (grid_hue >= 38)
        & (grid_hue <= 88)
        & (grid_sat >= 40)
        & (grid_val >= 35)
    )
    mid_grid_column = felt_green_mask.shape[1] // 2
    left_green_ratio = float(np.mean(felt_green_mask[:, :mid_grid_column]))
    right_green_ratio = float(np.mean(felt_green_mask[:, mid_grid_column:]))
    preprocessing_version = f"dolly_cv_v2_h{color_profile['h_min']}_{color_profile['h_max']}_s{color_profile['s_min']}"

    if min(left_green_ratio, right_green_ratio) < 0.25:
        elapsed_ms = round((time.perf_counter() - start_clock) * 1000.0, 2)
        return {
            "detected_number": None,
            "confidence": 0.0,
            "recognition_method": "dolly_marker_cv",
            "detection_mode": "dolly_marker",
            "processing_time_ms": elapsed_ms,
            "validation_status": "wheel_or_camera_away",
            "raw_text": "",
            "preprocessing_version": preprocessing_version,
            "detected_color_hint": "unknown",
            "warnings": warnings,
            "chip_occlusion_detected": False,
            "dolly_found": False,
            "dolly_bbox_normalized": None,
            "cell_crop_bgr": None,
            "dolly_stats": {
                "table_visible": False,
                "left_green_ratio": round(left_green_ratio, 3),
                "right_green_ratio": round(right_green_ratio, 3),
                "candidate_count": 0,
            },
        }

    blue_channel = warped_table_bgr[:, :, 0].astype(np.int16)
    green_channel = warped_table_bgr[:, :, 1].astype(np.int16)
    red_channel = warped_table_bgr[:, :, 2].astype(np.int16)

    gold_binary_mask = (
        (hue_channel >= color_profile["h_min"])
        & (hue_channel <= color_profile["h_max"])
        & (saturation_channel >= color_profile["s_min"])
        & (value_channel >= color_profile["v_min"])
        & ((red_channel - green_channel) >= color_profile["r_minus_g_min"])
        & ((green_channel - blue_channel) >= color_profile["g_minus_b_min"])
        & (red_channel >= color_profile["r_min"])
    ).astype(np.uint8) * 255

    open_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    close_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 13))
    cleaned_mask = cv2.morphologyEx(gold_binary_mask, cv2.MORPH_OPEN, open_kernel)
    cleaned_mask = cv2.morphologyEx(cleaned_mask, cv2.MORPH_CLOSE, close_kernel)

    component_count, label_matrix, component_stats, _centroids = cv2.connectedComponentsWithStats(
        cleaned_mask, connectivity=8
    )

    candidates: list[dict[str, Any]] = []
    for label_index in range(1, component_count):
        box_x = int(component_stats[label_index, cv2.CC_STAT_LEFT])
        box_y = int(component_stats[label_index, cv2.CC_STAT_TOP])
        box_width = int(component_stats[label_index, cv2.CC_STAT_WIDTH])
        box_height = int(component_stats[label_index, cv2.CC_STAT_HEIGHT])
        pixel_area = int(component_stats[label_index, cv2.CC_STAT_AREA])

        if (
            pixel_area < MIN_DOLLY_AREA_PIXELS
            or pixel_area > MAX_DOLLY_AREA_PIXELS
            or box_width < MIN_DOLLY_BOX_WIDTH
            or box_height < MIN_DOLLY_BOX_HEIGHT
            or box_width > int(CANONICAL_CELL_WIDTH * 1.45)
            or box_height > int(CANONICAL_CELL_HEIGHT * 1.65)
        ):
            continue

        aspect_ratio = float(box_height) / float(max(1, box_width))
        if aspect_ratio < 0.65 or aspect_ratio > 4.2:
            continue

        base_x = float(box_x) + float(box_width) * 0.50
        base_y = float(box_y) + float(box_height) * 0.80
        mapped_number, row_index, column_index = _map_canonical_point_to_number(
            base_x,
            base_y,
            pad_left,
            canonical_width,
            canonical_height,
        )
        if mapped_number is None or mapped_number not in valid_numbers:
            continue

        blob_slice_mask = label_matrix[box_y : box_y + box_height, box_x : box_x + box_width] == label_index
        patch_saturations = saturation_channel[box_y : box_y + box_height, box_x : box_x + box_width]
        patch_values = value_channel[box_y : box_y + box_height, box_x : box_x + box_width]
        blob_values = patch_values[blob_slice_mask]
        blob_saturations = patch_saturations[blob_slice_mask]

        # Reject flat yellow/gold 50k betting chips (lower gold saturation + white dashed rim/text)
        # while keeping solid metallic gold dollies (median saturation ~205-215, zero white rim).
        median_saturation = float(np.median(blob_saturations)) if blob_saturations.size > 0 else 0.0
        white_rim_ratio = float(np.mean((patch_saturations < 80) & (patch_values > 160)))
        if median_saturation < 178.0:
            continue
        if white_rim_ratio >= 0.015 and median_saturation < 195.0:
            continue

        if 1.15 <= aspect_ratio <= 3.2:
            aspect_multiplier = 1.40
        elif 0.85 <= aspect_ratio < 1.15:
            aspect_multiplier = 1.00
        else:
            aspect_multiplier = 0.65

        metallic_multiplier = 1.0
        if blob_values.size > 0:
            value_contrast = float(np.percentile(blob_values, 90) - np.percentile(blob_values, 20))
            if value_contrast >= 25.0:
                metallic_multiplier += 0.08
            if median_saturation >= 185.0:
                metallic_multiplier += 0.07

        candidate_score = float(pixel_area) * aspect_multiplier * metallic_multiplier
        candidates.append(
            {
                "number": mapped_number,
                "row_index": row_index,
                "column_index": column_index,
                "box": (box_x, box_y, box_width, box_height),
                "area": pixel_area,
                "aspect_ratio": round(aspect_ratio, 3),
                "score": round(candidate_score, 2),
                "base_point": (round(base_x, 1), round(base_y, 1)),
            }
        )

    candidates.sort(key=lambda item: item["score"], reverse=True)
    total_gold_area_ratio = float(np.count_nonzero(cleaned_mask)) / float(max(1, cleaned_mask.size))

    if total_gold_area_ratio > 0.035 or len(candidates) >= 4:
        elapsed_ms = round((time.perf_counter() - start_clock) * 1000.0, 2)
        return {
            "detected_number": None,
            "confidence": 0.0,
            "recognition_method": "dolly_marker_cv",
            "detection_mode": "dolly_marker",
            "processing_time_ms": elapsed_ms,
            "validation_status": "wheel_or_camera_away",
            "raw_text": "",
            "preprocessing_version": preprocessing_version,
            "detected_color_hint": "unknown",
            "warnings": warnings,
            "chip_occlusion_detected": False,
            "dolly_found": False,
            "dolly_bbox_normalized": None,
            "cell_crop_bgr": None,
            "dolly_stats": {
                "table_visible": False,
                "left_green_ratio": round(left_green_ratio, 3),
                "right_green_ratio": round(right_green_ratio, 3),
                "total_gold_area_ratio": round(total_gold_area_ratio, 4),
                "candidate_count": len(candidates),
            },
        }

    if not candidates:
        elapsed_ms = round((time.perf_counter() - start_clock) * 1000.0, 2)
        return {
            "detected_number": None,
            "confidence": 0.0,
            "recognition_method": "dolly_marker_cv",
            "detection_mode": "dolly_marker",
            "processing_time_ms": elapsed_ms,
            "validation_status": "no_dolly_present",
            "raw_text": "",
            "preprocessing_version": preprocessing_version,
            "detected_color_hint": "unknown",
            "warnings": warnings,
            "chip_occlusion_detected": False,
            "dolly_found": False,
            "dolly_bbox_normalized": None,
            "cell_crop_bgr": None,
            "dolly_stats": {
                "table_visible": True,
                "left_green_ratio": round(left_green_ratio, 3),
                "right_green_ratio": round(right_green_ratio, 3),
                "candidate_count": 0,
            },
        }

    best_candidate = candidates[0]
    runner_up_score = float(candidates[1]["score"]) if len(candidates) > 1 else 0.0
    uniqueness_ratio = (
        float(best_candidate["score"]) / runner_up_score
        if runner_up_score > 0.0
        else 99.0
    )

    best_area = int(best_candidate["area"])
    best_aspect = float(best_candidate["aspect_ratio"])
    best_score = float(best_candidate["score"])

    if best_area >= 450 and 1.10 <= best_aspect <= 3.4 and best_score >= 600.0 and uniqueness_ratio >= 2.2:
        score_bonus = min(3.6, (best_score - 600.0) / 350.0)
        uniqueness_bonus = 0.6 if uniqueness_ratio >= 4.0 else 0.0
        confidence = min(99.2, 95.0 + score_bonus + uniqueness_bonus)
    elif best_area >= 220 and best_score >= 280.0 and uniqueness_ratio >= 1.45:
        score_fraction = min(1.0, (best_score - 280.0) / 900.0)
        uniqueness_penalty = 0.0 if uniqueness_ratio >= 2.0 else 4.0
        confidence = max(80.5, min(94.5, 84.0 + score_fraction * 10.5 - uniqueness_penalty))
    else:
        score_fraction = min(1.0, best_score / 450.0)
        confidence = max(50.0, min(79.0, 55.0 + score_fraction * 24.0))

    confidence = round(confidence, 2)
    if confidence >= auto_threshold:
        validation_status = "valid_auto_eligible"
    elif confidence >= confirm_threshold:
        validation_status = "needs_confirmation"
    else:
        validation_status = "low_confidence"

    detected_number = str(best_candidate["number"])
    cell_crop_bgr = _extract_canonical_cell_crop(
        warped_table_bgr,
        detected_number,
        best_candidate["row_index"],
        best_candidate["column_index"],
        pad_left,
        best_candidate["box"],
    )
    dolly_bbox_normalized = _project_dolly_box_to_normalized_screen(
        homography_matrix,
        best_candidate["box"],
        image_width,
        image_height,
        crop_bounds,
    )

    elapsed_ms = round((time.perf_counter() - start_clock) * 1000.0, 2)
    return {
        "detected_number": detected_number,
        "confidence": confidence,
        "recognition_method": "dolly_marker_cv",
        "detection_mode": "dolly_marker",
        "processing_time_ms": elapsed_ms,
        "validation_status": validation_status,
        "raw_text": detected_number,
        "preprocessing_version": preprocessing_version,
        "detected_color_hint": _classify_number_color_hint(detected_number),
        "warnings": warnings,
        "chip_occlusion_detected": False,
        "dolly_found": True,
        "dolly_bbox_normalized": dolly_bbox_normalized,
        "cell_crop_bgr": cell_crop_bgr,
        "dolly_stats": {
            "table_visible": True,
            "left_green_ratio": round(left_green_ratio, 3),
            "right_green_ratio": round(right_green_ratio, 3),
            "area": best_area,
            "box_width": best_candidate["box"][2],
            "box_height": best_candidate["box"][3],
            "aspect_ratio": best_aspect,
            "score": best_score,
            "runner_up_score": round(runner_up_score, 2),
            "uniqueness_ratio": round(min(99.0, uniqueness_ratio), 2),
            "candidate_count": len(candidates),
        },
    }
