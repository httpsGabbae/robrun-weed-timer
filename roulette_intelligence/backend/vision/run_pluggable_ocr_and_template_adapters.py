from abc import ABC, abstractmethod
import os
import re
from typing import Any

import cv2
import numpy as np

from .preprocess_roulette_images_for_ocr import (
    compute_preprocessing_version,
    ensure_three_channel_bgr,
    preprocess_image_for_ocr,
)


EUROPEAN_ROULETTE_NUMBERS: set[str] = {str(number) for number in range(0, 37)}
AMERICAN_ROULETTE_NUMBERS: set[str] = EUROPEAN_ROULETTE_NUMBERS | {"00"}

SIMILAR_LOOKING_DIGITS: set[str] = {"0", "6", "8", "9", "1", "7"}

OCR_LOOKALIKE_CHARACTER_MAP: dict[str, str] = {
    "O": "0",
    "o": "0",
    "D": "0",
    "Q": "0",
    "I": "1",
    "l": "1",
    "|": "1",
    "i": "1",
    "Z": "2",
    "z": "2",
    "S": "5",
    "s": "5",
    "b": "6",
    "B": "8",
    "g": "9",
    "q": "9",
}

_SHARED_RAPIDOCR_ENGINE: Any = None
_RAPIDOCR_LOAD_ATTEMPTED: bool = False
_RAPIDOCR_LOAD_ERROR: str | None = None


def get_valid_numbers_for_variant(
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> set[str]:
    normalized_variant = (roulette_variant or "european").strip().lower()
    if normalized_variant == "american":
        return set(AMERICAN_ROULETTE_NUMBERS)
    if normalized_variant == "custom" and custom_numbers:
        cleaned_custom = {
            str(entry).strip() for entry in custom_numbers if str(entry).strip() != ""
        }
        if cleaned_custom:
            return cleaned_custom
    return set(EUROPEAN_ROULETTE_NUMBERS)


def parse_roulette_number_candidate(
    raw_text: str,
    valid_numbers: set[str],
) -> tuple[str | None, str]:
    if not isinstance(raw_text, str):
        return None, "unreadable"

    stripped_text = raw_text.strip()
    if not stripped_text:
        return None, "unreadable"

    compact_token = re.sub(r"[\s\.,:;!?'\"`~_\-\(\)\[\]\{\}\\/]+", "", stripped_text)
    if not compact_token:
        return None, "unreadable"

    # Reject multi-letter words like "SPIN" or "CLOSED" before lookalike correction.
    if len(compact_token) > 3:
        digit_runs = re.findall(r"\d+", stripped_text)
        if len(digit_runs) == 1 and 1 <= len(digit_runs[0]) <= 2:
            compact_token = digit_runs[0]
        else:
            return None, "unreadable"

    if compact_token.isdigit():
        normalized_digits = compact_token
    elif 1 <= len(compact_token) <= 2 and all(
        character.isdigit() or character in OCR_LOOKALIKE_CHARACTER_MAP
        for character in compact_token
    ):
        # Avoid mapping purely alphabetic two-letter words unless it is classic "OO" / "IO" / "lO".
        has_digit_or_zero_like = any(
            character.isdigit() or character in ("O", "o", "I", "l", "|")
            for character in compact_token
        )
        if not has_digit_or_zero_like and len(compact_token) > 1:
            return None, "unreadable"
        normalized_digits = "".join(
            OCR_LOOKALIKE_CHARACTER_MAP.get(character, character) for character in compact_token
        )
    else:
        return None, "unreadable"

    # Explicitly preserve "00" as distinct from "0".
    if normalized_digits == "00":
        if "00" in valid_numbers:
            return "00", "valid"
        return "00", "out_of_range"

    if normalized_digits == "0":
        if "0" in valid_numbers:
            return "0", "valid"
        return "0", "out_of_range"

    if normalized_digits.startswith("0") and len(normalized_digits) == 2:
        stripped_leading_zero = normalized_digits[1:]
        if stripped_leading_zero in valid_numbers:
            return stripped_leading_zero, "valid"

    if normalized_digits in valid_numbers:
        return normalized_digits, "valid"

    return normalized_digits, "out_of_range"


def load_shared_rapidocr_engine() -> tuple[Any | None, str | None]:
    global _SHARED_RAPIDOCR_ENGINE, _RAPIDOCR_LOAD_ATTEMPTED, _RAPIDOCR_LOAD_ERROR
    if _RAPIDOCR_LOAD_ATTEMPTED:
        return _SHARED_RAPIDOCR_ENGINE, _RAPIDOCR_LOAD_ERROR

    _RAPIDOCR_LOAD_ATTEMPTED = True
    try:
        from rapidocr_onnxruntime import RapidOCR

        _SHARED_RAPIDOCR_ENGINE = RapidOCR()
        _RAPIDOCR_LOAD_ERROR = None
    except Exception as init_error:
        _SHARED_RAPIDOCR_ENGINE = None
        _RAPIDOCR_LOAD_ERROR = f"RapidOCR unavailable: {init_error}"
    return _SHARED_RAPIDOCR_ENGINE, _RAPIDOCR_LOAD_ERROR


def extract_foreground_mask(gray_image: np.ndarray) -> np.ndarray:
    if gray_image.ndim == 3:
        gray_image = cv2.cvtColor(gray_image, cv2.COLOR_BGR2GRAY)

    image_height, image_width = gray_image.shape[:2]
    if image_height < 4 or image_width < 4:
        return np.zeros_like(gray_image, dtype=np.uint8)

    border_pixels = np.concatenate(
        [gray_image[0, :], gray_image[-1, :], gray_image[:, 0], gray_image[:, -1]]
    )
    border_median = float(np.median(border_pixels))

    # Stretch contrast linearly first so low-contrast digits become cleanly separable.
    min_intensity = float(np.min(gray_image))
    max_intensity = float(np.max(gray_image))
    dynamic_range = max_intensity - min_intensity
    if dynamic_range < 8.0:
        return np.zeros_like(gray_image, dtype=np.uint8)

    stretched = ((gray_image.astype(np.float32) - min_intensity) * (255.0 / dynamic_range)).astype(
        np.uint8
    )
    stretched_border_median = (border_median - min_intensity) * (255.0 / dynamic_range)

    # Measure difference from background so either bright-on-dark or dark-on-light text is isolated.
    distance_from_background = np.abs(stretched.astype(np.float32) - stretched_border_median)
    distance_uint8 = np.clip(distance_from_background, 0, 255).astype(np.uint8)

    _, otsu_mask = cv2.threshold(distance_uint8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    # Filter tiny edge specks and full-border frames while keeping central digit strokes.
    mask_coverage = float(np.count_nonzero(otsu_mask)) / float(image_height * image_width)
    if mask_coverage > 0.72:
        otsu_mask = cv2.bitwise_not(otsu_mask)

    return otsu_mask


def crop_tight_foreground_patch(
    image_bgr: np.ndarray,
    padding_pixels: int = 8,
) -> tuple[np.ndarray, np.ndarray] | None:
    gray_image = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    foreground_mask = extract_foreground_mask(gray_image)

    num_labels, label_map, stats, _ = cv2.connectedComponentsWithStats(foreground_mask, connectivity=8)
    image_height, image_width = gray_image.shape[:2]
    total_area = float(image_height * image_width)

    valid_boxes: list[tuple[int, int, int, int]] = []
    for label_index in range(1, num_labels):
        comp_x = int(stats[label_index, cv2.CC_STAT_LEFT])
        comp_y = int(stats[label_index, cv2.CC_STAT_TOP])
        comp_w = int(stats[label_index, cv2.CC_STAT_WIDTH])
        comp_h = int(stats[label_index, cv2.CC_STAT_HEIGHT])
        comp_area = int(stats[label_index, cv2.CC_STAT_AREA])

        if comp_area < max(6, int(total_area * 0.002)):
            continue
        # Ignore full-width/full-height outer badge borders touching all edges.
        if comp_w >= int(image_width * 0.94) and comp_h >= int(image_height * 0.94):
            continue
        if comp_h < max(5, int(image_height * 0.14)):
            continue
        valid_boxes.append((comp_x, comp_y, comp_x + comp_w, comp_y + comp_h))

    if not valid_boxes:
        return None

    min_x = min(box[0] for box in valid_boxes)
    min_y = min(box[1] for box in valid_boxes)
    max_x = max(box[2] for box in valid_boxes)
    max_y = max(box[3] for box in valid_boxes)

    padded_left = max(0, min_x - padding_pixels)
    padded_top = max(0, min_y - padding_pixels)
    padded_right = min(image_width, max_x + padding_pixels)
    padded_bottom = min(image_height, max_y + padding_pixels)

    cropped_bgr = image_bgr[padded_top:padded_bottom, padded_left:padded_right].copy()
    cropped_mask = foreground_mask[min_y:max_y, min_x:max_x].copy()
    if cropped_bgr.size == 0 or cropped_mask.size == 0:
        return None
    return cropped_bgr, cropped_mask


class NumberRecognitionAdapter(ABC):
    adapter_name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def recognize(
        self,
        image_bgr: np.ndarray,
        valid_numbers: set[str],
        preprocessing_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError


class RapidOcrEngineAdapter(NumberRecognitionAdapter):
    adapter_name: str = "rapidocr"

    def __init__(self, ocr_engine_override: Any | None = None) -> None:
        self._ocr_engine_override = ocr_engine_override

    def _get_engine(self) -> tuple[Any | None, str | None]:
        if self._ocr_engine_override is not None:
            return self._ocr_engine_override, None
        return load_shared_rapidocr_engine()

    def is_available(self) -> bool:
        engine, _ = self._get_engine()
        return engine is not None

    def _run_rapidocr_call(
        self,
        engine: Any,
        input_image: np.ndarray,
        use_det: bool,
    ) -> list[tuple[str, float]]:
        prepared_bgr = (
            cv2.cvtColor(input_image, cv2.COLOR_GRAY2BGR)
            if input_image.ndim == 2
            else input_image
        )
        try:
            raw_result, _ = engine(prepared_bgr, use_det=use_det, use_cls=False, use_rec=True)
        except TypeError:
            raw_result, _ = engine(prepared_bgr)
        except Exception:
            return []

        if not raw_result:
            return []

        parsed_entries: list[tuple[str, float]] = []
        for entry in raw_result:
            if not isinstance(entry, (list, tuple)):
                continue
            if use_det and len(entry) >= 3:
                text_value = str(entry[1])
                score_value = float(entry[2])
            elif len(entry) >= 2:
                text_value = str(entry[0])
                score_value = float(entry[1])
            else:
                continue
            parsed_entries.append((text_value, max(0.0, min(1.0, score_value))))
        return parsed_entries

    def _iter_ocr_variants(
        self,
        image_bgr: np.ndarray,
        preprocessing_config: dict[str, Any] | None,
    ):
        # Pass 1: Clean upscaled BGR with border padding preserves sharp colored badges fastest.
        height, width = image_bgr.shape[:2]
        scale_factor = max(2.0, min(4.5, 96.0 / float(max(1, height))))
        upscaled_bgr = cv2.resize(
            image_bgr,
            (max(1, int(round(width * scale_factor))), max(1, int(round(height * scale_factor)))),
            interpolation=cv2.INTER_CUBIC,
        )
        border_bgr = [
            int(val)
            for val in np.median(
                np.concatenate(
                    [
                        upscaled_bgr[0, :, :],
                        upscaled_bgr[-1, :, :],
                        upscaled_bgr[:, 0, :],
                        upscaled_bgr[:, -1, :],
                    ],
                    axis=0,
                ),
                axis=0,
            )
        ]
        padded_bgr = cv2.copyMakeBorder(
            upscaled_bgr, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=border_bgr
        )

        # If caller explicitly enabled custom preprocessing transforms, run configured preprocessing first.
        has_custom_transform = isinstance(preprocessing_config, dict) and (
            bool(preprocessing_config.get("invert"))
            or bool(preprocessing_config.get("adaptive_threshold"))
            or (
                isinstance(preprocessing_config.get("color_mask"), str)
                and preprocessing_config["color_mask"].strip().lower() not in ("", "none", "null")
            )
        )
        if has_custom_transform:
            base_processed, _ = preprocess_image_for_ocr(image_bgr, preprocessing_config)
            yield ("configured_preprocessed_det", base_processed, True)
            yield ("padded_bgr_det", padded_bgr, True)
        else:
            yield ("padded_bgr_det", padded_bgr, True)
            base_processed, _ = preprocess_image_for_ocr(image_bgr, preprocessing_config)
            yield ("configured_preprocessed_det", base_processed, True)

        # Pass 3: Direct recognition on tight digit crop catches isolated single digits missed by DBNet.
        tight_patch_result = crop_tight_foreground_patch(upscaled_bgr, padding_pixels=10)
        if tight_patch_result is not None:
            tight_bgr, tight_mask = tight_patch_result
            yield ("tight_bgr_rec_only", tight_bgr, False)
            tight_binary_white = cv2.copyMakeBorder(
                cv2.bitwise_not(tight_mask),
                10,
                10,
                14,
                14,
                cv2.BORDER_CONSTANT,
                value=255,
            )
            yield ("tight_binary_rec_only", tight_binary_white, False)

        # Pass 4 & 5: Sharpened contrast-stretched + binary foreground recover blurry & low-contrast frames.
        gray_upscaled = cv2.cvtColor(padded_bgr, cv2.COLOR_BGR2GRAY)
        min_val = float(np.min(gray_upscaled))
        max_val = float(np.max(gray_upscaled))
        if max_val - min_val >= 6.0:
            stretched_gray = (
                (gray_upscaled.astype(np.float32) - min_val) * (255.0 / (max_val - min_val))
            ).astype(np.uint8)
        else:
            stretched_gray = gray_upscaled
        blurred_for_unsharp = cv2.GaussianBlur(stretched_gray, (0, 0), sigmaX=2.0)
        sharpened_gray = cv2.addWeighted(stretched_gray, 1.85, blurred_for_unsharp, -0.85, 0)
        yield ("sharpened_contrast_det", sharpened_gray, True)

        foreground_mask = extract_foreground_mask(stretched_gray)
        clean_binary_on_white = cv2.bitwise_not(foreground_mask)
        yield ("binary_foreground_det", clean_binary_on_white, True)

    def recognize(
        self,
        image_bgr: np.ndarray,
        valid_numbers: set[str],
        preprocessing_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        validated_image = ensure_three_channel_bgr(image_bgr)
        preprocessing_version = compute_preprocessing_version(preprocessing_config)

        engine, load_error = self._get_engine()
        if engine is None:
            return {
                "detected_number": None,
                "confidence": 0.0,
                "recognition_method": "unavailable",
                "status": "ocr_unavailable",
                "raw_text": "",
                "preprocessing_version": preprocessing_version,
                "warnings": [load_error or "RapidOCR engine is unavailable."],
            }

        valid_candidates: dict[str, list[float]] = {}
        out_of_range_candidates: list[tuple[str, float, str]] = []
        observed_raw_texts: list[str] = []

        for _, variant_image, use_det in self._iter_ocr_variants(
            validated_image, preprocessing_config
        ):
            ocr_entries = self._run_rapidocr_call(engine, variant_image, use_det=use_det)
            if not ocr_entries:
                continue

            # Combine adjacent tokens on a single line only if they are 1-char digits like "0" + "0".
            if len(ocr_entries) == 2 and all(len(item[0].strip()) == 1 for item in ocr_entries):
                combined_text = ocr_entries[0][0].strip() + ocr_entries[1][0].strip()
                combined_score = min(ocr_entries[0][1], ocr_entries[1][1])
                ocr_entries = [(combined_text, combined_score)] + ocr_entries

            for raw_text, raw_score in ocr_entries:
                observed_raw_texts.append(raw_text)
                parsed_number, parse_status = parse_roulette_number_candidate(
                    raw_text, valid_numbers
                )
                confidence_percent = round(raw_score * 100.0, 2)

                if parse_status == "valid" and parsed_number is not None:
                    adjusted_confidence = (
                        confidence_percent
                        if use_det
                        else min(96.5, confidence_percent * 0.98)
                    )
                    valid_candidates.setdefault(parsed_number, []).append(adjusted_confidence)
                elif parse_status == "out_of_range" and parsed_number is not None:
                    out_of_range_candidates.append((parsed_number, confidence_percent, raw_text))

            # Fast-path early exit when first pass is already high-confidence, or two passes agree.
            if valid_candidates:
                top_number = max(
                    valid_candidates.keys(),
                    key=lambda num: (len(valid_candidates[num]), max(valid_candidates[num])),
                )
                top_scores = valid_candidates[top_number]
                if (len(top_scores) >= 1 and max(top_scores) >= 92.5) or (
                    len(top_scores) >= 2 and max(top_scores) >= 85.0
                ):
                    break
            elif out_of_range_candidates and max(item[1] for item in out_of_range_candidates) >= 92.5:
                break

        if valid_candidates:
            best_number = max(
                valid_candidates.keys(),
                key=lambda num: (
                    len(valid_candidates[num]) * 12.0 + max(valid_candidates[num]),
                    sum(valid_candidates[num]) / len(valid_candidates[num]),
                ),
            )
            scores = valid_candidates[best_number]
            peak_score = max(scores)
            mean_score = sum(scores) / len(scores)
            agreement_bonus = min(3.0, (len(scores) - 1) * 1.2)
            # Penalize if different passes disagreed with competing valid numbers.
            competing_count = len(valid_candidates) - 1
            disagreement_penalty = competing_count * 6.0
            calibrated_confidence = max(
                0.0,
                min(99.5, (0.65 * peak_score + 0.35 * mean_score) + agreement_bonus - disagreement_penalty),
            )
            return {
                "detected_number": best_number,
                "confidence": round(calibrated_confidence, 2),
                "recognition_method": "rapidocr",
                "status": "valid",
                "raw_text": observed_raw_texts[0] if observed_raw_texts else best_number,
                "preprocessing_version": preprocessing_version,
                "warnings": [],
            }

        if out_of_range_candidates:
            best_oor_number, best_oor_conf, best_oor_raw = max(
                out_of_range_candidates, key=lambda item: item[1]
            )
            return {
                "detected_number": best_oor_number,
                "confidence": round(best_oor_conf, 2),
                "recognition_method": "rapidocr",
                "status": "out_of_range",
                "raw_text": best_oor_raw,
                "preprocessing_version": preprocessing_version,
                "warnings": [
                    f"Detected number '{best_oor_number}' is outside the active roulette variant range."
                ],
            }

        return {
            "detected_number": None,
            "confidence": 0.0,
            "recognition_method": "rapidocr",
            "status": "unreadable",
            "raw_text": observed_raw_texts[0] if observed_raw_texts else "",
            "preprocessing_version": preprocessing_version,
            "warnings": ["OCR could not read a valid roulette number from the cropped region."],
        }

    def recognize_plain_numeric_text(
        self,
        image_bgr: np.ndarray,
        allow_decimal: bool = False,
    ) -> dict[str, Any]:
        validated_image = ensure_three_channel_bgr(image_bgr)
        engine, load_error = self._get_engine()
        if engine is None:
            return {
                "value": None,
                "raw_text": "",
                "confidence": 0.0,
                "status": "ocr_unavailable",
                "warning": load_error,
            }

        height, width = validated_image.shape[:2]
        scale = 1.0 if height >= 40 else max(1.5, min(3.0, 56.0 / float(max(1, height))))
        if scale > 1.01:
            prepared_bgr = cv2.resize(
                validated_image,
                (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
                interpolation=cv2.INTER_CUBIC,
            )
        else:
            prepared_bgr = validated_image
        border_bgr = [
            int(val)
            for val in np.median(
                np.concatenate(
                    [
                        prepared_bgr[0, :, :],
                        prepared_bgr[-1, :, :],
                        prepared_bgr[:, 0, :],
                        prepared_bgr[:, -1, :],
                    ],
                    axis=0,
                ),
                axis=0,
            )
        ]
        padded = cv2.copyMakeBorder(
            prepared_bgr, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=border_bgr
        )
        gray = cv2.cvtColor(padded, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4)).apply(gray)

        number_pattern = r"\d+(?:,\d{3})*(?:\.\d+)?" if allow_decimal else r"\d+"
        best_read: dict[str, Any] | None = None
        for candidate_image, use_det in ((padded, True), (clahe, True), (padded, False)):
            entries = self._run_rapidocr_call(engine, candidate_image, use_det=use_det)
            if not entries:
                continue
            joined_text = " ".join(entry[0] for entry in entries).strip()
            mean_conf = (sum(entry[1] for entry in entries) / len(entries)) * 100.0
            matches = re.findall(number_pattern, joined_text)
            if matches:
                cleaned_numeric = matches[0].replace(",", "")
                try:
                    parsed_value = float(cleaned_numeric) if allow_decimal else int(cleaned_numeric)
                    candidate_read = {
                        "value": parsed_value,
                        "raw_text": joined_text,
                        "confidence": round(mean_conf, 2),
                        "status": "ok",
                        "warning": None,
                    }
                    if best_read is None or candidate_read["confidence"] > best_read["confidence"]:
                        best_read = candidate_read
                    if best_read["confidence"] >= 95.0:
                        return best_read
                except ValueError:
                    continue

        if best_read is not None:
            return best_read

        return {
            "value": None,
            "raw_text": "",
            "confidence": 0.0,
            "status": "unreadable",
            "warning": None,
        }


class OpenCvTemplateMatcherAdapter(NumberRecognitionAdapter):
    adapter_name: str = "template_matching"

    TEMPLATE_HEIGHT = 48
    TEMPLATE_WIDTH_SINGLE = 36
    TEMPLATE_WIDTH_DOUBLE = 64

    def __init__(self, templates_directory: str | None = None) -> None:
        self._templates_directory = templates_directory
        self._single_digit_templates: dict[str, list[np.ndarray]] = {}
        self._number_templates: dict[str, list[np.ndarray]] = {}
        self._verified_template_count: int = 0
        self._build_builtin_clean_templates()
        if templates_directory:
            self.load_verified_templates_from_directory(templates_directory)

    def is_available(self) -> bool:
        return len(self._number_templates) > 0

    @property
    def verified_template_count(self) -> int:
        return self._verified_template_count

    def _normalize_mask_to_canvas(
        self,
        foreground_mask: np.ndarray,
        target_width: int,
        target_height: int,
    ) -> np.ndarray:
        nonzero_points = cv2.findNonZero(foreground_mask)
        if nonzero_points is None:
            return np.zeros((target_height, target_width), dtype=np.uint8)
        bound_x, bound_y, bound_w, bound_h = cv2.boundingRect(nonzero_points)
        tight_crop = foreground_mask[bound_y : bound_y + bound_h, bound_x : bound_x + bound_w]

        inner_width = max(4, target_width - 4)
        inner_height = max(4, target_height - 4)
        fit_scale = min(inner_width / float(max(1, bound_w)), inner_height / float(max(1, bound_h)))
        resized_w = max(1, min(inner_width, int(round(bound_w * fit_scale))))
        resized_h = max(1, min(inner_height, int(round(bound_h * fit_scale))))
        resized_glyph = cv2.resize(
            tight_crop, (resized_w, resized_h), interpolation=cv2.INTER_AREA
        )

        canvas = np.zeros((target_height, target_width), dtype=np.uint8)
        offset_x = (target_width - resized_w) // 2
        offset_y = (target_height - resized_h) // 2
        canvas[offset_y : offset_y + resized_h, offset_x : offset_x + resized_w] = resized_glyph
        return canvas

    def _render_builtin_label(self, label: str, font_face: int, thickness: int) -> np.ndarray:
        canvas = np.zeros((96, 160), dtype=np.uint8)
        cv2.putText(
            canvas,
            label,
            (12, 72),
            font_face,
            1.9,
            255,
            thickness,
            cv2.LINE_AA,
        )
        target_width = (
            self.TEMPLATE_WIDTH_SINGLE if len(label) == 1 else self.TEMPLATE_WIDTH_DOUBLE
        )
        return self._normalize_mask_to_canvas(canvas, target_width, self.TEMPLATE_HEIGHT)

    def _build_builtin_clean_templates(self) -> None:
        font_styles = (
            (cv2.FONT_HERSHEY_SIMPLEX, 3),
            (cv2.FONT_HERSHEY_DUPLEX, 3),
            (cv2.FONT_HERSHEY_TRIPLEX, 2),
        )
        for digit in [str(d) for d in range(10)]:
            self._single_digit_templates[digit] = [
                self._render_builtin_label(digit, font_face, thickness)
                for font_face, thickness in font_styles
            ]

        all_known_numbers = sorted(AMERICAN_ROULETTE_NUMBERS)
        for label in all_known_numbers:
            self._number_templates[label] = [
                self._render_builtin_label(label, font_face, thickness)
                for font_face, thickness in font_styles
            ]

    def register_verified_template(self, confirmed_number: str, image_bgr: np.ndarray) -> bool:
        cleaned_label = str(confirmed_number).strip()
        if not cleaned_label:
            return False
        validated_image = ensure_three_channel_bgr(image_bgr)
        patch = crop_tight_foreground_patch(validated_image, padding_pixels=2)
        if patch is None:
            return False
        _, tight_mask = patch
        target_width = (
            self.TEMPLATE_WIDTH_SINGLE if len(cleaned_label) == 1 else self.TEMPLATE_WIDTH_DOUBLE
        )
        normalized_template = self._normalize_mask_to_canvas(
            tight_mask, target_width, self.TEMPLATE_HEIGHT
        )
        self._number_templates.setdefault(cleaned_label, []).append(normalized_template)
        self._verified_template_count += 1
        return True

    def load_verified_templates_from_directory(self, templates_directory: str) -> int:
        if not templates_directory or not os.path.isdir(templates_directory):
            return 0
        loaded_count = 0
        for root_dir, _, filenames in os.walk(templates_directory):
            parent_folder = os.path.basename(root_dir)
            for filename in sorted(filenames):
                if not filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    continue
                if parent_folder in AMERICAN_ROULETTE_NUMBERS:
                    label = parent_folder
                else:
                    stem_prefix = filename.split("_", 1)[0].split(".", 1)[0]
                    if stem_prefix not in AMERICAN_ROULETTE_NUMBERS:
                        continue
                    label = stem_prefix
                file_path = os.path.join(root_dir, filename)
                loaded_bgr = cv2.imread(file_path, cv2.IMREAD_COLOR)
                if loaded_bgr is not None and self.register_verified_template(label, loaded_bgr):
                    loaded_count += 1
        return loaded_count

    def recognize(
        self,
        image_bgr: np.ndarray,
        valid_numbers: set[str],
        preprocessing_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        validated_image = ensure_three_channel_bgr(image_bgr)
        preprocessing_version = compute_preprocessing_version(preprocessing_config)

        tight_patch = crop_tight_foreground_patch(validated_image, padding_pixels=2)
        if tight_patch is None:
            return {
                "detected_number": None,
                "confidence": 0.0,
                "recognition_method": "template_matching",
                "status": "unreadable",
                "raw_text": "",
                "preprocessing_version": preprocessing_version,
                "warnings": ["Template matcher could not isolate foreground digits."],
            }

        _, foreground_mask = tight_patch
        mask_height, mask_width = foreground_mask.shape[:2]
        aspect_ratio = float(mask_width) / float(max(1, mask_height))

        # Aspect ratio cleanly separates single-digit glyphs (including "0") from two-digit numbers (including "00").
        candidate_lengths: list[int] = []
        if aspect_ratio < 0.88:
            candidate_lengths.append(1)
        elif aspect_ratio > 1.08:
            candidate_lengths.append(2)
        else:
            candidate_lengths.extend([1, 2])

        single_canvas = self._normalize_mask_to_canvas(
            foreground_mask, self.TEMPLATE_WIDTH_SINGLE, self.TEMPLATE_HEIGHT
        )
        double_canvas = self._normalize_mask_to_canvas(
            foreground_mask, self.TEMPLATE_WIDTH_DOUBLE, self.TEMPLATE_HEIGHT
        )

        scored_labels: list[tuple[str, float]] = []
        for label in valid_numbers:
            if len(label) not in candidate_lengths:
                continue
            templates = self._number_templates.get(label)
            if not templates:
                continue
            query_canvas = single_canvas if len(label) == 1 else double_canvas
            best_corr = -1.0
            for template_canvas in templates:
                match_matrix = cv2.matchTemplate(
                    query_canvas, template_canvas, cv2.TM_CCOEFF_NORMED
                )
                corr_score = float(match_matrix[0, 0])
                if corr_score > best_corr:
                    best_corr = corr_score
            scored_labels.append((label, best_corr))

        if not scored_labels:
            return {
                "detected_number": None,
                "confidence": 0.0,
                "recognition_method": "template_matching",
                "status": "unreadable",
                "raw_text": "",
                "preprocessing_version": preprocessing_version,
                "warnings": ["No matching templates available for active roulette variant."],
            }

        scored_labels.sort(key=lambda item: item[1], reverse=True)
        best_label, best_corr = scored_labels[0]
        runner_up_corr = scored_labels[1][1] if len(scored_labels) > 1 else 0.0
        separation_margin = max(0.0, best_corr - runner_up_corr)

        if best_corr < 0.42:
            return {
                "detected_number": None,
                "confidence": round(max(0.0, best_corr * 60.0), 2),
                "recognition_method": "template_matching",
                "status": "unreadable",
                "raw_text": best_label,
                "preprocessing_version": preprocessing_version,
                "warnings": ["Template correlation too low for reliable recognition."],
            }

        # Honest calibrated confidence combining correlation strength and margin over runner-up.
        raw_confidence = (best_corr * 82.0) + min(16.0, separation_margin * 80.0)
        calibrated_confidence = max(0.0, min(96.5, raw_confidence))

        return {
            "detected_number": best_label,
            "confidence": round(calibrated_confidence, 2),
            "recognition_method": "template_matching",
            "status": "valid",
            "raw_text": best_label,
            "preprocessing_version": preprocessing_version,
            "warnings": [],
            "template_correlation": round(best_corr, 4),
            "runner_up_margin": round(separation_margin, 4),
        }


class CombinedRecognitionAdapter(NumberRecognitionAdapter):
    adapter_name: str = "hybrid_ocr_template"

    def __init__(
        self,
        ocr_adapter: RapidOcrEngineAdapter | None = None,
        template_adapter: OpenCvTemplateMatcherAdapter | None = None,
    ) -> None:
        self.ocr_adapter = ocr_adapter or RapidOcrEngineAdapter()
        self.template_adapter = template_adapter or OpenCvTemplateMatcherAdapter()

    def is_available(self) -> bool:
        return self.ocr_adapter.is_available() or self.template_adapter.is_available()

    def recognize(
        self,
        image_bgr: np.ndarray,
        valid_numbers: set[str],
        preprocessing_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ocr_result = self.ocr_adapter.recognize(
            image_bgr, valid_numbers, preprocessing_config=preprocessing_config
        )
        ocr_status = ocr_result.get("status")

        if ocr_status == "ocr_unavailable":
            if self.template_adapter.is_available():
                template_result = self.template_adapter.recognize(
                    image_bgr, valid_numbers, preprocessing_config=preprocessing_config
                )
                if template_result.get("status") == "valid" and template_result.get("confidence", 0.0) >= 65.0:
                    template_warnings = list(template_result.get("warnings", []))
                    template_warnings.append(
                        "RapidOCR is unavailable; used OpenCV template matching fallback."
                    )
                    template_result["warnings"] = template_warnings
                    return template_result
            return ocr_result

        if ocr_status == "out_of_range":
            return ocr_result

        template_result = (
            self.template_adapter.recognize(
                image_bgr, valid_numbers, preprocessing_config=preprocessing_config
            )
            if self.template_adapter.is_available()
            else None
        )

        ocr_number = ocr_result.get("detected_number")
        ocr_confidence = float(ocr_result.get("confidence", 0.0))

        template_number = template_result.get("detected_number") if template_result else None
        template_confidence = float(template_result.get("confidence", 0.0)) if template_result else 0.0
        template_corr = float(template_result.get("template_correlation", 0.0)) if template_result else 0.0
        template_margin = float(template_result.get("runner_up_margin", 0.0)) if template_result else 0.0

        # Case 1: Both OCR and template matching agree on the exact same valid number.
        if (
            ocr_status == "valid"
            and ocr_number is not None
            and template_number == ocr_number
            and template_corr >= 0.55
        ):
            agreement_boost = min(4.5, template_corr * 4.5)
            blended_confidence = min(99.5, max(ocr_confidence, (ocr_confidence * 0.8 + template_confidence * 0.2)) + agreement_boost)
            return {
                "detected_number": ocr_number,
                "confidence": round(blended_confidence, 2),
                "recognition_method": "hybrid_ocr_template",
                "status": "valid",
                "raw_text": ocr_result.get("raw_text", ocr_number),
                "preprocessing_version": ocr_result.get("preprocessing_version", ""),
                "warnings": list(ocr_result.get("warnings", [])),
            }

        # Case 2: OCR failed or was low confidence, while template matching has a strong unambiguous hit.
        if (
            (ocr_status != "valid" or ocr_confidence < 72.0)
            and template_result is not None
            and template_result.get("status") == "valid"
            and template_number is not None
            and template_corr >= 0.72
            and template_margin >= 0.06
        ):
            fallback_warnings = list(template_result.get("warnings", []))
            fallback_warnings.append(
                "OCR confidence was insufficient; resolved using OpenCV template matching."
            )
            return {
                "detected_number": template_number,
                "confidence": round(min(94.5, template_confidence), 2),
                "recognition_method": "template_matching",
                "status": "valid",
                "raw_text": ocr_result.get("raw_text") or template_number,
                "preprocessing_version": ocr_result.get("preprocessing_version", ""),
                "warnings": fallback_warnings,
            }

        # Case 3: OCR succeeded, but template matching strongly disagrees on a notoriously similar digit pair.
        if (
            ocr_status == "valid"
            and ocr_number is not None
            and template_number is not None
            and template_number != ocr_number
            and template_corr >= 0.84
            and template_margin >= 0.12
            and ocr_confidence < 92.0
            and any(char in SIMILAR_LOOKING_DIGITS for char in ocr_number)
        ):
            adjusted_confidence = max(60.0, ocr_confidence - 10.0)
            warnings = list(ocr_result.get("warnings", []))
            warnings.append(
                f"OCR read '{ocr_number}' while template matcher favored '{template_number}'; confirmation recommended."
            )
            return {
                "detected_number": ocr_number,
                "confidence": round(adjusted_confidence, 2),
                "recognition_method": "hybrid_ocr_template",
                "status": "valid",
                "raw_text": ocr_result.get("raw_text", ocr_number),
                "preprocessing_version": ocr_result.get("preprocessing_version", ""),
                "warnings": warnings,
            }

        return ocr_result
