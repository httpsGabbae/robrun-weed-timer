from collections import deque
from datetime import datetime, timezone
import time
from typing import Any

import cv2
import numpy as np


DETECTOR_STATES = (
    "IDLE",
    "WAITING_FOR_NEW_RESULT",
    "POTENTIAL_RESULT",
    "RESULT_STABILIZING",
    "RESULT_DETECTED",
    "AWAITING_CONFIRMATION",
    "RESULT_RECORDED",
    "ERROR",
)

ROBRUN_LIFECYCLE_STATES = (
    "IDLE",
    "BETTING_OPEN",
    "BETTING_CLOSED",
    "SPINNING",
    "RESULT_ANNOUNCED",
    "RESULT_VERIFIED",
)


def compute_perceptual_region_difference(
    image_a_bgr: np.ndarray | None,
    image_b_bgr: np.ndarray | None,
) -> float:
    if image_a_bgr is None or image_b_bgr is None:
        return 0.0
    if image_a_bgr.size == 0 or image_b_bgr.size == 0:
        return 0.0

    gray_a = (
        cv2.cvtColor(image_a_bgr, cv2.COLOR_BGR2GRAY)
        if image_a_bgr.ndim == 3
        else image_a_bgr
    )
    gray_b = (
        cv2.cvtColor(image_b_bgr, cv2.COLOR_BGR2GRAY)
        if image_b_bgr.ndim == 3
        else image_b_bgr
    )

    thumb_a = cv2.resize(gray_a, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    thumb_b = cv2.resize(gray_b, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0

    normalized_l1_diff = float(np.mean(np.abs(thumb_a - thumb_b)))

    # Global SSIM-like structural similarity term to capture shape/contrast transitions.
    mean_a = float(np.mean(thumb_a))
    mean_b = float(np.mean(thumb_b))
    var_a = float(np.var(thumb_a))
    var_b = float(np.var(thumb_b))
    cov_ab = float(np.mean((thumb_a - mean_a) * (thumb_b - mean_b)))
    c1 = 0.01 ** 2
    c2 = 0.03 ** 2
    ssim_numerator = (2.0 * mean_a * mean_b + c1) * (2.0 * cov_ab + c2)
    ssim_denominator = (mean_a ** 2 + mean_b ** 2 + c1) * (var_a + var_b + c2)
    ssim_score = ssim_numerator / ssim_denominator if ssim_denominator > 0.0 else 1.0
    ssim_diff = max(0.0, min(1.0, (1.0 - ssim_score) * 0.5))

    combined_diff = max(normalized_l1_diff, 0.5 * normalized_l1_diff + 0.5 * ssim_diff)
    return round(max(0.0, min(1.0, combined_diff)), 4)


class SpinLifecycleDetector:
    def __init__(
        self,
        stability_frames: int = 3,
        duplicate_diff_threshold: float = 0.08,
        animation_diff_threshold: float = 0.14,
        min_spin_cooldown_seconds: float = 2.0,
        max_event_log_size: int = 200,
    ) -> None:
        self.stability_frames = max(1, int(stability_frames))
        self.duplicate_diff_threshold = max(0.01, float(duplicate_diff_threshold))
        self.animation_diff_threshold = max(0.02, float(animation_diff_threshold))
        self.min_spin_cooldown_seconds = max(0.0, float(min_spin_cooldown_seconds))

        self.detector_state: str = "IDLE"
        self.lifecycle_state: str = "IDLE"

        self.candidate_number: str | None = None
        self.candidate_stability_count: int = 0
        self.previous_region_image: np.ndarray | None = None

        self.last_recorded_number: str | None = None
        self.last_recorded_region_image: np.ndarray | None = None
        self.last_recorded_timestamp: float | None = None
        self.has_transitioned_since_last_record: bool = True
        self.recorded_spin_count: int = 0

        self.pending_confirmation_number: str | None = None
        self.last_error_message: str | None = None
        self.event_log: deque[dict[str, Any]] = deque(maxlen=max(10, int(max_event_log_size)))

    def _append_event(
        self,
        event_type: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.event_log.append(
            {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "event_type": event_type,
                "detector_state": self.detector_state,
                "lifecycle_state": self.lifecycle_state,
                "message": message,
                "details": details or {},
            }
        )

    def _build_decision(
        self,
        *,
        should_record_spin: bool,
        requires_confirmation: bool,
        is_duplicate_frame: bool,
        detected_number: str | None,
        confidence: float,
        validation_status: str,
        frame_diff: float,
        diff_from_last_recorded: float,
        reason: str,
        forced: bool = False,
    ) -> dict[str, Any]:
        return {
            "should_record_spin": should_record_spin,
            "requires_confirmation": requires_confirmation,
            "is_duplicate_frame": is_duplicate_frame,
            "forced": forced,
            "detected_number": detected_number,
            "confidence": round(float(confidence), 2),
            "validation_status": validation_status,
            "detector_state": self.detector_state,
            "lifecycle_state": self.lifecycle_state,
            "candidate_number": self.candidate_number,
            "candidate_stability_count": self.candidate_stability_count,
            "stability_frames_required": self.stability_frames,
            "frame_to_frame_diff": frame_diff,
            "diff_from_last_recorded": diff_from_last_recorded,
            "reason": reason,
        }

    def process_frame(
        self,
        recognition_result: dict[str, Any],
        region_image_bgr: np.ndarray | None = None,
        table_analysis: dict[str, Any] | None = None,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        current_time = float(timestamp) if timestamp is not None else time.monotonic()

        frame_diff = compute_perceptual_region_difference(
            region_image_bgr, self.previous_region_image
        )
        diff_from_last_recorded = compute_perceptual_region_difference(
            region_image_bgr, self.last_recorded_region_image
        )

        # Track ROB RUN betting/spinning cycle transitions from multi-region analysis.
        if isinstance(table_analysis, dict):
            observed_phase = table_analysis.get("betting_phase")
            if observed_phase in ("BETTING_OPEN", "BETTING_CLOSED", "SPINNING"):
                previous_phase = self.lifecycle_state
                self.lifecycle_state = observed_phase
                if self.last_recorded_number is not None and not self.has_transitioned_since_last_record:
                    self.has_transitioned_since_last_record = True
                    self.detector_state = "WAITING_FOR_NEW_RESULT"
                if previous_phase != observed_phase:
                    self._append_event(
                        "lifecycle_transition",
                        f"ROB RUN lifecycle transitioned from {previous_phase} to {observed_phase}.",
                        {"from": previous_phase, "to": observed_phase},
                    )

        validation_status = str(recognition_result.get("validation_status", "unreadable"))
        detected_number = recognition_result.get("detected_number")
        confidence = float(recognition_result.get("confidence", 0.0))

        # Keep visual transition history if the cropped region changed substantially from the last recorded spin.
        # In dolly_marker mode, pulsing cell glow and chip sweeps change pixels while the same dolly stays placed,
        # so new-spin transitions must come from dolly lift (no_dolly_present) or wheel spin (wheel_or_camera_away).
        is_dolly_mode = (
            recognition_result.get("detection_mode") == "dolly_marker"
            or recognition_result.get("recognition_method") == "dolly_marker_cv"
        )
        if (
            not is_dolly_mode
            and self.last_recorded_number is not None
            and not self.has_transitioned_since_last_record
            and region_image_bgr is not None
            and self.last_recorded_region_image is not None
            and diff_from_last_recorded >= self.duplicate_diff_threshold
        ):
            elapsed_since_last = current_time - (self.last_recorded_timestamp or 0.0)
            if elapsed_since_last >= self.min_spin_cooldown_seconds:
                self.has_transitioned_since_last_record = True

        # 1. Explicit OCR/engine error handling.
        if validation_status == "ocr_unavailable":
            self.detector_state = "ERROR"
            self.candidate_number = None
            self.candidate_stability_count = 0
            self.last_error_message = "OCR engine is unavailable."
            self._append_event("recognition_error", self.last_error_message)
            self.previous_region_image = region_image_bgr.copy() if region_image_bgr is not None else None
            return self._build_decision(
                should_record_spin=False,
                requires_confirmation=False,
                is_duplicate_frame=False,
                detected_number=None,
                confidence=0.0,
                validation_status=validation_status,
                frame_diff=frame_diff,
                diff_from_last_recorded=diff_from_last_recorded,
                reason="OCR engine unavailable; detector entered ERROR state.",
            )

        # 2. Non-actionable frame (cleared banner, wheel spin view, spinning blur, low confidence, chip occlusion, out of range).
        if (
            detected_number is None
            or validation_status not in ("valid_auto_eligible", "needs_confirmation")
        ):
            self.candidate_number = None
            self.candidate_stability_count = 0
            if validation_status == "wheel_or_camera_away":
                previous_phase = self.lifecycle_state
                self.lifecycle_state = "SPINNING"
                if previous_phase != "SPINNING":
                    self._append_event(
                        "lifecycle_transition",
                        "Camera switched away from betting felt (wheel spin in progress).",
                        {"from": previous_phase, "to": "SPINNING"},
                    )
            if self.last_recorded_number is not None and not self.has_transitioned_since_last_record:
                self.has_transitioned_since_last_record = True
                self._append_event(
                    "result_cleared",
                    "Previous winning result cleared; ready for next spin.",
                    {"validation_status": validation_status},
                )
            self.detector_state = "WAITING_FOR_NEW_RESULT"
            self.previous_region_image = region_image_bgr.copy() if region_image_bgr is not None else None
            return self._build_decision(
                should_record_spin=False,
                requires_confirmation=False,
                is_duplicate_frame=False,
                detected_number=detected_number,
                confidence=confidence,
                validation_status=validation_status,
                frame_diff=frame_diff,
                diff_from_last_recorded=diff_from_last_recorded,
                reason=f"Waiting for readable winning result (status={validation_status}).",
            )

        # 3. Duplicate guard: ignore repeated identical frames after a spin has been detected/recorded.
        if self.last_recorded_number is not None and not self.has_transitioned_since_last_record:
            if detected_number == self.last_recorded_number:
                self.previous_region_image = (
                    region_image_bgr.copy() if region_image_bgr is not None else None
                )
                return self._build_decision(
                    should_record_spin=False,
                    requires_confirmation=False,
                    is_duplicate_frame=True,
                    detected_number=detected_number,
                    confidence=confidence,
                    validation_status=validation_status,
                    frame_diff=frame_diff,
                    diff_from_last_recorded=diff_from_last_recorded,
                    reason="Ignored repeated unchanged frame for already-detected spin.",
                )
            # A genuinely different valid number appeared directly (e.g., low capture FPS skipped clearing frames).
            self.has_transitioned_since_last_record = True

        # 4. Stability window tracking with animation-motion guard.
        is_animating_during_stabilization = (
            self.candidate_number is not None
            and region_image_bgr is not None
            and self.previous_region_image is not None
            and frame_diff >= self.animation_diff_threshold
        )

        if is_animating_during_stabilization:
            self.candidate_number = detected_number
            self.candidate_stability_count = 1
            self.detector_state = "POTENTIAL_RESULT"
            self.previous_region_image = region_image_bgr.copy()
            return self._build_decision(
                should_record_spin=False,
                requires_confirmation=False,
                is_duplicate_frame=False,
                detected_number=detected_number,
                confidence=confidence,
                validation_status=validation_status,
                frame_diff=frame_diff,
                diff_from_last_recorded=diff_from_last_recorded,
                reason="Visual motion exceeded animation threshold; stability counter reset.",
            )

        if detected_number == self.candidate_number:
            self.candidate_stability_count += 1
        else:
            self.candidate_number = detected_number
            self.candidate_stability_count = 1

        self.previous_region_image = region_image_bgr.copy() if region_image_bgr is not None else None

        if self.candidate_stability_count < self.stability_frames:
            self.detector_state = (
                "POTENTIAL_RESULT" if self.candidate_stability_count == 1 else "RESULT_STABILIZING"
            )
            return self._build_decision(
                should_record_spin=False,
                requires_confirmation=False,
                is_duplicate_frame=False,
                detected_number=detected_number,
                confidence=confidence,
                validation_status=validation_status,
                frame_diff=frame_diff,
                diff_from_last_recorded=diff_from_last_recorded,
                reason=(
                    f"Stabilizing candidate '{detected_number}' "
                    f"({self.candidate_stability_count}/{self.stability_frames} frames)."
                ),
            )

        # 5. Stability threshold satisfied!
        self.last_recorded_number = detected_number
        self.last_recorded_region_image = (
            region_image_bgr.copy() if region_image_bgr is not None else None
        )
        self.last_recorded_timestamp = current_time
        self.has_transitioned_since_last_record = False
        self.candidate_number = None
        self.candidate_stability_count = 0
        self.lifecycle_state = "RESULT_ANNOUNCED"

        if validation_status == "valid_auto_eligible":
            self.detector_state = "RESULT_DETECTED"
            self.recorded_spin_count += 1
            self._append_event(
                "spin_detected",
                f"Detected stable winning number '{detected_number}' ({confidence:.1f}%).",
                {"detected_number": detected_number, "confidence": confidence},
            )
            return self._build_decision(
                should_record_spin=True,
                requires_confirmation=False,
                is_duplicate_frame=False,
                detected_number=detected_number,
                confidence=confidence,
                validation_status=validation_status,
                frame_diff=frame_diff,
                diff_from_last_recorded=diff_from_last_recorded,
                reason=f"Stable winning result '{detected_number}' eligible for auto-recording.",
            )

        self.detector_state = "AWAITING_CONFIRMATION"
        self.pending_confirmation_number = detected_number
        self._append_event(
            "awaiting_confirmation",
            f"Candidate '{detected_number}' ({confidence:.1f}%) requires user confirmation.",
            {"detected_number": detected_number, "confidence": confidence},
        )
        return self._build_decision(
            should_record_spin=False,
            requires_confirmation=True,
            is_duplicate_frame=False,
            detected_number=detected_number,
            confidence=confidence,
            validation_status=validation_status,
            frame_diff=frame_diff,
            diff_from_last_recorded=diff_from_last_recorded,
            reason=f"Stable candidate '{detected_number}' requires manual confirmation.",
        )

    def mark_result_recorded(
        self,
        confirmed_number: str | None = None,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        if confirmed_number is not None:
            self.last_recorded_number = str(confirmed_number).strip()
        if timestamp is not None:
            self.last_recorded_timestamp = float(timestamp)
        self.pending_confirmation_number = None
        self.detector_state = "RESULT_RECORDED"
        self.lifecycle_state = "RESULT_VERIFIED"
        self.has_transitioned_since_last_record = False
        self._append_event(
            "result_recorded",
            f"Spin result '{self.last_recorded_number}' recorded and verified.",
            {"winning_number": self.last_recorded_number},
        )
        return self.get_status()

    def force_capture(
        self,
        recognition_result: dict[str, Any],
        region_image_bgr: np.ndarray | None = None,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        current_time = float(timestamp) if timestamp is not None else time.monotonic()
        detected_number = recognition_result.get("detected_number")
        confidence = float(recognition_result.get("confidence", 0.0))
        validation_status = str(recognition_result.get("validation_status", "unreadable"))

        if detected_number is None or validation_status in ("unreadable", "ocr_unavailable", "out_of_range"):
            self._append_event(
                "force_capture_rejected",
                f"Force capture could not extract a valid number (status={validation_status}).",
                {"validation_status": validation_status},
            )
            return self._build_decision(
                should_record_spin=False,
                requires_confirmation=False,
                is_duplicate_frame=False,
                detected_number=None,
                confidence=confidence,
                validation_status=validation_status,
                frame_diff=0.0,
                diff_from_last_recorded=0.0,
                reason=f"Force capture rejected because recognition status is '{validation_status}'.",
                forced=True,
            )

        self.last_recorded_number = str(detected_number)
        self.last_recorded_region_image = (
            region_image_bgr.copy() if region_image_bgr is not None else None
        )
        self.last_recorded_timestamp = current_time
        self.previous_region_image = (
            region_image_bgr.copy() if region_image_bgr is not None else None
        )
        self.has_transitioned_since_last_record = False
        self.candidate_number = None
        self.candidate_stability_count = 0
        self.lifecycle_state = "RESULT_ANNOUNCED"

        is_auto_eligible = validation_status == "valid_auto_eligible"
        if is_auto_eligible:
            self.detector_state = "RESULT_DETECTED"
            self.recorded_spin_count += 1
        else:
            self.detector_state = "AWAITING_CONFIRMATION"
            self.pending_confirmation_number = str(detected_number)

        self._append_event(
            "force_capture",
            f"Force capture accepted '{detected_number}' ({confidence:.1f}%, status={validation_status}).",
            {"detected_number": detected_number, "confidence": confidence},
        )
        return self._build_decision(
            should_record_spin=is_auto_eligible,
            requires_confirmation=not is_auto_eligible,
            is_duplicate_frame=False,
            detected_number=str(detected_number),
            confidence=confidence,
            validation_status=validation_status,
            frame_diff=0.0,
            diff_from_last_recorded=0.0,
            reason=f"Force capture processed '{detected_number}' bypassing stability/duplicate guards.",
            forced=True,
        )

    def report_error(self, error_message: str) -> dict[str, Any]:
        self.detector_state = "ERROR"
        self.candidate_number = None
        self.candidate_stability_count = 0
        self.last_error_message = str(error_message)
        self._append_event("detector_error", self.last_error_message)
        return self.get_status()

    def reset(self, reason: str = "manual_reset") -> dict[str, Any]:
        self.detector_state = "IDLE"
        self.lifecycle_state = "IDLE"
        self.candidate_number = None
        self.candidate_stability_count = 0
        self.previous_region_image = None
        self.last_recorded_number = None
        self.last_recorded_region_image = None
        self.last_recorded_timestamp = None
        self.has_transitioned_since_last_record = True
        self.pending_confirmation_number = None
        self.last_error_message = None
        self._append_event("detector_reset", f"Detector state reset ({reason}).", {"reason": reason})
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        return {
            "detector_state": self.detector_state,
            "lifecycle_state": self.lifecycle_state,
            "candidate_number": self.candidate_number,
            "candidate_stability_count": self.candidate_stability_count,
            "stability_frames_required": self.stability_frames,
            "last_recorded_number": self.last_recorded_number,
            "pending_confirmation_number": self.pending_confirmation_number,
            "recorded_spin_count": self.recorded_spin_count,
            "has_transitioned_since_last_record": self.has_transitioned_since_last_record,
            "last_error_message": self.last_error_message,
            "recent_events": list(self.event_log),
        }


class SpinLifecycleRegistry:
    def __init__(self) -> None:
        self._detectors: dict[str, SpinLifecycleDetector] = {}

    def get_or_create(
        self,
        scope_key: str,
        *,
        stability_frames: int = 3,
        duplicate_diff_threshold: float = 0.08,
        animation_diff_threshold: float = 0.14,
        min_spin_cooldown_seconds: float = 2.0,
    ) -> SpinLifecycleDetector:
        normalized_key = str(scope_key or "default")
        detector = self._detectors.get(normalized_key)
        if detector is None:
            detector = SpinLifecycleDetector(
                stability_frames=stability_frames,
                duplicate_diff_threshold=duplicate_diff_threshold,
                animation_diff_threshold=animation_diff_threshold,
                min_spin_cooldown_seconds=min_spin_cooldown_seconds,
            )
            self._detectors[normalized_key] = detector
        return detector

    def reset(self, scope_key: str, reason: str = "api_reset") -> dict[str, Any]:
        detector = self.get_or_create(scope_key)
        return detector.reset(reason=reason)

    def get_all_statuses(self) -> dict[str, dict[str, Any]]:
        return {key: detector.get_status() for key, detector in self._detectors.items()}
