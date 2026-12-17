import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

RED_NUMBERS = {
    "1", "3", "5", "7", "9", "12", "14", "16", "18",
    "19", "21", "23", "25", "27", "30", "32", "34", "36",
}

ROBRUN_GRID_ROWS = [
    ["3", "6", "9", "12", "15", "18", "21", "24", "27", "30", "33", "36"],
    ["2", "5", "8", "11", "14", "17", "20", "23", "26", "29", "32", "35"],
    ["1", "4", "7", "10", "13", "16", "19", "22", "25", "28", "31", "34"],
]

DEFAULT_TEST_REGIONS: dict[str, dict[str, float]] = {
    "winning_number": {"x": 0.44, "y": 0.14, "width": 0.12, "height": 0.14},
    "countdown_timer": {"x": 0.44, "y": 0.02, "width": 0.12, "height": 0.08},
    "total_bet": {"x": 0.78, "y": 0.02, "width": 0.20, "height": 0.08},
    "betting_grid": {"x": 0.16, "y": 0.46, "width": 0.68, "height": 0.28},
    "dozens": {"x": 0.16, "y": 0.74, "width": 0.68, "height": 0.09},
    "outside_bets": {"x": 0.16, "y": 0.83, "width": 0.68, "height": 0.09},
    "payout_columns": {"x": 0.84, "y": 0.46, "width": 0.07, "height": 0.28},
    "chips": {"x": 0.10, "y": 0.42, "width": 0.82, "height": 0.52},
}


def get_badge_background_bgr(number_text: str) -> tuple[int, int, int]:
    cleaned = number_text.strip()
    if cleaned in {"0", "00"}:
        return (61, 128, 21)
    if cleaned in RED_NUMBERS:
        return (38, 38, 220)
    return (34, 28, 24)


def load_clean_ui_font(pixel_size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidate_paths = [
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
    ]
    for font_path in candidate_paths:
        if font_path.exists():
            return ImageFont.truetype(str(font_path), size=pixel_size)
    return ImageFont.load_default()


def draw_casino_chip(
    canvas_bgr: np.ndarray,
    center_x: int,
    center_y: int,
    radius: int,
    body_bgr: tuple[int, int, int] = (200, 60, 40),
    rim_bgr: tuple[int, int, int] = (245, 245, 245),
) -> None:
    cv2.circle(canvas_bgr, (center_x, center_y), radius, body_bgr, thickness=-1, lineType=cv2.LINE_AA)
    cv2.circle(canvas_bgr, (center_x, center_y), radius, rim_bgr, thickness=max(2, radius // 8), lineType=cv2.LINE_AA)

    for stripe_index in range(8):
        angle = stripe_index * (math.pi / 4.0)
        start_x = int(round(center_x + radius * 0.72 * math.cos(angle)))
        start_y = int(round(center_y + radius * 0.72 * math.sin(angle)))
        end_x = int(round(center_x + radius * 0.98 * math.cos(angle)))
        end_y = int(round(center_y + radius * 0.98 * math.sin(angle)))
        cv2.line(canvas_bgr, (start_x, start_y), (end_x, end_y), rim_bgr, thickness=max(2, radius // 7), lineType=cv2.LINE_AA)

    inner_radius = max(4, int(round(radius * 0.58)))
    cv2.circle(canvas_bgr, (center_x, center_y), inner_radius, (235, 235, 235), thickness=-1, lineType=cv2.LINE_AA)
    cv2.circle(canvas_bgr, (center_x, center_y), inner_radius, (40, 40, 40), thickness=2, lineType=cv2.LINE_AA)


def render_roulette_number_badge(
    number_text: str,
    *,
    width: int = 160,
    height: int = 96,
    background_bgr: tuple[int, int, int] | None = None,
    text_bgr: tuple[int, int, int] | None = None,
    blur_kernel: int = 0,
    low_contrast: bool = False,
    add_chip_occlusion: bool = False,
    use_pil_font: bool = True,
) -> np.ndarray:
    resolved_bg = background_bgr or get_badge_background_bgr(number_text)
    if low_contrast:
        resolved_bg = (58, 62, 68)
        resolved_text = (98, 102, 108)
    else:
        resolved_text = text_bgr or (255, 255, 255)

    canvas_bgr = np.full((height, width, 3), resolved_bg, dtype=np.uint8)

    if use_pil_font:
        pil_rgb = Image.fromarray(cv2.cvtColor(canvas_bgr, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil_rgb)
        font_size = int(height * 0.62)
        font = load_clean_ui_font(font_size)
        bbox = draw.textbbox((0, 0), number_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        pos_x = (width - text_width) // 2 - bbox[0]
        pos_y = (height - text_height) // 2 - bbox[1]
        rgb_text = (resolved_text[2], resolved_text[1], resolved_text[0])
        draw.text((pos_x, pos_y), number_text, fill=rgb_text, font=font)
        canvas_bgr = cv2.cvtColor(np.array(pil_rgb), cv2.COLOR_RGB2BGR)
    else:
        font_scale = max(1.0, height / 42.0)
        thickness = max(2, int(round(height / 24.0)))
        (text_width, text_height), _ = cv2.getTextSize(
            number_text, cv2.FONT_HERSHEY_DUPLEX, font_scale, thickness
        )
        pos_x = max(4, (width - text_width) // 2)
        pos_y = max(text_height + 4, (height + text_height) // 2)
        cv2.putText(
            canvas_bgr,
            number_text,
            (pos_x, pos_y),
            cv2.FONT_HERSHEY_DUPLEX,
            font_scale,
            resolved_text,
            thickness,
            cv2.LINE_AA,
        )

    if add_chip_occlusion:
        chip_radius = max(16, int(min(width, height) * 0.36))
        draw_casino_chip(canvas_bgr, width // 2, height // 2, chip_radius)

    if blur_kernel and blur_kernel >= 3:
        odd_kernel = blur_kernel if blur_kernel % 2 == 1 else blur_kernel + 1
        canvas_bgr = cv2.GaussianBlur(canvas_bgr, (odd_kernel, odd_kernel), 0)

    return canvas_bgr


def _draw_centered_text_in_box(
    canvas_bgr: np.ndarray,
    text: str,
    box_left: int,
    box_top: int,
    box_width: int,
    box_height: int,
    text_bgr: tuple[int, int, int] = (245, 245, 245),
) -> None:
    pil_rgb = Image.fromarray(cv2.cvtColor(canvas_bgr, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_rgb)
    font = load_clean_ui_font(max(14, int(box_height * 0.56)))
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    pos_x = box_left + (box_width - text_width) // 2 - bbox[0]
    pos_y = box_top + (box_height - text_height) // 2 - bbox[1]
    draw.text((pos_x, pos_y), text, fill=(text_bgr[2], text_bgr[1], text_bgr[0]), font=font)
    canvas_bgr[:, :, :] = cv2.cvtColor(np.array(pil_rgb), cv2.COLOR_RGB2BGR)


def render_full_robrun_table_frame(
    *,
    width: int = 1280,
    height: int = 598,
    winning_number: str | None = None,
    countdown_seconds: int | None = None,
    total_bet_text: str | None = None,
    chip_grid_numbers: list[str] | None = None,
    regions: dict[str, dict[str, float]] | None = None,
    blur_winning_region: int = 0,
) -> np.ndarray:
    active_regions = regions or DEFAULT_TEST_REGIONS
    frame_bgr = np.full((height, width, 3), (38, 72, 32), dtype=np.uint8)

    # Top dark HUD bar
    cv2.rectangle(frame_bgr, (0, 0), (width, int(height * 0.12)), (22, 26, 32), thickness=-1)

    # Countdown timer in top center
    timer_box = active_regions["countdown_timer"]
    timer_left = int(round(timer_box["x"] * width))
    timer_top = int(round(timer_box["y"] * height))
    timer_w = int(round(timer_box["width"] * width))
    timer_h = int(round(timer_box["height"] * height))
    cv2.rectangle(frame_bgr, (timer_left, timer_top), (timer_left + timer_w, timer_top + timer_h), (18, 22, 28), -1)
    if countdown_seconds is not None:
        _draw_centered_text_in_box(
            frame_bgr, str(countdown_seconds), timer_left, timer_top, timer_w, timer_h, (255, 255, 255)
        )

    # Total bet in top right
    bet_box = active_regions["total_bet"]
    bet_left = int(round(bet_box["x"] * width))
    bet_top = int(round(bet_box["y"] * height))
    bet_w = int(round(bet_box["width"] * width))
    bet_h = int(round(bet_box["height"] * height))
    cv2.rectangle(frame_bgr, (bet_left, bet_top), (bet_left + bet_w, bet_top + bet_h), (18, 22, 28), -1)
    if total_bet_text is not None:
        _draw_centered_text_in_box(
            frame_bgr, total_bet_text, bet_left, bet_top, bet_w, bet_h, (240, 240, 240)
        )

    # Primary winning number banner
    win_box = active_regions["winning_number"]
    win_left = int(round(win_box["x"] * width))
    win_top = int(round(win_box["y"] * height))
    win_w = max(24, int(round(win_box["width"] * width)))
    win_h = max(24, int(round(win_box["height"] * height)))
    if winning_number is not None:
        badge = render_roulette_number_badge(
            winning_number,
            width=win_w,
            height=win_h,
            blur_kernel=blur_winning_region,
        )
        frame_bgr[win_top : win_top + win_h, win_left : win_left + win_w] = badge
    else:
        cv2.rectangle(frame_bgr, (win_left, win_top), (win_left + win_w, win_top + win_h), (28, 52, 24), -1)

    # 3x12 ROB RUN betting grid (TOP 3..36, MID 2..35, BOT 1..34)
    grid_box = active_regions["betting_grid"]
    grid_left = int(round(grid_box["x"] * width))
    grid_top = int(round(grid_box["y"] * height))
    grid_w = int(round(grid_box["width"] * width))
    grid_h = int(round(grid_box["height"] * height))
    cell_w = grid_w / 12.0
    cell_h = grid_h / 3.0

    chip_targets = set(chip_grid_numbers or [])
    for row_index, row_numbers in enumerate(ROBRUN_GRID_ROWS):
        for col_index, cell_number in enumerate(row_numbers):
            cx1 = int(round(grid_left + col_index * cell_w))
            cy1 = int(round(grid_top + row_index * cell_h))
            cx2 = int(round(grid_left + (col_index + 1) * cell_w))
            cy2 = int(round(grid_top + (row_index + 1) * cell_h))
            cell_bg = get_badge_background_bgr(cell_number)
            cv2.rectangle(frame_bgr, (cx1, cy1), (cx2, cy2), cell_bg, thickness=-1)
            cv2.rectangle(frame_bgr, (cx1, cy1), (cx2, cy2), (210, 210, 210), thickness=1)

            if cell_number in chip_targets:
                chip_cx = (cx1 + cx2) // 2
                chip_cy = (cy1 + cy2) // 2
                chip_radius = max(12, int(min(cell_w, cell_h) * 0.36))
                draw_casino_chip(frame_bgr, chip_cx, chip_cy, chip_radius)

    return frame_bgr


def encode_bgr_to_png_bytes(image_bgr: np.ndarray) -> bytes:
    success, encoded = cv2.imencode(".png", image_bgr)
    if not success:
        raise RuntimeError("Failed to encode synthetic BGR frame to PNG bytes.")
    return encoded.tobytes()
