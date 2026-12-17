# Recognition Accuracy & Benchmark Report

> **CRITICAL DISCLOSURE — SYNTHETIC BENCHMARKS ONLY:**
> **No actual ROB RUN roulette game screenshots were supplied in this repository.**
> Every measurement in this report comes from controlled synthetic test images rendered with OpenCV and Pillow (modeled on the `1280×598` ROB RUN Roulette reference layout). These numbers verify pipeline correctness, preprocessing resilience, chip-occlusion safety, and latency characteristics under controlled conditions—they do **not** represent live casino/game recognition accuracy. Real-world accuracy **must** be measured on live captures using the **Learning Center's 100 verified spins workflow** (split deterministically into 60 train / 20 validation / 20 unseen test samples).

---

## Test Environment & Pipeline Configuration

- **Runtime:** Python 3.12.10 (Windows, CPU-only local execution — zero cloud OCR calls)
- **Vision Stack:** OpenCV (`opencv-python-headless 5.1.0`), `rapidocr-onnxruntime 1.4.4`, Pillow, NumPy
- **Adapter:** `CombinedRecognitionAdapter` (`RapidOcrEngineAdapter` + `OpenCvTemplateMatcherAdapter`)
- **Automated Test Verification:** `45 / 45` `pytest` tests passing across `tests/test_roulette_recognition_and_vision.py`, `tests/test_spin_lifecycle_detection.py`, `tests/test_betting_and_bankroll_finance.py`, and `tests/test_database_and_api_integration.py`.
- **Warmup:** One untimed inference call was executed prior to timing so latency reflects steady-state ONNX Runtime performance.

---

## Executive Summary of Measured Synthetic Results

| Benchmark Category | Cases | Passed / Blocked | Pass Rate | Avg Latency (ms) | Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **All 37 European Numbers (`0`–`36`) + American `"00"`** | 38 | 38 / 38 | **100.0%** | **842.09 ms** | `"00"` strictly distinct from `"0"`; 38/38 `valid_auto_eligible` |
| **Similar-Looking Digits (`0, 6, 8, 9, 1, 7`) × 2 Fonts** | 12 | 12 / 12 | **100.0%** | — | Tested across PIL Arial Bold & OpenCV `FONT_HERSHEY_DUPLEX` |
| **Gaussian Blur Sweep (`k=3, 5, 9, 15, 25`)** | 50 | 50 / 50 | **100.0%** | **367–509 ms** | 10 representative numbers per kernel size |
| **Low-Contrast Badges (Δ40 luminance)** | 10 | 10 / 10 | **100.0%** | **370.29 ms** | Recovered by contrast stretch + CLAHE + foreground Otsu |
| **Chip-on-Number Occlusion Guard** | 10 | 10 / 10 blocked | **100.0%** | **1466.58 ms** | **0** false `valid_auto_eligible` results (`chip_occluded`) |
| **Multi-Resolution ROB RUN Full Table (`1280×598`, `1920×1080`, `1366×768`)** | 3 | 3 / 3 HUD+Winner | **100.0%** | **6,399–15,845 ms** | Drift warning triggered accurately; chip-to-cell mapping degrades under drift (see Failure Modes) |

---

## 1. Per-Number Recognition Results (European `0`–`36` + American `"00"`)

All 38 synthetic winning-number badges (`160×96` px, red/black/green backgrounds, bold white digits) were evaluated individually (`already_cropped=True`):

- **Exact Match Accuracy:** **38 / 38 (100.0%)**
- **Auto-Eligible Rate (`>= 95%` confidence):** **38 / 38 (100.0%)**
- **Latency Distribution:** Mean **842.09 ms**, Min **624.28 ms** (`"7"`), Max **1453.52 ms** (`"22"`)
- **American `"00"` vs `"0"` Separation:**
  - In `american` mode, `"00"` recognized as `"00"` (`99.5%`, `hybrid_ocr_template`, `1080.47 ms`) and `"0"` recognized as `"0"` (`99.5%`, `hybrid_ocr_template`, `817.48 ms`).
  - In `european` mode, `"00"` is explicitly rejected as `out_of_range` and never conflated with `"0"`.

| Number | Detected | Method | Confidence | Status | Latency (ms) | Number | Detected | Method | Confidence | Status | Latency (ms) |
| :---: | :---: | :--- | :---: | :--- | :---: | :---: | :---: | :--- | :---: | :--- | :---: |
| `0` | `0` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 817.48 | `19` | `19` | `rapidocr` | 99.5% | `valid_auto_eligible` | 804.84 |
| `1` | `1` | `rapidocr` | 99.5% | `valid_auto_eligible` | 837.27 | `20` | `20` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 728.36 |
| `2` | `2` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 969.25 | `21` | `21` | `rapidocr` | 99.5% | `valid_auto_eligible` | 730.52 |
| `3` | `3` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 855.28 | `22` | `22` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 1453.52 |
| `4` | `4` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 777.89 | `23` | `23` | `rapidocr` | 99.5% | `valid_auto_eligible` | 818.12 |
| `5` | `5` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 713.42 | `24` | `24` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 776.67 |
| `6` | `6` | `rapidocr` | 99.5% | `valid_auto_eligible` | 765.85 | `25` | `25` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 857.80 |
| `7` | `7` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 624.28 | `26` | `26` | `rapidocr` | 99.5% | `valid_auto_eligible` | 692.65 |
| `8` | `8` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 656.38 | `27` | `27` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 986.08 |
| `9` | `9` | `rapidocr` | 99.5% | `valid_auto_eligible` | 683.05 | `28` | `28` | `rapidocr` | 99.5% | `valid_auto_eligible` | 883.81 |
| `10` | `10` | `rapidocr` | 99.5% | `valid_auto_eligible` | 673.79 | `29` | `29` | `rapidocr` | 99.5% | `valid_auto_eligible` | 1166.54 |
| `11` | `11` | `rapidocr` | 99.5% | `valid_auto_eligible` | 700.56 | `30` | `30` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 899.99 |
| `12` | `12` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 805.61 | `31` | `31` | `rapidocr` | 99.5% | `valid_auto_eligible` | 828.78 |
| `13` | `13` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 838.46 | `32` | `32` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 692.48 |
| `14` | `14` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 790.54 | `33` | `33` | `rapidocr` | 99.5% | `valid_auto_eligible` | 745.22 |
| `15` | `15` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 683.61 | `34` | `34` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 1025.98 |
| `16` | `16` | `rapidocr` | 99.5% | `valid_auto_eligible` | 956.90 | `35` | `35` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 968.98 |
| `17` | `17` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 829.85 | `36` | `36` | `rapidocr` | 99.5% | `valid_auto_eligible` | 1159.92 |
| `18` | `18` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 719.18 | `00` | `00` | `hybrid_ocr_template` | 99.5% | `valid_auto_eligible` | 1080.47 |

---

## 2. Stress Tests: Blur, Low Contrast, and Chip Occlusion

Tested on 10 representative numbers (`0, 6, 8, 9, 1, 7, 17, 23, 28, 36`):

### Gaussian Blur Sweep

| Gaussian Kernel | Accuracy | Auto-Eligible | Avg Latency (ms) | Failures |
| :---: | :---: | :---: | :---: | :--- |
| `3×3` | 10 / 10 (100.0%) | 10 | 447.00 ms | None |
| `5×5` | 10 / 10 (100.0%) | 10 | 367.19 ms | None |
| `9×9` | 10 / 10 (100.0%) | 10 | 385.38 ms | None |
| `15×15` | 10 / 10 (100.0%) | 10 | 382.75 ms | None |
| `25×25` | 10 / 10 (100.0%) | 10 | 508.68 ms | None |

### Low-Contrast Sweep
- Foreground RGB `(108, 102, 98)` on background RGB `(68, 62, 58)` (Δ40 luminance): **10 / 10 (100.0%)**, avg latency **370.29 ms**.

### Chip-on-Number Occlusion Safety Guard
- Circular dashed casino chips rendered centered over each of the 10 numbers:
  - **Blocked as `chip_occluded`:** **10 / 10 (100.0%)**
  - **False `valid_auto_eligible`:** **0 / 10 (0.0%)**
  - **Avg Latency:** **1466.58 ms** (higher due to multi-pass OCR fallback before chip cap)
- **Bug Found & Fixed During QA:** An earlier build falsely flagged clean white-on-green `"00"` badges as `chip_occluded` because hollow `"0"` inner/outer contours triggered the concentric-circle heuristic. `@vision-engine` fixed `detect_chip_occlusion` so concentric boost only applies to circles that pass chip-ring appearance checks, restoring `"00"` recognition while keeping 10/10 real chip occlusions blocked.

---

## 3. Multi-Resolution ROB RUN Full-Table Analysis

Calibrated reference profile: `1280×598`. Full table frames rendered with winning number `"32"`, countdown `12`, total bet `"$450"`, and 3 casino chips on grid cells `3`, `17`, and `34`:

| Frame Resolution | Winning Number | Countdown | Total Bet | Drift Warning | Chips Detected | Occupied Grid Cells | Full-Frame Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :---: |
| `1280×598` (calibrated) | `32` (pass) | `12` (pass) | `450.0` (pass) | `False` | 6 | `['17', '34', '3']` (all 3 mapped) | 6,399.15 ms |
| `1920×1080` (16:9 drift) | `32` (pass) | `12` (pass) | `450.0` (pass) | `True` (expected) | 5 | `['18', '3']` (drifted) | 10,944.40 ms |
| `1366×768` (16:9 drift) | `32` (pass) | `12` (pass) | `450.0` (pass) | `True` (expected) | 3 | `['17', '3']` (`34` missed) | 15,844.76 ms |

---

## 4. Known Failure Modes, Limits & Real-World Caveats

1. **Synthetic vs. Live Game Gap:** Uniform flat synthetic badges survive extreme blur (`25×25`) far better than real 3D/WebGL casino HUDs that have specular reflections, metallic bevels, translucent animations, or wheel motion blur. Expect lower initial confidence on live ROB RUN captures until crop bounds and preprocessing flags are tuned.
2. **CPU Latency & Frame Rate Budget:**
   - Cropped winning-number recognition averages **~370–842 ms** on CPU (meaning effective backend throughput is ~1–2.5 frames/sec per cropped request). Client-side HTML5 canvas frame-diff skipping in Live Monitor is critical so unchanged frames are never re-sent to the backend.
   - Full-frame multi-region `analyze_robrun_table_frame` runs **6.4s–15.8s** on CPU because it performs multiple OCR passes (winning banner + countdown + total bet) plus full-table Hough/contour chip scanning. Use cropped winning-number polling for live spin capture and trigger full-frame analysis sparingly.
3. **Chip Detection False Positives & Resolution Drift Sensitivity:**
   - Even at calibrated `1280×598`, Hough + contour detection found 6 candidate circles for 3 drawn chips (nested/overlapping edges). Chip counts should be treated as **advisory telemetry**, never as financial bet amounts (bets are tracked explicitly in the Betting Tracker).
   - Under aspect-ratio drift (`1920×1080` and `1366×768` vs `1280×598`), chip-to-grid cell mapping shifted (`17` -> `18`) or dropped cells (`34`), confirming that operators should recalibrate whenever the resolution-drift banner appears.
4. **No Trained Custom ML Model:** As reported honestly by `/api/learning/evaluation` (`model_trained: false`), the system currently uses local RapidOCR ONNX weights + OpenCV template matching. Only after collecting and verifying **100 real spins** in the Learning Center should unseen test-split errors be inspected to decide whether preprocessing tuning, verified template expansion, or a custom digit classifier is warranted.
