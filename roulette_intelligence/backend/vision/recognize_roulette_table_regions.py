import math
import time
from typing import Any

import cv2
import numpy as np

from .detect_roulette_table_dolly_marker import detect_dolly_marker_on_table
from .preprocess_roulette_images_for_ocr import (
    compute_preprocessing_version,
    crop_normalized_region,
    detect_roulette_color_hint,
    ensure_three_channel_bgr,
    extract_recognition_settings,
    read_profile_field,
    validate_resolution_drift,
    warp_perspective_region,
)
from .run_pluggable_ocr_and_template_adapters import (
    CombinedRecognitionAdapter,
    NumberRecognitionAdapter,
    OpenCvTemplateMatcherAdapter,
    RapidOcrEngineAdapter,
    get_valid_numbers_for_variant,
)


ROBRUN_REFERENCE_WIDTH = 1280
ROBRUN_REFERENCE_HEIGHT = 598

ROBRUN_GRID_ROWS: list[list[str]] = [
    ["3", "6", "9", "12", "15", "18", "21", "24", "27", "30", "33", "36"],
    ["2", "5", "8", "11", "14", "17", "20", "23", "26", "29", "32", "35"],
    ["1", "4", "7", "10", "13", "16", "19", "22", "25", "28", "31", "34"],
]

DEFAULT_ROBRUN_NORMALIZED_REGIONS: dict[str, dict[str, float]] = {
    "winning_number": {"x": 0.44, "y": 0.14, "width": 0.12, "height": 0.14},
    "countdown_timer": {"x": 0.44, "y": 0.02, "width": 0.12, "height": 0.08},
    "total_bet": {"x": 0.78, "y": 0.02, "width": 0.20, "height": 0.08},
    "betting_grid": {"x": 0.16, "y": 0.46, "width": 0.68, "height": 0.28},
    "dozens": {"x": 0.16, "y": 0.74, "width": 0.68, "height": 0.09},
    "outside_bets": {"x": 0.16, "y": 0.83, "width": 0.68, "height": 0.09},
    "payout_columns": {"x": 0.84, "y": 0.46, "width": 0.07, "height": 0.28},
    "chips": {"x": 0.10, "y": 0.42, "width": 0.82, "height": 0.52},
}

_DEFAULT_COMBINED_ADAPTER: CombinedRecognitionAdapter | None = None


def get_default_recognition_adapter(
    templates_directory: str | None = None,
) -> CombinedRecognitionAdapter:
    global _DEFAULT_COMBINED_ADAPTER
    if templates_directory:
        return CombinedRecognitionAdapter(
            ocr_adapter=RapidOcrEngineAdapter(),
            template_adapter=OpenCvTemplateMatcherAdapter(
                templates_directory=templates_directory
            ),
        )
    if _DEFAULT_COMBINED_ADAPTER is None:
        _DEFAULT_COMBINED_ADAPTER = CombinedRecognitionAdapter()
    return _DEFAULT_COMBINED_ADAPTER


def classify_hsv_chip_color(hue: float, saturation: float, value: float) -> str:
    if value < 65:
        return "black"
    if saturation < 45:
        return "white" if value >= 165 else "gray"
    if hue < 12 or hue >= 165:
        return "red"
    if 12 <= hue < 36:
        return "yellow_gold"
    if 36 <= hue < 86:
        return "green"
    if 86 <= hue < 132:
        return "blue"
    return "purple"


def _evaluate_circle_as_chip(
    image_bgr: np.ndarray,
    gray_image: np.ndarray,
    hsv_image: np.ndarray,
    center_x: float,
    center_y: float,
    radius: float,
) -> tuple[bool, float, str]:
    image_height, image_width = gray_image.shape[:2]
    if radius < 8.0:
        return False, 0.0, "unknown"

    grid_y, grid_x = np.ogrid[:image_height, :image_width]
    distance_squared = (grid_x - center_x) ** 2 + (grid_y - center_y) ** 2

    outer_rim_mask = (distance_squared >= (radius * 0.78) ** 2) & (
        distance_squared <= (radius * 1.03) ** 2
    )
    mid_ring_mask = (distance_squared >= (radius * 0.52) ** 2) & (
        distance_squared <= (radius * 0.74) ** 2
    )
    inner_core_mask = distance_squared <= (radius * 0.45) ** 2
    outside_bg_mask = (distance_squared >= (radius * 1.15) ** 2) & (
        distance_squared <= (radius * 1.48) ** 2
    )

    if (
        int(np.count_nonzero(outer_rim_mask)) < 16
        or int(np.count_nonzero(mid_ring_mask)) < 12
        or int(np.count_nonzero(inner_core_mask)) < 8
    ):
        return False, 0.0, "unknown"

    # Reject hollow monochrome text loops (digits 0, 6, 8, 9) whose interior matches the surrounding background.
    rim_bgr_mean = np.mean(image_bgr[outer_rim_mask].astype(np.float32), axis=0)
    core_bgr_mean = np.mean(image_bgr[inner_core_mask].astype(np.float32), axis=0)
    rim_hsv = hsv_image[outer_rim_mask]
    mid_hsv = hsv_image[mid_ring_mask]
    rim_saturation = float(np.mean(rim_hsv[:, 1]))
    mid_saturation = float(np.mean(mid_hsv[:, 1]))
    rim_hue = float(np.median(rim_hsv[:, 0]))
    rim_val = float(np.mean(rim_hsv[:, 2]))

    if int(np.count_nonzero(outside_bg_mask)) >= 16:
        outside_bgr_median = np.median(image_bgr[outside_bg_mask].astype(np.float32), axis=0)
        core_vs_outside_color_dist = float(np.linalg.norm(core_bgr_mean - outside_bgr_median))
        rim_vs_outside_color_dist = float(np.linalg.norm(rim_bgr_mean - outside_bgr_median))
        # A hollow white/gray digit stroke has low saturation and identical background inside and outside.
        if rim_saturation < 55.0 and core_vs_outside_color_dist < 28.0:
            return False, 0.0, "unknown"
        if rim_vs_outside_color_dist < 18.0:
            return False, 0.0, "unknown"

        # Check perimeter continuity: a real chip has an opaque continuous rim differing from outside background
        # (rejects ghost Hough circles hallucinated across adjacent digits like "00" on colored felt/badge).
        rim_pixels = image_bgr[outer_rim_mask].astype(np.float32)
        rim_non_bg_ratio = float(
            np.mean(np.linalg.norm(rim_pixels - outside_bgr_median, axis=1) >= 26.0)
        )
        if rim_non_bg_ratio < 0.78:
            return False, 0.0, "unknown"

    # Sample angles around the outer rim and concentric inner ring to detect chip stripes/inlays.
    sample_angles = np.linspace(0.0, 2.0 * math.pi, num=36, endpoint=False)
    rim_samples: list[float] = []
    inner_ring_samples: list[float] = []
    for angle in sample_angles:
        rim_x = int(round(center_x + radius * 0.90 * math.cos(angle)))
        rim_y = int(round(center_y + radius * 0.90 * math.sin(angle)))
        in_x = int(round(center_x + radius * 0.65 * math.cos(angle)))
        in_y = int(round(center_y + radius * 0.65 * math.sin(angle)))
        if 0 <= rim_x < image_width and 0 <= rim_y < image_height:
            rim_samples.append(float(gray_image[rim_y, rim_x]))
        if 0 <= in_x < image_width and 0 <= in_y < image_height:
            inner_ring_samples.append(float(gray_image[in_y, in_x]))

    if len(rim_samples) < 28 or len(inner_ring_samples) < 28:
        return False, 0.0, "unknown"

    rim_angular_std = float(np.std(rim_samples))
    rim_mean = float(np.mean(gray_image[outer_rim_mask]))
    mid_mean = float(np.mean(gray_image[mid_ring_mask]))
    core_mean = float(np.mean(gray_image[inner_core_mask]))

    # True concentric inner chip ring differs from the outer rim around almost the full 360 degrees
    # (rejects digits like "23" sitting inside a plain solid circular roulette badge).
    inner_ring_diff_coverage = float(
        np.mean(np.abs(np.array(inner_ring_samples) - rim_mean) >= 20.0)
    )

    # Check periodic alternating bright/dark transitions around the outer rim (classic chip edge dashes).
    rim_centered = np.array(rim_samples) - float(np.mean(rim_samples))
    sign_changes = int(np.sum((rim_centered[:-1] * rim_centered[1:]) < -250.0))

    has_dashed_chip_rim = rim_angular_std >= 24.0 and sign_changes >= 5
    has_concentric_ring_contrast = (
        inner_ring_diff_coverage >= 0.72
        and (rim_saturation >= 55.0 or mid_saturation >= 55.0)
        and abs(rim_mean - mid_mean) >= 22.0
        and abs(mid_mean - core_mean) >= 20.0
    )
    has_colorful_rim_with_inlay = (
        inner_ring_diff_coverage >= 0.72
        and rim_saturation >= 70.0
        and abs(rim_saturation - mid_saturation) >= 45.0
        and abs(rim_mean - mid_mean) >= 20.0
    )

    color_cluster = classify_hsv_chip_color(rim_hue, rim_saturation, rim_val)

    score = 0.0
    if has_dashed_chip_rim:
        score += 0.60
    if has_concentric_ring_contrast:
        score += 0.50
    if has_colorful_rim_with_inlay:
        score += 0.45

    is_chip = score >= 0.45
    return is_chip, min(1.0, score), color_cluster


def detect_chip_occlusion(cropped_region_bgr: np.ndarray) -> dict[str, Any]:
    validated_image = ensure_three_channel_bgr(cropped_region_bgr)
    image_height, image_width = validated_image.shape[:2]
    min_side = min(image_height, image_width)
    if min_side < 20:
        return {"chip_occlusion_detected": False, "chip_score": 0.0, "detected_circles": 0}

    gray_image = cv2.cvtColor(validated_image, cv2.COLOR_BGR2GRAY)
    hsv_image = cv2.cvtColor(validated_image, cv2.COLOR_BGR2HSV)
    blurred_gray = cv2.GaussianBlur(gray_image, (5, 5), 1.2)

    min_radius = max(10, int(min_side * 0.20))
    max_radius = max(min_radius + 2, int(min_side * 0.49))

    candidate_circles: list[tuple[float, float, float]] = []

    hough_circles = cv2.HoughCircles(
        blurred_gray,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(10, int(min_side * 0.25)),
        param1=90,
        param2=28,
        minRadius=min_radius,
        maxRadius=max_radius,
    )
    if hough_circles is not None:
        for circle_entry in hough_circles[0]:
            candidate_circles.append(
                (float(circle_entry[0]), float(circle_entry[1]), float(circle_entry[2]))
            )

    edges = cv2.Canny(blurred_gray, 55, 145)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        hull = cv2.convexHull(contour)
        contour_area = cv2.contourArea(hull)
        if contour_area < math.pi * (min_radius ** 2) * 0.72:
            continue
        perimeter = cv2.arcLength(hull, True)
        if perimeter <= 0.0:
            continue
        circularity = (4.0 * math.pi * contour_area) / (perimeter * perimeter)
        if circularity < 0.80:
            continue
        _, _, box_w, box_h = cv2.boundingRect(hull)
        aspect_ratio = float(box_w) / float(max(1, box_h))
        if not (0.86 <= aspect_ratio <= 1.16):
            continue
        (cx, cy), enclosing_radius = cv2.minEnclosingCircle(hull)
        if min_radius <= enclosing_radius <= max_radius:
            candidate_circles.append((float(cx), float(cy), float(enclosing_radius)))

    # When Hough/contours lock onto a chip's crisp inner inlay ring, also evaluate the concentric outer chip rim.
    expanded_candidates = list(candidate_circles)
    for cx, cy, radius in candidate_circles:
        projected_outer = radius * 1.50
        if projected_outer <= max_radius:
            expanded_candidates.append((cx, cy, projected_outer))

    best_chip_score = 0.0
    valid_chip_circles: list[tuple[float, float, float]] = []
    for cx, cy, radius in expanded_candidates:
        is_chip, score, _ = _evaluate_circle_as_chip(
            validated_image, gray_image, hsv_image, cx, cy, radius
        )
        if is_chip:
            valid_chip_circles.append((cx, cy, radius))
            if score > best_chip_score:
                best_chip_score = score

    # Boost score if a validated chip circle also has an explicit concentric inner circle.
    if valid_chip_circles:
        for ax, ay, ar in valid_chip_circles:
            for bx, by, br in candidate_circles:
                outer_r = max(ar, br)
                inner_r = min(ar, br)
                if (
                    outer_r > 0
                    and math.hypot(ax - bx, ay - by) <= outer_r * 0.22
                    and 0.42 <= (inner_r / outer_r) <= 0.84
                ):
                    best_chip_score = max(best_chip_score, 0.90)
                    break

    return {
        "chip_occlusion_detected": best_chip_score >= 0.45,
        "chip_score": round(best_chip_score, 3),
        "detected_circles": len(candidate_circles),
    }


def resolve_profile_region(
    game_profile: Any,
    region_name: str,
) -> dict[str, Any]:
    settings = extract_recognition_settings(game_profile)
    regions_map = settings.get("regions") if isinstance(settings.get("regions"), dict) else {}

    if region_name == "winning_number":
        profile_x = read_profile_field(game_profile, "region_x", None)
        profile_y = read_profile_field(game_profile, "region_y", None)
        profile_w = read_profile_field(game_profile, "region_width", None)
        profile_h = read_profile_field(game_profile, "region_height", None)
        if all(value is not None for value in (profile_x, profile_y, profile_w, profile_h)):
            return {
                "x": float(profile_x),
                "y": float(profile_y),
                "width": float(profile_w),
                "height": float(profile_h),
            }

    candidate = regions_map.get(region_name) or settings.get(region_name)
    if isinstance(candidate, dict) and all(
        key in candidate for key in ("x", "y", "width", "height")
    ):
        resolved = {
            "x": float(candidate["x"]),
            "y": float(candidate["y"]),
            "width": float(candidate["width"]),
            "height": float(candidate["height"]),
        }
        if "perspective_points" in candidate:
            resolved["perspective_points"] = candidate["perspective_points"]
        return resolved

    return dict(DEFAULT_ROBRUN_NORMALIZED_REGIONS[region_name])


def _should_use_dolly_marker_mode(
    settings: dict[str, Any],
    *,
    detection_mode: str | None,
    already_cropped: bool,
    crop_bounds: dict[str, float] | None,
    frame_width: int,
    frame_height: int,
) -> bool:
    if detection_mode == "dolly_marker":
        return True
    if detection_mode == "ocr_badge":
        return False

    profile_mode = str(settings.get("detection_mode") or "ocr_badge").strip().lower()
    if profile_mode != "dolly_marker":
        return False

    if crop_bounds is not None or not already_cropped:
        return True

    # Small single-number badge crops without crop_bounds stay on OCR mode for backwards compatibility.
    return frame_width >= 320 and frame_height >= 160


def recognize_result(
    image_bgr: np.ndarray,
    game_profile: Any = None,
    *,
    already_cropped: bool = False,
    source_frame_size: tuple[int, int] | None = None,
    recognition_adapter: NumberRecognitionAdapter | None = None,
    crop_bounds: dict[str, float] | None = None,
    detection_mode: str | None = None,
    return_cell_crop: bool = False,
) -> dict[str, Any]:
    start_time = time.perf_counter()
    validated_image = ensure_three_channel_bgr(image_bgr)
    frame_height, frame_width = validated_image.shape[:2]

    settings = extract_recognition_settings(game_profile)

    if _should_use_dolly_marker_mode(
        settings,
        detection_mode=detection_mode,
        already_cropped=already_cropped,
        crop_bounds=crop_bounds,
        frame_width=frame_width,
        frame_height=frame_height,
    ):
        dolly_output = detect_dolly_marker_on_table(
            validated_image,
            game_profile=game_profile,
            crop_bounds=crop_bounds,
            source_frame_size=source_frame_size,
        )
        if not return_cell_crop:
            dolly_output.pop("cell_crop_bgr", None)
        return dolly_output

    preprocessing_config = settings.get("preprocessing") if isinstance(settings.get("preprocessing"), dict) else None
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
    if not already_cropped:
        drift_report = validate_resolution_drift(
            frame_width, frame_height, calibrated_width, calibrated_height
        )
        warnings.extend(drift_report["warnings"])
    elif source_frame_size is not None and len(source_frame_size) == 2:
        drift_report = validate_resolution_drift(
            int(source_frame_size[0]),
            int(source_frame_size[1]),
            calibrated_width,
            calibrated_height,
        )
        warnings.extend(drift_report["warnings"])

    if already_cropped or game_profile is None:
        cropped_region = validated_image
    else:
        win_region = resolve_profile_region(game_profile, "winning_number")
        is_full_frame_region = (
            abs(win_region["x"]) < 1e-6
            and abs(win_region["y"]) < 1e-6
            and abs(win_region["width"] - 1.0) < 1e-6
            and abs(win_region["height"] - 1.0) < 1e-6
        )
        if is_full_frame_region:
            cropped_region = validated_image
        else:
            cropped_region = crop_normalized_region(
                validated_image,
                win_region["x"],
                win_region["y"],
                win_region["width"],
                win_region["height"],
            )

    chip_check = detect_chip_occlusion(cropped_region)
    chip_occlusion_detected = bool(chip_check["chip_occlusion_detected"])
    detected_color_hint = detect_roulette_color_hint(cropped_region)

    templates_directory = settings.get("templates_directory")
    active_adapter = recognition_adapter or get_default_recognition_adapter(
        templates_directory=templates_directory if isinstance(templates_directory, str) else None
    )
    raw_profile_id = read_profile_field(game_profile, "id", None)
    resolved_profile_id = int(raw_profile_id) if raw_profile_id is not None else None

    if isinstance(active_adapter, CombinedRecognitionAdapter):
        adapter_output = active_adapter.recognize(
            cropped_region,
            valid_numbers,
            preprocessing_config=preprocessing_config,
            profile_id=resolved_profile_id,
        )
    else:
        adapter_output = active_adapter.recognize(
            cropped_region,
            valid_numbers,
            preprocessing_config=preprocessing_config,
        )

    warnings.extend(adapter_output.get("warnings", []))
    adapter_status = adapter_output.get("status", "unreadable")
    detected_number = adapter_output.get("detected_number")
    confidence = float(adapter_output.get("confidence", 0.0))
    recognition_method = str(adapter_output.get("recognition_method", "unavailable"))
    raw_text = str(adapter_output.get("raw_text", ""))
    preprocessing_version = str(
        adapter_output.get("preprocessing_version")
        or compute_preprocessing_version(preprocessing_config)
    )

    if adapter_status == "ocr_unavailable":
        validation_status = "ocr_unavailable"
        detected_number = None
        confidence = 0.0
    elif chip_occlusion_detected:
        validation_status = "chip_occluded"
        confidence = round(min(confidence, 45.0), 2)
        warnings.append(
            "Circular chip occlusion detected in the winning-number region; auto-recording blocked."
        )
    elif adapter_status == "out_of_range":
        validation_status = "out_of_range"
    elif detected_number is None or adapter_status == "unreadable":
        validation_status = "unreadable"
        detected_number = None
        confidence = 0.0
    elif confidence >= auto_threshold:
        validation_status = "valid_auto_eligible"
    elif confidence >= confirm_threshold:
        validation_status = "needs_confirmation"
    else:
        validation_status = "low_confidence"

    elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
    return {
        "detected_number": detected_number,
        "confidence": round(confidence, 2),
        "recognition_method": recognition_method,
        "detection_mode": "ocr_badge",
        "processing_time_ms": elapsed_ms,
        "validation_status": validation_status,
        "raw_text": raw_text,
        "preprocessing_version": preprocessing_version,
        "detected_color_hint": detected_color_hint,
        "warnings": warnings,
        "chip_occlusion_detected": chip_occlusion_detected,
        "dolly_found": False,
        "dolly_bbox_normalized": None,
    }


def detect_chips_in_table_region(
    table_region_bgr: np.ndarray,
    region_box: dict[str, float],
) -> list[dict[str, Any]]:
    region_height, region_width = table_region_bgr.shape[:2]
    if region_height < 20 or region_width < 20:
        return []

    gray_table = cv2.cvtColor(table_region_bgr, cv2.COLOR_BGR2GRAY)
    hsv_table = cv2.cvtColor(table_region_bgr, cv2.COLOR_BGR2HSV)
    blurred_table = cv2.GaussianBlur(gray_table, (5, 5), 1.2)

    min_radius = max(7, int(min(region_height, region_width) * 0.03))
    max_radius = max(min_radius + 4, int(min(region_height, region_width) * 0.14))

    raw_candidates: list[tuple[float, float, float]] = []
    hough_circles = cv2.HoughCircles(
        blurred_table,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(12, min_radius * 2),
        param1=95,
        param2=24,
        minRadius=min_radius,
        maxRadius=max_radius,
    )
    if hough_circles is not None:
        for circle_entry in hough_circles[0]:
            raw_candidates.append(
                (float(circle_entry[0]), float(circle_entry[1]), float(circle_entry[2]))
            )

    edges = cv2.Canny(blurred_table, 60, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        hull = cv2.convexHull(contour)
        area = cv2.contourArea(hull)
        if area < math.pi * (min_radius ** 2) * 0.65:
            continue
        perimeter = cv2.arcLength(hull, True)
        if perimeter <= 0.0:
            continue
        circularity = (4.0 * math.pi * area) / (perimeter * perimeter)
        if circularity < 0.76:
            continue
        (cx, cy), radius = cv2.minEnclosingCircle(hull)
        if min_radius <= radius <= max_radius:
            raw_candidates.append((float(cx), float(cy), float(radius)))

    expanded_table_candidates = list(raw_candidates)
    for cx, cy, radius in raw_candidates:
        projected_outer = radius * 1.48
        if projected_outer <= max_radius:
            expanded_table_candidates.append((cx, cy, projected_outer))

    # Prefer larger validated outer chip circles over smaller inner rings at the same center.
    expanded_table_candidates.sort(key=lambda item: item[2], reverse=True)

    # Deduplicate overlapping circles before validating chip signatures.
    deduplicated_chips: list[dict[str, Any]] = []
    for cx, cy, radius in expanded_table_candidates:
        is_duplicate = False
        for existing in deduplicated_chips:
            existing_px = existing["_local_x"]
            existing_py = existing["_local_y"]
            if math.hypot(cx - existing_px, cy - existing_py) < max(radius, existing["_local_r"]) * 0.85:
                is_duplicate = True
                break
        if is_duplicate:
            continue

        is_chip, score, color_cluster = _evaluate_circle_as_chip(
            table_region_bgr, gray_table, hsv_table, cx, cy, radius
        )
        if not is_chip:
            continue

        normalized_x = region_box["x"] + (cx / float(region_width)) * region_box["width"]
        normalized_y = region_box["y"] + (cy / float(region_height)) * region_box["height"]
        normalized_radius = (radius / float(max(region_width, region_height))) * max(
            region_box["width"], region_box["height"]
        )
        deduplicated_chips.append(
            {
                "x": round(max(0.0, min(1.0, normalized_x)), 4),
                "y": round(max(0.0, min(1.0, normalized_y)), 4),
                "radius_normalized": round(normalized_radius, 4),
                "color_cluster": color_cluster,
                "chip_confidence": round(score * 100.0, 2),
                "mapped_grid_number": None,
                "_local_x": cx,
                "_local_y": cy,
                "_local_r": radius,
            }
        )

    for chip in deduplicated_chips:
        chip.pop("_local_x", None)
        chip.pop("_local_y", None)
        chip.pop("_local_r", None)

    return deduplicated_chips


def map_normalized_point_to_robrun_grid_number(
    point_x: float,
    point_y: float,
    grid_region: dict[str, Any],
) -> str | None:
    grid_x = float(grid_region["x"])
    grid_y = float(grid_region["y"])
    grid_w = float(grid_region["width"])
    grid_h = float(grid_region["height"])

    if grid_w <= 0.0 or grid_h <= 0.0:
        return None

    perspective_points = grid_region.get("perspective_points")
    if isinstance(perspective_points, (list, tuple)) and len(perspective_points) == 4:
        source_quad = np.array(
            [[float(pt[0]), float(pt[1])] for pt in perspective_points], dtype=np.float32
        )
        unit_square = np.array(
            [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], dtype=np.float32
        )
        homography = cv2.getPerspectiveTransform(source_quad, unit_square)
        point_vec = np.array([[[float(point_x), float(point_y)]]], dtype=np.float32)
        transformed = cv2.perspectiveTransform(point_vec, homography)[0][0]
        relative_x = float(transformed[0])
        relative_y = float(transformed[1])
    else:
        relative_x = (point_x - grid_x) / grid_w
        relative_y = (point_y - grid_y) / grid_h

    if not (0.0 <= relative_x < 1.0 and 0.0 <= relative_y < 1.0):
        return None

    row_index = min(2, max(0, int(relative_y * 3)))
    column_index = min(11, max(0, int(relative_x * 12)))
    return ROBRUN_GRID_ROWS[row_index][column_index]


def build_robrun_grid_cells_metadata(grid_region: dict[str, Any]) -> list[dict[str, Any]]:
    grid_x = float(grid_region["x"])
    grid_y = float(grid_region["y"])
    grid_w = float(grid_region["width"])
    grid_h = float(grid_region["height"])
    cell_width = grid_w / 12.0
    cell_height = grid_h / 3.0

    cells: list[dict[str, Any]] = []
    for row_index, row_numbers in enumerate(ROBRUN_GRID_ROWS):
        for col_index, number_label in enumerate(row_numbers):
            cells.append(
                {
                    "number": number_label,
                    "row": row_index,
                    "column": col_index,
                    "x": round(grid_x + col_index * cell_width, 4),
                    "y": round(grid_y + row_index * cell_height, 4),
                    "width": round(cell_width, 4),
                    "height": round(cell_height, 4),
                }
            )
    return cells


def compute_frame_motion_score(
    current_frame_bgr: np.ndarray,
    previous_frame_bgr: np.ndarray | None,
) -> float:
    if previous_frame_bgr is None:
        return 0.0
    current_small = cv2.resize(
        cv2.cvtColor(current_frame_bgr, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA
    )
    previous_small = cv2.resize(
        cv2.cvtColor(ensure_three_channel_bgr(previous_frame_bgr), cv2.COLOR_BGR2GRAY),
        (160, 90),
        interpolation=cv2.INTER_AREA,
    )
    mean_abs_diff = float(np.mean(np.abs(current_small.astype(np.float32) - previous_small.astype(np.float32))))
    return round(mean_abs_diff / 255.0, 4)


def _point_inside_box(point_x: float, point_y: float, box: dict[str, float]) -> bool:
    return (
        box["x"] <= point_x <= box["x"] + box["width"]
        and box["y"] <= point_y <= box["y"] + box["height"]
    )


def analyze_robrun_table_frame(
    image_bgr: np.ndarray,
    game_profile: Any = None,
    previous_frame_bgr: np.ndarray | None = None,
    recognition_adapter: NumberRecognitionAdapter | None = None,
) -> dict[str, Any]:
    start_time = time.perf_counter()
    validated_image = ensure_three_channel_bgr(image_bgr)
    frame_height, frame_width = validated_image.shape[:2]

    calibrated_width = read_profile_field(game_profile, "screen_width", ROBRUN_REFERENCE_WIDTH)
    calibrated_height = read_profile_field(game_profile, "screen_height", ROBRUN_REFERENCE_HEIGHT)
    resolution_check = validate_resolution_drift(
        frame_width, frame_height, calibrated_width, calibrated_height
    )

    winning_region = resolve_profile_region(game_profile, "winning_number")
    countdown_region = resolve_profile_region(game_profile, "countdown_timer")
    total_bet_region = resolve_profile_region(game_profile, "total_bet")
    betting_grid_region = resolve_profile_region(game_profile, "betting_grid")
    dozens_region = resolve_profile_region(game_profile, "dozens")
    outside_bets_region = resolve_profile_region(game_profile, "outside_bets")
    payout_columns_region = resolve_profile_region(game_profile, "payout_columns")
    chips_region = resolve_profile_region(game_profile, "chips")

    # 1. Winning number: dolly marker mode scans the full perspective table; OCR mode crops the banner box.
    profile_settings = extract_recognition_settings(game_profile)
    if str(profile_settings.get("detection_mode") or "ocr_badge").strip().lower() == "dolly_marker":
        winning_result = recognize_result(
            validated_image,
            game_profile=game_profile,
            already_cropped=False,
            source_frame_size=(frame_width, frame_height),
            recognition_adapter=recognition_adapter,
            detection_mode="dolly_marker",
        )
    else:
        winning_crop = crop_normalized_region(
            validated_image,
            winning_region["x"],
            winning_region["y"],
            winning_region["width"],
            winning_region["height"],
        )
        winning_result = recognize_result(
            winning_crop,
            game_profile=game_profile,
            already_cropped=True,
            source_frame_size=(frame_width, frame_height),
            recognition_adapter=recognition_adapter,
            detection_mode="ocr_badge",
        )

    # 2. Countdown timer (top center) and Total Bet (top right).
    numeric_ocr_adapter = (
        recognition_adapter.ocr_adapter
        if isinstance(recognition_adapter, CombinedRecognitionAdapter)
        else (
            recognition_adapter
            if isinstance(recognition_adapter, RapidOcrEngineAdapter)
            else RapidOcrEngineAdapter()
        )
    )
    countdown_crop = crop_normalized_region(
        validated_image,
        countdown_region["x"],
        countdown_region["y"],
        countdown_region["width"],
        countdown_region["height"],
    )
    countdown_read = numeric_ocr_adapter.recognize_plain_numeric_text(
        countdown_crop, allow_decimal=False
    )
    countdown_seconds = (
        int(countdown_read["value"])
        if countdown_read.get("value") is not None and 0 <= int(countdown_read["value"]) <= 300
        else None
    )

    total_bet_crop = crop_normalized_region(
        validated_image,
        total_bet_region["x"],
        total_bet_region["y"],
        total_bet_region["width"],
        total_bet_region["height"],
    )
    total_bet_read = numeric_ocr_adapter.recognize_plain_numeric_text(
        total_bet_crop, allow_decimal=True
    )
    total_bet_amount = (
        round(float(total_bet_read["value"]), 2)
        if total_bet_read.get("value") is not None and float(total_bet_read["value"]) >= 0.0
        else None
    )

    # 3. Betting grid (perspective-aware 3x12 ROB RUN layout: TOP 3..36, MID 2..35, BOT 1..34).
    perspective_warped = False
    if (
        isinstance(betting_grid_region.get("perspective_points"), (list, tuple))
        and len(betting_grid_region["perspective_points"]) == 4
    ):
        _ = warp_perspective_region(
            validated_image,
            betting_grid_region["perspective_points"],
            output_width=720,
            output_height=180,
        )
        perspective_warped = True

    # 4. Chip detection across the calibrated betting table area.
    chips_crop = crop_normalized_region(
        validated_image,
        chips_region["x"],
        chips_region["y"],
        chips_region["width"],
        chips_region["height"],
    )
    detected_chips = detect_chips_in_table_region(chips_crop, chips_region)

    occupied_grid_numbers: list[str] = []
    dozens_chip_count = 0
    outside_bets_chip_count = 0
    payout_columns_chip_count = 0

    for chip in detected_chips:
        mapped_number = map_normalized_point_to_robrun_grid_number(
            chip["x"], chip["y"], betting_grid_region
        )
        if mapped_number is not None:
            chip["mapped_grid_number"] = mapped_number
            if mapped_number not in occupied_grid_numbers:
                occupied_grid_numbers.append(mapped_number)
        if _point_inside_box(chip["x"], chip["y"], dozens_region):
            dozens_chip_count += 1
        if _point_inside_box(chip["x"], chip["y"], outside_bets_region):
            outside_bets_chip_count += 1
        if _point_inside_box(chip["x"], chip["y"], payout_columns_region):
            payout_columns_chip_count += 1

    # 5. Betting phase inference from countdown + visual motion + winning result display.
    motion_score = compute_frame_motion_score(validated_image, previous_frame_bgr)
    has_valid_winning_banner = winning_result["validation_status"] in (
        "valid_auto_eligible",
        "needs_confirmation",
    )
    if has_valid_winning_banner:
        betting_phase = "RESULT_ANNOUNCED"
    elif countdown_seconds is not None and countdown_seconds > 0:
        betting_phase = "BETTING_OPEN"
    elif countdown_seconds == 0:
        betting_phase = "SPINNING" if motion_score >= 0.05 else "BETTING_CLOSED"
    elif motion_score >= 0.06:
        betting_phase = "SPINNING"
    else:
        betting_phase = "BETTING_CLOSED"

    elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
    return {
        "winning_number": winning_result,
        "countdown_timer": {
            "seconds": countdown_seconds,
            "raw_text": countdown_read.get("raw_text", ""),
            "confidence": countdown_read.get("confidence", 0.0),
            "region": countdown_region,
        },
        "total_bet": {
            "amount": total_bet_amount,
            "raw_text": total_bet_read.get("raw_text", ""),
            "confidence": total_bet_read.get("confidence", 0.0),
            "region": total_bet_region,
        },
        "betting_grid": {
            "layout": "robrun_3x12",
            "rows": [list(row) for row in ROBRUN_GRID_ROWS],
            "region": betting_grid_region,
            "perspective_warped": perspective_warped,
            "cells": build_robrun_grid_cells_metadata(betting_grid_region),
            "occupied_numbers": occupied_grid_numbers,
        },
        "dozens": {
            "region": dozens_region,
            "chip_count": dozens_chip_count,
        },
        "outside_bets": {
            "region": outside_bets_region,
            "chip_count": outside_bets_chip_count,
        },
        "payout_columns": {
            "region": payout_columns_region,
            "chip_count": payout_columns_chip_count,
        },
        "chips": {
            "count": len(detected_chips),
            "detections": detected_chips,
            "region": chips_region,
        },
        "betting_phase": betting_phase,
        "motion_score": motion_score,
        "resolution_check": resolution_check,
        "processing_time_ms": elapsed_ms,
    }
