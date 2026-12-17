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

## ROB RUN Golden Dolly Mode (4-Corner Table Calibration)

Real ROB RUN gameplay places a **3D golden metallic roulette dolly (pawn)** directly on top of the winning number square on the trapezoidal `0 + 3×12` green felt table rather than popping up a separate winning-number banner. The default **`ROB RUN Roulette`** profile starts in **`Golden Dolly (ROB RUN Table)`** mode.

1. **Create or select a Session** on the **Sessions** or **Dashboard** page (set starting bankroll, currency, and optional session budget).
2. Open **Live Monitor**, confirm the mode toggle is set to **`Golden Dolly (ROB RUN Table)`**, and click **Start Monitoring** to share the ROB RUN game tab or window.
3. **Align the 4 Perspective Table Corners** over ROB RUN's `1–36` betting grid so the perspective wireframe snaps onto the felt lines:
   - **`TL: 3`** (Top-Left outer corner of square `3`) — default `[0.180, 0.155]`
   - **`TR: 36`** (Top-Right outer corner of square `36`) — default `[0.818, 0.155]`
   - **`BR: 34`** (Bottom-Right outer corner of square `34`) — default `[0.870, 0.568]`
   - **`BL: 1`** (Bottom-Left outer corner of square `1`) — default `[0.105, 0.568]`
   - The **`0`** trapezoid extends automatically one column width to the left of the `TL–BL` edge—no separate box needed. Use **Reset ROB RUN Default** anytime to restore the reference quad.
4. Click **Test Recognition** while a golden dolly is resting on a winning square to verify the **Detected Dolly Crop Preview**, gold cell highlight, confidence score, and latency without recording a spin.
5. Click **Save Calibration** to persist the 4-corner `table_quad` and `detection_mode` to the profile and **Share-Screen Layout Auto-Memory** (`remember-screen-layout`). Future screen shares at the same resolution or aspect ratio automatically recall your exact alignment.
6. **Privacy & Low-Bandwidth Crop:** In Golden Dolly mode, the browser crops **only** the felt table bounding box (`0` + `1–36` quad + top headspace, scaled to `<= 960px` JPEG) before uploading—surrounding desktop overlays, chat panels, and browser chrome are never transmitted or saved. When the dolly clears between rounds (`no_dolly_present`), the lifecycle detector resets cleanly so back-to-back identical winning numbers (e.g., `30 -> clear -> 30`) record as separate spins.

### Number Popup Mode (OCR) — Other Roulette Games

For roulette games that show a dedicated winning-number popup banner instead of a physical table dolly, switch the Live Monitor / Game Profiles toggle to **`Number Popup (OCR)`**:

1. Keep the region selector on **`winning_number`** and drag the rectangle tightly around the winning-number badge/banner only (never include the `1–36` betting grid inside this box).
2. *(Optional)* Calibrate ROB RUN HUD regions (`countdown_timer`, `total_bet`, `betting_grid`, `dozens`, `outside_bets`, `payout_columns`, `chips`).
3. Click **Test Recognition** to verify the cropped OCR read, then click **Save Calibration**.
4. During live play, high-confidence stable reads (`>= 95%` across `stability_frames`, default 3) auto-record; medium-confidence reads (`80–94%`) enter `AWAITING_CONFIRMATION` for one-click **Confirm Result** or inline **Correct Number**; use **Force Capture / New Spin** if an unusual animation stalls detection.

---

## Learning Center (100 Verified Spins Workflow)

- Every captured spin creates an **unverified** sample (`is_verified = false`) pointing to its cropped PNG screenshot in `data/screenshots/`.
- Unverified samples **never count** toward the `0 / 100` target and are **strictly excluded** from recognition accuracy metrics.
- Confirming or correcting a sample in **Live Monitor** or **Learning Center** assigns it deterministically to `train` (1–60), `validation` (61–80), or unseen `test` (81–100) splits.
- Once 100 verified samples are collected, the Post-100 Evaluation Panel reports split-wise accuracy, per-number error frequencies, and an honest recommendation (never claiming a model was trained when none was).

---

## Online Deployment Guide: Vercel + Railway (Free Trial, $0)

You can host **ROULETTE INTELLIGENCE** online for free using **Railway (Free Trial)** for the FastAPI + OpenCV/ONNX backend and **Vercel (Hobby / Free)** for the React frontend, locked behind a private friends-only team passcode.

> **Separate Service Note:** Your GitHub repository (`httpsGabbae/robrun-weed-timer`) also contains the root ROB RUN Weed Farm Discord bot. Always deploy ROULETTE INTELLIGENCE as a **separate Railway service** pointed at `roulette_intelligence/backend` so the two apps never interfere with each other.

### Step 1: Deploy Backend on Railway (Free Trial)

1. In [Railway](https://railway.com/), click **New Project -> Deploy from GitHub Repo** (or **+ Create -> GitHub Repo** inside an existing project to add a separate service) and select **`httpsGabbae/robrun-weed-timer`**.
2. Open the new service's **Settings**:
   - **Root Directory:** `roulette_intelligence/backend`
   - Railway automatically detects `backend/Dockerfile` and `backend/railway.json` (runs `alembic upgrade head` on boot, binds `--workers 1`, and healthchecks `/api/health`).
3. Attach a **Volume** (Settings -> Volumes -> **+ Add Volume**):
   - **Mount Path:** `/data`
   - This persists your SQLite database (`roulette_intelligence.sqlite3`), verified template crops, and backups across restarts and redeploys.
4. Add **Environment Variables** (Variables tab):
   ```text
   DATA_DIR=/data
   ROULETTE_ACCESS_PASSCODE=<your-team-passcode>
   ROULETTE_CORS_ORIGINS=https://<your-vercel-domain>.vercel.app
   ROULETTE_MAX_SCREENSHOT_STORAGE_MB=200
   ```
   *(Optional: set `ROULETTE_CORS_ORIGIN_REGEX=^https://.*\.vercel\.app$` if you also want Vercel preview URLs to connect.)*
5. Under **Settings -> Networking**, click **Generate Domain** and copy your backend URL (for example: `https://<your-railway-domain>.up.railway.app`).
6. Open `https://<your-railway-domain>.up.railway.app/api/health` in your browser and confirm it returns `"status": "ok"` and `"auth_enabled": true`.

### Step 2: Deploy Frontend on Vercel (Free)

1. In [Vercel](https://vercel.com/), click **Add New... -> Project** and import **`httpsGabbae/robrun-weed-timer`**.
2. Configure the project settings:
   - **Root Directory:** `roulette_intelligence/frontend`
   - **Framework Preset:** `Vite`
   - `frontend/vercel.json` is already included to handle SPA routing cleanly.
3. Add **Environment Variables**:
   ```text
   VITE_API_BASE_URL=https://<your-railway-domain>.up.railway.app
   VITE_DEFAULT_CAPTURE_FPS=1.5
   ```
   *(Do not include a trailing slash on `VITE_API_BASE_URL`. WebSocket `wss://.../ws/live` is derived automatically from `VITE_API_BASE_URL`.)*
4. Click **Deploy**.
5. Once Vercel gives you your live URL (`https://<your-vercel-domain>.vercel.app`), **copy it back into Railway's `ROULETTE_CORS_ORIGINS`** variable so the browser allows API requests from your Vercel site, then let Railway redeploy/apply the variable.
6. Visit your Vercel URL over HTTPS (which satisfies the browser Secure Context requirement for `getDisplayMedia()`), enter your **Display Name** and **Team Passcode**, and start monitoring!

### Step 3: Free Trial Tips & Continuous Share-Screen Learning

- **Friends-Only Private Access:** Share your Vercel URL and `ROULETTE_ACCESS_PASSCODE` only with trusted friends. Each friend can enter their own Display Name at the login gate (recorded in `users`). Leave `ROULETTE_ACCESS_PASSCODE` unset when running locally to keep local mode unlocked with zero login friction.
- **Cold Wakeups & Keep-Alive Heartbeats:** Free/trial containers may sleep after inactivity; the first visit after sleep can take a few seconds to wake up. During active sessions, the app sends a 25-second WebSocket `ping`/`pong` heartbeat so Railway's proxy does not drop live updates.
- **0.5 GB RAM & 0.5 GB Volume Guardrails:** The Railway Dockerfile runs a single Uvicorn worker with `OMP_NUM_THREADS=1` and `OPENBLAS_NUM_THREADS=1` to stay well inside 512 MB RAM. Cropped screenshots are saved compactly (max 320px edge, JPEG quality 82), and when disk usage exceeds `ROULETTE_MAX_SCREENSHOT_STORAGE_MB` (default `200` MB), the backend automatically prunes the oldest **unverified** screenshots while **always preserving `is_verified = true` learning crops**. You can monitor live disk usage in **Settings**.
- **Low-Bandwidth Cloud Capture:** When connected to a remote backend, Live Monitor defaults to **1.5 FPS**, skips unchanged cropped frames on the client before sending any network request, and uploads compact cropped JPEGs instead of full desktop frames.
- **Continuous Template Bank & Share-Screen Auto-Memory:**
  - Every time you or a friend **confirm** or **correct** a spin, the backend immediately refreshes that profile's live **Continuous Template Bank** (capped at `ROULETTE_MAX_TEMPLATES_PER_NUMBER=5` templates per number for bounded RAM) and broadcasts the update to connected clients. Future matching badges fast-path through `learned_template_bank` in `<20ms`, skipping heavy OCR.
  - Every time you click **Save Calibration** in Live Monitor, the profile remembers your normalized crop boxes for that shared screen's resolution and aspect ratio (`remember-screen-layout`). Next time anyone shares that window or a scaled window with the same aspect ratio (within 8%), Live Monitor automatically recalls the calibrated boxes!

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
- `tests/test_cloud_auth_and_continuous_learning.py` — Friends-only passcode auth (REST, screenshot `?token=`, WebSocket `4401` & `?token=`, local unlocked mode), Option A Continuous Template Bank learning/broadcast/fast-path/cap, share-screen layout auto-memory (`exact` + `aspect_ratio`), storage cap auto-pruning preserving verified crops, and Railway/Vercel deployment config validation.
- `tests/test_robrun_dolly_marker_detection.py` — Synthetic perspective-warped ROB RUN table (`0` + `3×12` grid with red/black ovals, tan text, `5k`/`100k` chips), zero false positives when no dolly is present, accurate dolly detection across `0/1/3/17/30/34/36`, tight `crop_bounds` sub-crop parity, ±18% brightness/gamma shift resilience, consecutive identical winning numbers (`30 -> clear -> 30` = 2 spins), layout auto-memory for `table_quad`/`detection_mode`, and legacy DB profile auto-backfill.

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
