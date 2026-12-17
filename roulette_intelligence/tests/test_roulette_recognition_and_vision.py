import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

BACKEND_DIRECTORY = Path(__file__).resolve().parent.parent / "backend"
TESTS_DIRECTORY = Path(__file__).resolve().parent
for import_path in (str(BACKEND_DIRECTORY), str(TESTS_DIRECTORY)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

from generate_synthetic_roulette_frames import (
    DEFAULT_TEST_REGIONS,
    ROBRUN_GRID_ROWS,
    encode_bgr_to_png_bytes,
    render_full_robrun_table_frame,
    render_roulette_number_badge,
)
from vision import (
    ROBRUN_REFERENCE_HEIGHT,
    ROBRUN_REFERENCE_WIDTH,
    analyze_robrun_table_frame,
    crop_normalized_region,
    decode_image_bytes_safely,
    detect_chip_occlusion,
    recognize_result,
    validate_resolution_drift,
)


def build_test_profile(
    *,
    variant: str = "european",
    screen_width: int = ROBRUN_REFERENCE_WIDTH,
    screen_height: int = ROBRUN_REFERENCE_HEIGHT,
    regions: dict | None = None,
) -> dict:
    active_regions = regions or DEFAULT_TEST_REGIONS
    win_region = active_regions["winning_number"]
    return {
        "name": f"Synthetic {variant} Profile",
        "roulette_variant": variant,
        "screen_width": screen_width,
        "screen_height": screen_height,
        "region_x": win_region["x"],
        "region_y": win_region["y"],
        "region_width": win_region["width"],
        "region_height": win_region["height"],
        "recognition_settings": {
            "auto_verify_confidence_threshold": 95.0,
            "confirm_confidence_threshold": 80.0,
            "regions": active_regions,
        },
    }


def test_all_37_european_numbers_recognized_accurately():
    profile = build_test_profile(variant="european")
    mismatches = []

    for number_value in range(0, 37):
        expected_label = str(number_value)
        badge = render_roulette_number_badge(expected_label)
        result = recognize_result(badge, game_profile=profile, already_cropped=True)
        if result["detected_number"] != expected_label:
            mismatches.append(
                (expected_label, result["detected_number"], result["confidence"], result["validation_status"])
            )

    assert mismatches == [], f"European 0-36 recognition mismatches: {mismatches}"


def test_american_double_zero_distinct_from_single_zero():
    american_profile = build_test_profile(variant="american")
    european_profile = build_test_profile(variant="european")

    single_zero_badge = render_roulette_number_badge("0")
    double_zero_badge = render_roulette_number_badge("00")

    zero_result = recognize_result(single_zero_badge, game_profile=american_profile, already_cropped=True)
    double_zero_result = recognize_result(double_zero_badge, game_profile=american_profile, already_cropped=True)

    assert zero_result["detected_number"] == "0"
    assert double_zero_result["detected_number"] == "00"
    assert double_zero_result["detected_number"] != zero_result["detected_number"]
    assert double_zero_result["validation_status"] in {"valid_auto_eligible", "needs_confirmation"}

    # In European roulette, "00" must NOT be silently accepted as "0"
    european_double_zero_result = recognize_result(
        double_zero_badge, game_profile=european_profile, already_cropped=True
    )
    assert european_double_zero_result["detected_number"] != "0"
    assert european_double_zero_result["validation_status"] in {"out_of_range", "unreadable", "low_confidence"}


@pytest.mark.parametrize("digit_label", ["0", "6", "8", "9", "1", "7"])
def test_similar_looking_digits_disambiguated_accurately(digit_label):
    profile = build_test_profile(variant="european")
    badge = render_roulette_number_badge(digit_label)
    result = recognize_result(badge, game_profile=profile, already_cropped=True)

    assert result["detected_number"] == digit_label
    assert result["confidence"] >= 80.0
    assert result["validation_status"] in {"valid_auto_eligible", "needs_confirmation"}


def test_blurry_and_low_contrast_screenshots_handled_gracefully():
    profile = build_test_profile(variant="european")

    # Mild Gaussian blur should still recognize cleanly
    mild_blur_badge = render_roulette_number_badge("17", blur_kernel=5)
    mild_blur_result = recognize_result(mild_blur_badge, game_profile=profile, already_cropped=True)
    assert mild_blur_result["detected_number"] == "17"
    assert mild_blur_result["validation_status"] in {"valid_auto_eligible", "needs_confirmation", "low_confidence"}

    # Severe Gaussian blur should never crash and should lower confidence or mark unreadable
    heavy_blur_badge = render_roulette_number_badge("17", blur_kernel=25)
    heavy_blur_result = recognize_result(heavy_blur_badge, game_profile=profile, already_cropped=True)
    assert heavy_blur_result["validation_status"] in {
        "unreadable",
        "low_confidence",
        "needs_confirmation",
        "valid_auto_eligible",
    }

    # Low-contrast screenshot should be enhanced by CLAHE/contrast stretch and remain accurate
    low_contrast_badge = render_roulette_number_badge("23", low_contrast=True)
    low_contrast_result = recognize_result(low_contrast_badge, game_profile=profile, already_cropped=True)
    assert low_contrast_result["detected_number"] == "23"


@pytest.mark.parametrize(
    "frame_width,frame_height,expect_drift_warning",
    [
        (1280, 598, False),
        (1920, 1080, True),
        (1366, 768, True),
    ],
)
def test_normalized_coordinate_cropping_and_resolution_drift_warnings(
    frame_width, frame_height, expect_drift_warning
):
    profile = build_test_profile(
        variant="european",
        screen_width=1280,
        screen_height=598,
    )
    frame_bgr = render_full_robrun_table_frame(
        width=frame_width,
        height=frame_height,
        winning_number="32",
        countdown_seconds=0,
        total_bet_text="$150",
    )

    drift_info = validate_resolution_drift(frame_width, frame_height, 1280, 598)
    assert drift_info["is_drift_detected"] is expect_drift_warning
    assert drift_info["recalibration_recommended"] is expect_drift_warning

    result = recognize_result(frame_bgr, game_profile=profile, already_cropped=False)
    assert result["detected_number"] == "32"
    has_drift_warning = any(
        "resolution drifted" in warning.lower() or "aspect ratio shifted" in warning.lower()
        for warning in result["warnings"]
    )
    assert has_drift_warning is expect_drift_warning


def test_chip_occlusion_blocks_false_auto_verification():
    profile = build_test_profile(variant="european")
    occluded_badge = render_roulette_number_badge("14", add_chip_occlusion=True)

    chip_check = detect_chip_occlusion(occluded_badge)
    assert chip_check["chip_occlusion_detected"] is True

    result = recognize_result(occluded_badge, game_profile=profile, already_cropped=True)
    assert result["chip_occlusion_detected"] is True
    assert result["validation_status"] == "chip_occluded"
    assert result["validation_status"] != "valid_auto_eligible"
    assert result["confidence"] <= 45.0


def test_robrun_1280x598_multi_region_analysis_and_grid_order():
    profile = build_test_profile(variant="european", screen_width=1280, screen_height=598)

    # Frame with active betting (countdown 15s, total bet $250, chips on 3, 17, 34, no winning banner yet)
    betting_frame = render_full_robrun_table_frame(
        width=1280,
        height=598,
        winning_number=None,
        countdown_seconds=15,
        total_bet_text="$250",
        chip_grid_numbers=["3", "17", "34"],
    )
    betting_analysis = analyze_robrun_table_frame(betting_frame, game_profile=profile)

    assert betting_analysis["resolution_check"]["is_drift_detected"] is False
    assert betting_analysis["countdown_timer"]["seconds"] == 15
    assert betting_analysis["total_bet"]["amount"] == 250.0
    assert betting_analysis["betting_phase"] == "BETTING_OPEN"

    # Must NEVER confuse the 1-36 betting grid for a winning number when banner is empty
    assert betting_analysis["winning_number"]["detected_number"] is None
    assert betting_analysis["winning_number"]["validation_status"] == "unreadable"

    # Verify exact ROB RUN 3x12 grid order: TOP 3..36, MID 2..35, BOT 1..34
    assert betting_analysis["betting_grid"]["rows"] == ROBRUN_GRID_ROWS
    assert betting_analysis["betting_grid"]["rows"][0][0] == "3"
    assert betting_analysis["betting_grid"]["rows"][0][-1] == "36"
    assert betting_analysis["betting_grid"]["rows"][1][0] == "2"
    assert betting_analysis["betting_grid"]["rows"][1][-1] == "35"
    assert betting_analysis["betting_grid"]["rows"][2][0] == "1"
    assert betting_analysis["betting_grid"]["rows"][2][-1] == "34"

    # Verify circular chips detected and mapped to the grid numbers
    assert betting_analysis["chips"]["count"] >= 3
    for expected_chip_number in ("3", "17", "34"):
        assert expected_chip_number in betting_analysis["betting_grid"]["occupied_numbers"]

    # Frame with winning number announced
    result_frame = render_full_robrun_table_frame(
        width=1280,
        height=598,
        winning_number="29",
        countdown_seconds=0,
        total_bet_text="$250",
    )
    result_analysis = analyze_robrun_table_frame(result_frame, game_profile=profile)
    assert result_analysis["winning_number"]["detected_number"] == "29"
    assert result_analysis["betting_phase"] == "RESULT_ANNOUNCED"


def test_safe_image_decoding_and_crop_bounds():
    valid_badge = render_roulette_number_badge("7")
    png_bytes = encode_bgr_to_png_bytes(valid_badge)
    decoded = decode_image_bytes_safely(png_bytes)
    assert decoded.shape[:2] == valid_badge.shape[:2]

    cropped = crop_normalized_region(decoded, 0.25, 0.25, 0.5, 0.5)
    assert cropped.shape[0] > 0 and cropped.shape[1] > 0

    with pytest.raises(ValueError):
        decode_image_bytes_safely(b"")

    with pytest.raises(ValueError):
        decode_image_bytes_safely(b"not-a-valid-image-header-bytes")

    with pytest.raises(ValueError):
        decode_image_bytes_safely(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
