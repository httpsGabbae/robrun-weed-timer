import base64
import hashlib
import json
from typing import Any

import cv2
import numpy as np


MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ALLOWED_IMAGE_DIMENSION = 8192

SUPPORTED_IMAGE_SIGNATURES = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"RIFF",
)

DEFAULT_PREPROCESSING_CONFIG: dict[str, Any] = {
    "grayscale": True,
    "clahe_contrast": True,
    "denoise": True,
    "upscale_factor": 2.5,
    "adaptive_threshold": False,
    "invert": False,
    "border_padding": 16,
    "color_mask": None,
}


def read_profile_field(game_profile: Any, field_name: str, default_value: Any = None) -> Any:
    if game_profile is None:
        return default_value
    if isinstance(game_profile, dict):
        return game_profile.get(field_name, default_value)
    return getattr(game_profile, field_name, default_value)


def extract_recognition_settings(game_profile: Any) -> dict[str, Any]:
    raw_settings = read_profile_field(game_profile, "recognition_settings", None)
    if raw_settings is None:
        return {}
    if isinstance(raw_settings, dict):
        return raw_settings
    if isinstance(raw_settings, str):
        stripped_settings = raw_settings.strip()
        if not stripped_settings:
            return {}
        try:
            parsed_settings = json.loads(stripped_settings)
            return parsed_settings if isinstance(parsed_settings, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def has_supported_image_header(image_bytes: bytes) -> bool:
    if len(image_bytes) < 12:
        return False
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return True
    if image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        return True
    return False


def ensure_three_channel_bgr(image_array: np.ndarray) -> np.ndarray:
    if image_array is None or image_array.size == 0:
        raise ValueError("Image array is empty.")
    if image_array.ndim == 2:
        return cv2.cvtColor(image_array, cv2.COLOR_GRAY2BGR)
    if image_array.ndim == 3 and image_array.shape[2] == 4:
        alpha_channel = image_array[:, :, 3:4].astype(np.float32) / 255.0
        bgr_channels = image_array[:, :, :3].astype(np.float32)
        composited_bgr = (bgr_channels * alpha_channel).astype(np.uint8)
        return composited_bgr
    if image_array.ndim == 3 and image_array.shape[2] == 3:
        return image_array.copy()
    raise ValueError(f"Unsupported image channel layout: shape={image_array.shape}")


def decode_image_bytes_safely(
    image_bytes: bytes,
    max_bytes: int = MAX_IMAGE_UPLOAD_BYTES,
) -> np.ndarray:
    if not isinstance(image_bytes, (bytes, bytearray)) or len(image_bytes) == 0:
        raise ValueError("Uploaded image payload is empty.")
    if len(image_bytes) > max_bytes:
        raise ValueError(
            f"Uploaded image exceeds size limit ({len(image_bytes)} > {max_bytes} bytes)."
        )
    if not has_supported_image_header(bytes(image_bytes[:16])):
        raise ValueError("Unsupported image format. Only PNG, JPEG, and WebP are accepted.")

    encoded_buffer = np.frombuffer(image_bytes, dtype=np.uint8)
    decoded_image = cv2.imdecode(encoded_buffer, cv2.IMREAD_UNCHANGED)
    if decoded_image is None or decoded_image.size == 0:
        raise ValueError("Image bytes could not be decoded and appear corrupted.")

    image_height, image_width = decoded_image.shape[:2]
    if image_height <= 0 or image_width <= 0:
        raise ValueError("Decoded image has invalid zero dimensions.")
    if image_height > MAX_ALLOWED_IMAGE_DIMENSION or image_width > MAX_ALLOWED_IMAGE_DIMENSION:
        raise ValueError(
            f"Decoded image dimensions ({image_width}x{image_height}) exceed maximum allowed size."
        )

    return ensure_three_channel_bgr(decoded_image)


def decode_base64_image_safely(
    base64_image_string: str,
    max_bytes: int = MAX_IMAGE_UPLOAD_BYTES,
) -> np.ndarray:
    if not isinstance(base64_image_string, str) or not base64_image_string.strip():
        raise ValueError("Base64 image string is empty.")

    cleaned_payload = base64_image_string.strip()
    if "," in cleaned_payload and cleaned_payload.lower().startswith("data:image"):
        cleaned_payload = cleaned_payload.split(",", 1)[1].strip()

    # Reject oversized encoded payloads before allocating decoded memory.
    max_encoded_length = int(max_bytes * 1.4) + 128
    if len(cleaned_payload) > max_encoded_length:
        raise ValueError("Base64 image payload exceeds maximum allowed upload size.")

    try:
        raw_bytes = base64.b64decode(cleaned_payload, validate=True)
    except Exception as decode_error:
        raise ValueError(f"Invalid base64 image payload: {decode_error}") from decode_error

    return decode_image_bytes_safely(raw_bytes, max_bytes=max_bytes)


def validate_resolution_drift(
    image_width: int,
    image_height: int,
    calibrated_width: int | None,
    calibrated_height: int | None,
    max_drift_ratio: float = 0.15,
) -> dict[str, Any]:
    if (
        calibrated_width is None
        or calibrated_height is None
        or calibrated_width <= 0
        or calibrated_height <= 0
        or image_width <= 0
        or image_height <= 0
    ):
        return {
            "is_drift_detected": False,
            "recalibration_recommended": False,
            "width_drift_ratio": 0.0,
            "height_drift_ratio": 0.0,
            "aspect_ratio_drift": 0.0,
            "actual_resolution": [int(image_width), int(image_height)],
            "calibrated_resolution": (
                [int(calibrated_width), int(calibrated_height)]
                if calibrated_width and calibrated_height
                else None
            ),
            "warnings": [],
        }

    width_drift_ratio = abs(image_width - calibrated_width) / float(calibrated_width)
    height_drift_ratio = abs(image_height - calibrated_height) / float(calibrated_height)
    actual_aspect_ratio = float(image_width) / float(image_height)
    calibrated_aspect_ratio = float(calibrated_width) / float(calibrated_height)
    aspect_ratio_drift = (
        abs(actual_aspect_ratio - calibrated_aspect_ratio) / calibrated_aspect_ratio
    )

    warnings: list[str] = []
    if aspect_ratio_drift > max_drift_ratio:
        warnings.append(
            f"Aspect ratio shifted by {aspect_ratio_drift * 100:.1f}% "
            f"(frame {image_width}x{image_height} vs calibrated {calibrated_width}x{calibrated_height}); "
            "recalibration is recommended."
        )
    if width_drift_ratio > max_drift_ratio or height_drift_ratio > max_drift_ratio:
        warnings.append(
            f"Screen resolution drifted from calibrated {calibrated_width}x{calibrated_height} "
            f"to {image_width}x{image_height}; verify normalized crop alignment or recalibrate."
        )

    is_drift_detected = len(warnings) > 0
    return {
        "is_drift_detected": is_drift_detected,
        "recalibration_recommended": is_drift_detected,
        "width_drift_ratio": round(width_drift_ratio, 4),
        "height_drift_ratio": round(height_drift_ratio, 4),
        "aspect_ratio_drift": round(aspect_ratio_drift, 4),
        "actual_resolution": [int(image_width), int(image_height)],
        "calibrated_resolution": [int(calibrated_width), int(calibrated_height)],
        "warnings": warnings,
    }


def crop_normalized_region(
    image_bgr: np.ndarray,
    region_x: float,
    region_y: float,
    region_width: float,
    region_height: float,
) -> np.ndarray:
    validated_image = ensure_three_channel_bgr(image_bgr)
    image_height, image_width = validated_image.shape[:2]

    if region_width <= 0.0 or region_height <= 0.0:
        raise ValueError("Normalized crop width and height must be positive.")

    clamped_left = max(0.0, min(1.0, float(region_x)))
    clamped_top = max(0.0, min(1.0, float(region_y)))
    clamped_right = max(clamped_left, min(1.0, clamped_left + float(region_width)))
    clamped_bottom = max(clamped_top, min(1.0, clamped_top + float(region_height)))

    pixel_left = int(round(clamped_left * image_width))
    pixel_top = int(round(clamped_top * image_height))
    pixel_right = int(round(clamped_right * image_width))
    pixel_bottom = int(round(clamped_bottom * image_height))

    pixel_left = max(0, min(image_width - 1, pixel_left))
    pixel_top = max(0, min(image_height - 1, pixel_top))
    pixel_right = max(pixel_left + 1, min(image_width, pixel_right))
    pixel_bottom = max(pixel_top + 1, min(image_height, pixel_bottom))

    return validated_image[pixel_top:pixel_bottom, pixel_left:pixel_right].copy()


def warp_perspective_region(
    image_bgr: np.ndarray,
    source_points: list[list[float]] | tuple[tuple[float, float], ...],
    output_width: int = 720,
    output_height: int = 180,
) -> np.ndarray:
    validated_image = ensure_three_channel_bgr(image_bgr)
    if len(source_points) != 4:
        raise ValueError("Perspective warp requires exactly 4 corner points (TL, TR, BR, BL).")
    if output_width <= 0 or output_height <= 0:
        raise ValueError("Perspective warp output dimensions must be positive.")

    image_height, image_width = validated_image.shape[:2]
    are_points_normalized = all(
        0.0 <= float(point[0]) <= 1.0 and 0.0 <= float(point[1]) <= 1.0
        for point in source_points
    )

    pixel_source_points = []
    for point in source_points:
        point_x = float(point[0]) * image_width if are_points_normalized else float(point[0])
        point_y = float(point[1]) * image_height if are_points_normalized else float(point[1])
        pixel_source_points.append([point_x, point_y])

    source_matrix = np.array(pixel_source_points, dtype=np.float32)
    destination_matrix = np.array(
        [
            [0.0, 0.0],
            [float(output_width - 1), 0.0],
            [float(output_width - 1), float(output_height - 1)],
            [0.0, float(output_height - 1)],
        ],
        dtype=np.float32,
    )

    perspective_transform = cv2.getPerspectiveTransform(source_matrix, destination_matrix)
    warped_image = cv2.warpPerspective(
        validated_image,
        perspective_transform,
        (int(output_width), int(output_height)),
        flags=cv2.INTER_CUBIC,
    )
    return warped_image


def build_effective_preprocessing_config(preprocessing_config: dict[str, Any] | None) -> dict[str, Any]:
    effective_config = dict(DEFAULT_PREPROCESSING_CONFIG)
    if isinstance(preprocessing_config, dict):
        for option_key in DEFAULT_PREPROCESSING_CONFIG:
            if option_key in preprocessing_config and preprocessing_config[option_key] is not None:
                effective_config[option_key] = preprocessing_config[option_key]
            elif option_key == "color_mask" and option_key in preprocessing_config:
                raw_mask = preprocessing_config[option_key]
                if isinstance(raw_mask, str) and raw_mask.strip().lower() in ("", "none", "null"):
                    effective_config[option_key] = None
                else:
                    effective_config[option_key] = raw_mask
    return effective_config


def compute_preprocessing_version(preprocessing_config: dict[str, Any] | None) -> str:
    effective_config = build_effective_preprocessing_config(preprocessing_config)
    canonical_json = json.dumps(effective_config, sort_keys=True, separators=(",", ":"))
    short_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()[:8]
    return f"pp-v1-{short_hash}"


def apply_hsv_color_mask(image_bgr: np.ndarray, color_mask_name: str) -> np.ndarray:
    normalized_name = color_mask_name.strip().lower()
    hsv_image = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)

    if normalized_name == "white":
        mask = cv2.inRange(hsv_image, np.array([0, 0, 165]), np.array([180, 75, 255]))
    elif normalized_name == "yellow":
        mask = cv2.inRange(hsv_image, np.array([15, 70, 120]), np.array([42, 255, 255]))
    elif normalized_name == "red":
        lower_red_mask = cv2.inRange(hsv_image, np.array([0, 70, 60]), np.array([12, 255, 255]))
        upper_red_mask = cv2.inRange(hsv_image, np.array([165, 70, 60]), np.array([180, 255, 255]))
        mask = cv2.bitwise_or(lower_red_mask, upper_red_mask)
    elif normalized_name == "green":
        mask = cv2.inRange(hsv_image, np.array([35, 60, 50]), np.array([90, 255, 255]))
    elif normalized_name == "black":
        mask = cv2.inRange(hsv_image, np.array([0, 0, 0]), np.array([180, 255, 70]))
    else:
        return image_bgr

    return cv2.bitwise_and(image_bgr, image_bgr, mask=mask)


def preprocess_image_for_ocr(
    image_bgr: np.ndarray,
    preprocessing_config: dict[str, Any] | None = None,
) -> tuple[np.ndarray, str]:
    working_image = ensure_three_channel_bgr(image_bgr)
    effective_config = build_effective_preprocessing_config(preprocessing_config)
    preprocessing_version = compute_preprocessing_version(effective_config)

    color_mask_name = effective_config.get("color_mask")
    if isinstance(color_mask_name, str) and color_mask_name.strip():
        working_image = apply_hsv_color_mask(working_image, color_mask_name)

    upscale_factor = float(effective_config.get("upscale_factor", 1.0))
    clamped_upscale = max(1.0, min(6.0, upscale_factor))
    current_height, current_width = working_image.shape[:2]
    if current_height > 0 and current_height * clamped_upscale < 64:
        clamped_upscale = min(6.0, 64.0 / float(current_height))
    if clamped_upscale > 1.01:
        new_width = max(1, int(round(current_width * clamped_upscale)))
        new_height = max(1, int(round(current_height * clamped_upscale)))
        working_image = cv2.resize(
            working_image,
            (new_width, new_height),
            interpolation=cv2.INTER_CUBIC,
        )

    if effective_config.get("grayscale", True):
        working_image = cv2.cvtColor(working_image, cv2.COLOR_BGR2GRAY)

    if effective_config.get("denoise", True):
        if working_image.ndim == 2:
            working_image = cv2.bilateralFilter(working_image, d=5, sigmaColor=40, sigmaSpace=40)
        else:
            working_image = cv2.bilateralFilter(working_image, d=5, sigmaColor=40, sigmaSpace=40)

    if effective_config.get("clahe_contrast", True):
        clahe_filter = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4))
        if working_image.ndim == 2:
            working_image = clahe_filter.apply(working_image)
        else:
            lab_image = cv2.cvtColor(working_image, cv2.COLOR_BGR2LAB)
            lightness_channel, a_channel, b_channel = cv2.split(lab_image)
            enhanced_lightness = clahe_filter.apply(lightness_channel)
            working_image = cv2.cvtColor(
                cv2.merge((enhanced_lightness, a_channel, b_channel)),
                cv2.COLOR_LAB2BGR,
            )

    if effective_config.get("adaptive_threshold", False):
        gray_for_threshold = (
            working_image
            if working_image.ndim == 2
            else cv2.cvtColor(working_image, cv2.COLOR_BGR2GRAY)
        )
        block_size = max(11, (min(gray_for_threshold.shape[:2]) // 6) | 1)
        working_image = cv2.adaptiveThreshold(
            gray_for_threshold,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block_size,
            4,
        )

    if effective_config.get("invert", False):
        working_image = cv2.bitwise_not(working_image)

    border_padding = max(0, min(64, int(effective_config.get("border_padding", 0))))
    if border_padding > 0:
        if working_image.ndim == 2:
            border_pixels = np.concatenate(
                [working_image[0, :], working_image[-1, :], working_image[:, 0], working_image[:, -1]]
            )
            pad_value = int(np.median(border_pixels))
            working_image = cv2.copyMakeBorder(
                working_image,
                border_padding,
                border_padding,
                border_padding,
                border_padding,
                cv2.BORDER_CONSTANT,
                value=pad_value,
            )
        else:
            border_pixels = np.concatenate(
                [
                    working_image[0, :, :],
                    working_image[-1, :, :],
                    working_image[:, 0, :],
                    working_image[:, -1, :],
                ],
                axis=0,
            )
            pad_bgr = [int(channel_median) for channel_median in np.median(border_pixels, axis=0)]
            working_image = cv2.copyMakeBorder(
                working_image,
                border_padding,
                border_padding,
                border_padding,
                border_padding,
                cv2.BORDER_CONSTANT,
                value=pad_bgr,
            )

    return working_image, preprocessing_version


def detect_roulette_color_hint(image_bgr: np.ndarray) -> str | None:
    validated_image = ensure_three_channel_bgr(image_bgr)
    hsv_image = cv2.cvtColor(validated_image, cv2.COLOR_BGR2HSV)
    total_pixels = float(hsv_image.shape[0] * hsv_image.shape[1])
    if total_pixels <= 0:
        return None

    lower_red = cv2.inRange(hsv_image, np.array([0, 75, 55]), np.array([12, 255, 255]))
    upper_red = cv2.inRange(hsv_image, np.array([165, 75, 55]), np.array([180, 255, 255]))
    red_ratio = float(np.count_nonzero(cv2.bitwise_or(lower_red, upper_red))) / total_pixels

    green_mask = cv2.inRange(hsv_image, np.array([35, 65, 45]), np.array([92, 255, 255]))
    green_ratio = float(np.count_nonzero(green_mask)) / total_pixels

    dark_neutral_mask = cv2.inRange(hsv_image, np.array([0, 0, 0]), np.array([180, 70, 90]))
    black_ratio = float(np.count_nonzero(dark_neutral_mask)) / total_pixels

    if red_ratio >= 0.18 and red_ratio >= green_ratio:
        return "red"
    if green_ratio >= 0.18 and green_ratio > red_ratio:
        return "green"
    if black_ratio >= 0.30:
        return "black"
    return None
