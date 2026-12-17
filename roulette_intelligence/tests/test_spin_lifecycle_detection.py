import sys
from pathlib import Path

import numpy as np

BACKEND_DIRECTORY = Path(__file__).resolve().parent.parent / "backend"
TESTS_DIRECTORY = Path(__file__).resolve().parent
for import_path in (str(BACKEND_DIRECTORY), str(TESTS_DIRECTORY)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

from generate_synthetic_roulette_frames import render_roulette_number_badge
from vision import SpinLifecycleDetector


def make_recognition_payload(
    detected_number: str | None,
    confidence: float = 98.0,
    validation_status: str = "valid_auto_eligible",
) -> dict:
    return {
        "detected_number": detected_number,
        "confidence": confidence,
        "validation_status": validation_status,
        "recognition_method": "rapidocr",
    }


def make_blank_region_frame(intensity: int = 24) -> np.ndarray:
    return np.full((96, 160, 3), intensity, dtype=np.uint8)


def test_single_spin_transitions_through_stability_window_to_recorded():
    detector = SpinLifecycleDetector(stability_frames=3, min_spin_cooldown_seconds=1.0)
    frame_17 = render_roulette_number_badge("17")
    rec_17 = make_recognition_payload("17", 98.5, "valid_auto_eligible")

    step_1 = detector.process_frame(rec_17, region_image_bgr=frame_17, timestamp=10.0)
    assert step_1["should_record_spin"] is False
    assert step_1["detector_state"] == "POTENTIAL_RESULT"
    assert step_1["candidate_stability_count"] == 1

    step_2 = detector.process_frame(rec_17, region_image_bgr=frame_17, timestamp=10.4)
    assert step_2["should_record_spin"] is False
    assert step_2["detector_state"] == "RESULT_STABILIZING"
    assert step_2["candidate_stability_count"] == 2

    step_3 = detector.process_frame(rec_17, region_image_bgr=frame_17, timestamp=10.8)
    assert step_3["should_record_spin"] is True
    assert step_3["detector_state"] == "RESULT_DETECTED"
    assert step_3["lifecycle_state"] == "RESULT_ANNOUNCED"
    assert step_3["detected_number"] == "17"

    recorded_status = detector.mark_result_recorded("17", timestamp=10.9)
    assert recorded_status["detector_state"] == "RESULT_RECORDED"
    assert recorded_status["lifecycle_state"] == "RESULT_VERIFIED"
    assert recorded_status["recorded_spin_count"] == 1


def test_repeated_identical_frames_never_create_duplicate_spins():
    detector = SpinLifecycleDetector(stability_frames=3, min_spin_cooldown_seconds=2.0)
    frame_24 = render_roulette_number_badge("24")
    rec_24 = make_recognition_payload("24", 97.0, "valid_auto_eligible")

    recorded_count = 0
    for frame_index in range(15):
        decision = detector.process_frame(
            rec_24,
            region_image_bgr=frame_24,
            timestamp=100.0 + frame_index * 0.5,
        )
        if decision["should_record_spin"]:
            recorded_count += 1
            detector.mark_result_recorded("24", timestamp=100.0 + frame_index * 0.5)
        elif frame_index >= 3:
            assert decision["is_duplicate_frame"] is True

    assert recorded_count == 1
    assert detector.recorded_spin_count == 1


def test_consecutive_identical_winning_numbers_recorded_as_two_distinct_spins():
    detector = SpinLifecycleDetector(stability_frames=3, min_spin_cooldown_seconds=1.5)
    frame_17 = render_roulette_number_badge("17")
    blank_clearing_frame = make_blank_region_frame(30)

    rec_17 = make_recognition_payload("17", 98.0, "valid_auto_eligible")
    rec_cleared = make_recognition_payload(None, 0.0, "unreadable")

    recorded_numbers = []

    # First spin lands on 17
    for offset in (0.0, 0.4, 0.8):
        decision = detector.process_frame(rec_17, region_image_bgr=frame_17, timestamp=10.0 + offset)
        if decision["should_record_spin"]:
            recorded_numbers.append(decision["detected_number"])
            detector.mark_result_recorded("17", timestamp=10.0 + offset)

    assert recorded_numbers == ["17"]

    # Visual clearing / betting cycle transition between spins
    clearing_decision = detector.process_frame(
        rec_cleared,
        region_image_bgr=blank_clearing_frame,
        table_analysis={"betting_phase": "BETTING_OPEN"},
        timestamp=15.0,
    )
    assert clearing_decision["should_record_spin"] is False
    assert clearing_decision["detector_state"] == "WAITING_FOR_NEW_RESULT"

    # Second spin ALSO lands on 17 -> must be recorded as a 2nd distinct spin
    for offset in (0.0, 0.4, 0.8):
        decision = detector.process_frame(rec_17, region_image_bgr=frame_17, timestamp=20.0 + offset)
        if decision["should_record_spin"]:
            recorded_numbers.append(decision["detected_number"])
            detector.mark_result_recorded("17", timestamp=20.0 + offset)

    assert recorded_numbers == ["17", "17"]
    assert detector.recorded_spin_count == 2


def test_animation_noise_frames_do_not_trigger_false_spins():
    detector = SpinLifecycleDetector(
        stability_frames=3,
        animation_diff_threshold=0.14,
        min_spin_cooldown_seconds=1.0,
    )
    rng = np.random.default_rng(42)

    # Rapidly flashing noisy animation frames even if OCR flickers the same digit
    for step in range(8):
        noisy_frame = rng.integers(0, 255, size=(96, 160, 3), dtype=np.uint8)
        decision = detector.process_frame(
            make_recognition_payload("8", 96.0, "valid_auto_eligible"),
            region_image_bgr=noisy_frame,
            timestamp=50.0 + step * 0.25,
        )
        assert decision["should_record_spin"] is False
        assert decision["candidate_stability_count"] <= 1

    # Flickering different numbers across frames must also never trigger a spin
    for index, flicker_number in enumerate(["5", "12", "5", "12", "33", "5"]):
        frame = render_roulette_number_badge(flicker_number)
        decision = detector.process_frame(
            make_recognition_payload(flicker_number, 97.0, "valid_auto_eligible"),
            region_image_bgr=frame,
            timestamp=60.0 + index * 0.3,
        )
        assert decision["should_record_spin"] is False

    assert detector.recorded_spin_count == 0


def test_countdown_reaching_zero_alone_does_not_declare_completed_spin():
    detector = SpinLifecycleDetector(stability_frames=3)
    blank_frame = make_blank_region_frame(20)
    unreadable_rec = make_recognition_payload(None, 0.0, "unreadable")

    # Betting open with countdown ticking down to 0 and wheel spinning
    for step, phase in enumerate(["BETTING_OPEN", "BETTING_OPEN", "BETTING_CLOSED", "SPINNING", "SPINNING"]):
        decision = detector.process_frame(
            unreadable_rec,
            region_image_bgr=blank_frame,
            table_analysis={"betting_phase": phase, "countdown_timer": {"seconds": max(0, 2 - step)}},
            timestamp=200.0 + step * 1.0,
        )
        assert decision["should_record_spin"] is False
        assert decision["requires_confirmation"] is False

    assert detector.recorded_spin_count == 0
    assert detector.lifecycle_state == "SPINNING"


def test_delayed_number_display_after_spin_records_cleanly():
    detector = SpinLifecycleDetector(stability_frames=3)
    blank_frame = make_blank_region_frame(20)
    unreadable_rec = make_recognition_payload(None, 0.0, "unreadable")

    # Several delayed spinning frames before result badge appears
    for index in range(6):
        decision = detector.process_frame(
            unreadable_rec,
            region_image_bgr=blank_frame,
            table_analysis={"betting_phase": "SPINNING"},
            timestamp=300.0 + index * 0.5,
        )
        assert decision["should_record_spin"] is False

    # Now winning number 0 appears and stabilizes
    frame_zero = render_roulette_number_badge("0")
    rec_zero = make_recognition_payload("0", 98.0, "valid_auto_eligible")

    decisions = [
        detector.process_frame(rec_zero, region_image_bgr=frame_zero, timestamp=310.0 + idx * 0.3)
        for idx in range(3)
    ]
    assert decisions[0]["should_record_spin"] is False
    assert decisions[1]["should_record_spin"] is False
    assert decisions[2]["should_record_spin"] is True
    assert decisions[2]["detected_number"] == "0"


def test_screen_share_interruption_reset_and_force_capture_fallback():
    detector = SpinLifecycleDetector(stability_frames=3)
    frame_9 = render_roulette_number_badge("9")
    rec_9 = make_recognition_payload("9", 97.5, "valid_auto_eligible")

    # Partially stabilize then simulate screen-share interruption reset
    detector.process_frame(rec_9, region_image_bgr=frame_9, timestamp=400.0)
    detector.process_frame(rec_9, region_image_bgr=frame_9, timestamp=400.3)
    assert detector.detector_state == "RESULT_STABILIZING"

    reset_status = detector.reset(reason="screen_share_ended")
    assert reset_status["detector_state"] == "IDLE"
    assert reset_status["lifecycle_state"] == "IDLE"
    assert reset_status["candidate_number"] is None
    assert reset_status["candidate_stability_count"] == 0

    # Force capture bypasses stability window for valid high-confidence capture
    forced_auto = detector.force_capture(rec_9, region_image_bgr=frame_9, timestamp=405.0)
    assert forced_auto["forced"] is True
    assert forced_auto["should_record_spin"] is True
    assert forced_auto["detected_number"] == "9"

    # Force capture on medium-confidence result routes to confirmation
    rec_medium = make_recognition_payload("9", 86.0, "needs_confirmation")
    forced_confirm = detector.force_capture(rec_medium, region_image_bgr=frame_9, timestamp=406.0)
    assert forced_confirm["forced"] is True
    assert forced_confirm["should_record_spin"] is False
    assert forced_confirm["requires_confirmation"] is True
    assert forced_confirm["detector_state"] == "AWAITING_CONFIRMATION"

    # Force capture on unreadable frame is safely rejected
    forced_invalid = detector.force_capture(
        make_recognition_payload(None, 0.0, "unreadable"),
        region_image_bgr=make_blank_region_frame(),
        timestamp=407.0,
    )
    assert forced_invalid["should_record_spin"] is False
    assert forced_invalid["requires_confirmation"] is False
