# ROULETTE INTELLIGENCE

**Live Recognition. Historical Intelligence. Performance Tracking.**

ROULETTE INTELLIGENCE is a local-first web application for real-time roulette screen recognition, spin history tracking, statistical analytics, manual betting & bankroll ledger management, and verified dataset evaluation (100-spin Learning Center). Everything runs locally on your machine with SQLite storage and local ONNX OCR—no external cloud OCR APIs or remote telemetry.

> **Important Note on Real Game Screenshots:** No actual ROB RUN roulette game screenshots were supplied in this repository. All automated recognition tests and initial benchmarks in [RECOGNITION_ACCURACY_REPORT.md](RECOGNITION_ACCURACY_REPORT.md) were executed against controlled synthetic frames modeled after the `1280×598` ROB RUN layout. Before relying on automated recording for live play, calibrate the winning-number region against your live game window and verify your first **100 real spins** in the Learning Center to measure true in-the-wild accuracy.

---

## Architecture Pipeline

```text
Browser Screen Capture (getDisplayMedia, video-only, audio: false)
  -> HTML5 Canvas Frame Sampler (0.5–5 FPS) + Client Frame-Diff Skip
  -> Normalized Region Crop (Winning Number + optional ROB RUN HUD regions)
  -> FastAPI Local Backend (http://127.0.0.1:8765)
       ├── OpenCV Preprocessing (upscale, grayscale, bilateral denoise, CLAHE, optional threshold/invert)
       ├── Chip-vs-Number Occlusion Guard (Hough circles / contour & ring signature)
       ├── Pluggable Hybrid Recognition (RapidOCR ONNX + OpenCV Template Matching)
       ├── Spin Lifecycle State Machine (8 detector states + 6 ROB RUN lifecycle phases, stability window, duplicate guard)
       ├── SQLite Database (WAL mode + PRAGMA foreign_keys=ON, Alembic migrations)
       ├── File-Based Screenshot Storage (data/screenshots/, UUID filenames, no DB blobs)
       └── Live WebSocket Hub (/ws/live)
  -> React + TypeScript + Tailwind + Recharts Dark Industrial UI (http://127.0.0.1:5173)
```

### Directory Layout

- `backend/` — FastAPI server, SQLAlchemy models, Alembic migrations, betting/bankroll ledger, statistics engine, exports/backups, and `backend/vision/` computer vision pipeline.
- `frontend/` — React + TypeScript + Vite + Tailwind CSS + Recharts dark industrial UI (9 pages: Dashboard, Live Monitor, Spin History, Analytics, Betting Tracker, Sessions, Learning Center, Game Profiles, Settings).
- `tests/` — Automated `pytest` suites covering vision/OCR, spin lifecycle state machine, betting/bankroll finance, and full database/API integration.
- `data/` — Local runtime storage (`roulette_intelligence.sqlite3`, `screenshots/`, `backups/`).
- `start_roulette_intelligence.bat` / `start_roulette_intelligence.ps1` — Windows one-click launcher scripts.

---

## Prerequisites

- **OS:** Windows 10/11 (primary target; backend/frontend also run on macOS/Linux)
- **Python:** 3.12+
- **Node.js:** 18+ (20 LTS recommended) with `npm`
- **Browser:** Modern Chromium-based browser (Chrome, Edge, Brave) or Firefox supporting `navigator.mediaDevices.getDisplayMedia`

---

## Step-by-Step Installation

### 1. Backend Setup (Python 3.12 Virtual Environment)

> **Windows Application Control Note:** On Windows machines with Application Control / Smart App Control enabled, wrapper executables inside `.venv\Scripts\` (such as `pip.exe`, `uvicorn.exe`, `pytest.exe`, `alembic.exe`) may be blocked. Always invoke Python tools via `.venv\Scripts\python.exe -m <module>`.

```powershell
cd d:\robrun_timer\roulette_intelligence\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
```

### 2. Frontend Setup (React + Vite)

```powershell
cd d:\robrun_timer\roulette_intelligence\frontend
npm install
npm run build
```

---

## Windows One-Click Startup

Double-click **`start_roulette_intelligence.bat`** (or run **`start_roulette_intelligence.ps1`** in PowerShell):

```powershell
cd d:\robrun_timer\roulette_intelligence
.\start_roulette_intelligence.ps1
```

The launcher verifies that `backend\.venv` and `frontend\node_modules` exist, then starts:
1. **FastAPI Backend API:** `http://127.0.0.1:8765` (Interactive OpenAPI docs at `http://127.0.0.1:8765/docs`)
2. **Vite React Frontend:** `http://127.0.0.1:5173` (automatically opened in your default browser; proxies `/api` and `/ws` to `127.0.0.1:8765`)

Close the two spawned terminal windows to stop both servers cleanly.

### Manual Startup (Two Terminals)

Terminal 1 (Backend):
```powershell
cd d:\robrun_timer\roulette_intelligence\backend
.\.venv\Scripts\python.exe -m uvicorn run_roulette_intelligence_api_server:app --host 127.0.0.1 --port 8765
```

Terminal 2 (Frontend):
```powershell
cd d:\robrun_timer\roulette_intelligence\frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

---

## Localhost Secure Context Requirement (`getDisplayMedia`)

Browsers restrict `navigator.mediaDevices.getDisplayMedia()` to **Secure Contexts**:
- Always open the app via **`http://127.0.0.1:5173`** or **`http://localhost:5173`**.
- Opening via a LAN IP (e.g., `http://192.168.x.x:5173`) without HTTPS will disable `getDisplayMedia()` in the browser.
- Screen sharing is **video-only** (`audio: false`—microphone/system audio is never requested), **never auto-starts** on page load or refresh, and displays an explicit **LIVE SHARING** indicator with an immediate **Stop Monitoring** button.

---

## ROB RUN Roulette Calibration Walkthrough (1280×598 Reference)

The platform ships with a seeded **`ROB RUN Roulette (1280x598 Reference)`** profile (`european`, 0–36) using normalized `[0.0, 1.0]` coordinates so crops scale cleanly across resolutions.

1. **Create or select a Session** on the **Sessions** or **Dashboard** page (set starting bankroll, currency, and optional session budget).
2. Open **Live Monitor** and click **Start Monitoring**. Select the browser tab or application window displaying ROB RUN Roulette.
3. **Calibrate the Winning Number Region first (critical):**
   - Keep the region selector on **`winning_number`**.
   - Drag and resize the rectangle tightly around the **winning number display badge/banner only**—never include the `1–36` betting grid inside this box, or table numbers will interfere with result detection.
4. **(Optional) Calibrate ROB RUN Multi-Region HUD boxes:**
   - `countdown_timer` — Top-center betting countdown seconds.
   - `total_bet` — Top-right total bet numeric readout.
   - `betting_grid` — The `3×12` betting table grid (ROB RUN order: **TOP** `3, 6, ..., 36`, **MIDDLE** `2, 5, ..., 35`, **BOTTOM** `1, 4, ..., 34`).
   - `dozens`, `outside_bets`, `payout_columns`, `chips` — Optional table telemetry regions.
5. Click **Test Recognition** to verify the live cropped preview, detected number, confidence score, and latency without recording a spin.
6. Click **Save Calibration** to persist the normalized coordinates and reference screen resolution (`screen_width × screen_height`) to SQLite.
7. During live play:
   - High-confidence stable reads (`>= 95%` across `stability_frames`, default 3) are auto-recorded.
   - Medium-confidence reads (`80–94%`) enter `AWAITING_CONFIRMATION` for one-click **Confirm Result** or inline **Correct Number**.
   - Use **Force Capture / New Spin** if an unusual animation causes the detector to wait.

---

## Learning Center (100 Verified Spins Workflow)

- Every captured spin creates an **unverified** sample (`is_verified = false`) pointing to its cropped PNG screenshot in `data/screenshots/`.
- Unverified samples **never count** toward the `0 / 100` target and are **strictly excluded** from recognition accuracy metrics.
- Confirming or correcting a sample in **Live Monitor** or **Learning Center** assigns it deterministically to `train` (1–60), `validation` (61–80), or unseen `test` (81–100) splits.
- Once 100 verified samples are collected, the Post-100 Evaluation Panel reports split-wise accuracy, per-number error frequencies, and an honest recommendation (never claiming a model was trained when none was).

---

## Running the Automated Test Suite

```powershell
cd d:\robrun_timer\roulette_intelligence
.\backend\.venv\Scripts\python.exe -m pytest tests\ -v
```

Test suites included:
- `tests/test_roulette_recognition_and_vision.py` — 37 European numbers + American `"00"`, similar digits (`0/6/8/9/1/7`), Gaussian blur & low contrast, multi-resolution cropping & drift warnings, chip occlusion guard, ROB RUN `1280×598` multi-region analysis.
- `tests/test_spin_lifecycle_detection.py` — Stability window transitions, duplicate frame suppression, consecutive identical winning numbers (e.g., `17` -> `17`), animation noise rejection, countdown-0 non-trigger, delayed results, reset & `force_capture`.
- `tests/test_betting_and_bankroll_finance.py` — All 13 bet categories, `0` and `"00"` settlement, multi-bet spins, zero double-counting ledger checks, manual deposits/withdrawals/adjustments, refunds, spin re-settlement, deletions.
- `tests/test_database_and_api_integration.py` — Alembic migration + FK enforcement, session pause/resume/end & restart recovery, screenshot serving & path-traversal blocking, Learning Center verification/split rules, analytics math, CSV & dataset ZIP exports (zero host path leaks), SQLite backup/restore integrity, WebSocket `/ws/live`.

---

## Troubleshooting

| Symptom | Likely Cause | Fix |
| :--- | :--- | :--- |
| **"Screen capture permission denied"** | User dismissed browser share dialog or browser blocked capture | Click **Start Monitoring** again and select a tab/window; verify URL is `http://127.0.0.1:5173` or `http://localhost:5173`. |
| **"`getDisplayMedia` not supported"** | Opened over non-localhost HTTP IP or unsupported browser | Open `http://127.0.0.1:5173` in Chrome, Edge, or Firefox. |
| **OCR reads wrong digits (`6/8/9/0`, `1/7`) or `unreadable`** | Loose crop box, glare/low contrast, or inverted badge theme | Tighten `winning_number` crop in Live Monitor; toggle `clahe_contrast`, `adaptive_threshold`, `invert`, or `upscale_factor` in **Game Profiles** and re-run **Test Recognition**. |
| **"Resolution drifted / Aspect ratio shifted" warning** | Game window was resized >15% from calibrated dimensions | Restore the window size or re-align and click **Save Calibration** in Live Monitor. |
| **Status shows `chip_occluded`** | A circular casino chip overlaps the calibrated crop region | Move the `winning_number` crop off the betting grid onto the dedicated winning result banner; chips intentionally block auto-verification. |
| **WebSocket / Backend disconnected** | FastAPI server on `127.0.0.1:8765` stopped or port busy | Check the backend terminal window, verify port `8765` is free, and relaunch via `start_roulette_intelligence.bat`. |
| **Windows blocks `pip.exe` / `pytest.exe` / `uvicorn.exe`** | Windows Application Control blocks venv `.exe` shims | Always use `backend\.venv\Scripts\python.exe -m <module>` (used automatically by the launcher scripts). |

---

## Data Privacy, Backups & Statistical Disclaimer

- All data remains local in `data/roulette_intelligence.sqlite3` and `data/screenshots/`.
- Export Spins/Bets/Sessions as CSV, export labeled datasets as portable ZIPs (relative `images/` paths only—never leaking local absolute host paths), and trigger SQLite online backups via **Settings**.
- **Statistical Integrity:** Roulette spins are independent random events. Historical frequency deviations and streaks reflect past observations only and never predict future outcomes.
