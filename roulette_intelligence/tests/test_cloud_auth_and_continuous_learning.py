import base64
import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

PROJECT_ROOT_DIRECTORY = Path(__file__).resolve().parent.parent
BACKEND_DIRECTORY = PROJECT_ROOT_DIRECTORY / "backend"
FRONTEND_DIRECTORY = PROJECT_ROOT_DIRECTORY / "frontend"
TESTS_DIRECTORY = Path(__file__).resolve().parent

for import_path in (str(BACKEND_DIRECTORY), str(TESTS_DIRECTORY)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

import define_sqlite_database_models_and_connection as database_connection
import run_roulette_intelligence_api_server as api_server
from define_sqlite_database_models_and_connection import User
from generate_synthetic_roulette_frames import encode_bgr_to_png_bytes, render_roulette_number_badge
from vision.recognize_roulette_table_regions import get_default_recognition_adapter, recognize_result


@pytest.fixture()
def isolated_cloud_environment(tmp_path, monkeypatch):
    data_directory = tmp_path / "cloud_data"
    screenshots_directory = data_directory / "screenshots"
    backups_directory = data_directory / "backups"
    sqlite_file_path = data_directory / "cloud_test.sqlite3"
    database_url = f"sqlite:///{sqlite_file_path.as_posix()}"

    monkeypatch.setenv("ROULETTE_DATA_DIR", str(data_directory))
    monkeypatch.setenv("ROULETTE_SCREENSHOTS_DIR", str(screenshots_directory))
    monkeypatch.setenv("ROULETTE_BACKUPS_DIR", str(backups_directory))
    monkeypatch.setenv("ROULETTE_DATABASE_URL", database_url)
    monkeypatch.delenv("ROULETTE_ACCESS_PASSCODE", raising=False)
    monkeypatch.delenv("ROULETTE_AUTH_SECRET", raising=False)
    monkeypatch.delenv("ROULETTE_MAX_SCREENSHOT_STORAGE_MB", raising=False)
    monkeypatch.delenv("ROULETTE_MAX_TEMPLATES_PER_NUMBER", raising=False)

    database_connection.reconfigure_database_connection(database_url)
    api_server.spin_lifecycle_registry._detectors.clear()
    api_server.previous_full_frames_by_scope.clear()
    get_default_recognition_adapter().template_adapter.clear_all_profile_templates()

    with TestClient(api_server.app) as client:
        yield {
            "client": client,
            "data_directory": data_directory,
            "screenshots_directory": screenshots_directory,
            "backups_directory": backups_directory,
            "sqlite_file_path": sqlite_file_path,
            "database_url": database_url,
        }

    get_default_recognition_adapter().template_adapter.clear_all_profile_templates()
    database_connection.database_engine.dispose()


def test_friends_only_passcode_auth_enforced_and_local_open_mode(
    isolated_cloud_environment,
    monkeypatch,
):
    client = isolated_cloud_environment["client"]

    # Local mode (ROULETTE_ACCESS_PASSCODE unset) must stay open with zero auth friction
    local_status = client.get("/api/auth/status")
    assert local_status.status_code == 200
    assert local_status.json()["auth_enabled"] is False
    assert local_status.json()["authenticated"] is True
    assert client.get("/api/profiles").status_code == 200
    assert client.get("/api/spins").status_code == 200

    with client.websocket_connect("/ws/live") as open_websocket:
        connected_event = open_websocket.receive_json()
        assert connected_event["event_type"] == "monitoring_status"
        assert connected_event["payload"]["connected"] is True

    # Seed one screenshot while open so we can verify screenshot auth gating once locked
    default_profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Auth Gate Session", "game_profile_id": default_profile_id, "starting_bankroll": 250.0},
    ).json()["id"]
    badge_png_bytes = encode_bgr_to_png_bytes(render_roulette_number_badge("17"))
    seeded_frame_response = client.post(
        "/api/recognition/process-frame",
        json={
            "cropped_image_base64": base64.b64encode(badge_png_bytes).decode("ascii"),
            "profile_id": default_profile_id,
            "session_id": session_id,
            "force_capture": True,
        },
    )
    assert seeded_frame_response.status_code == 200
    screenshot_url = seeded_frame_response.json()["screenshot_url"]
    assert screenshot_url and screenshot_url.startswith("/api/screenshots/")

    # Enable friends-only passcode auth
    monkeypatch.setenv("ROULETTE_ACCESS_PASSCODE", "friends-secret-pass-2026")

    # Public endpoints remain reachable without auth
    health_response = client.get("/api/health")
    assert health_response.status_code == 200
    health_payload = health_response.json()
    assert health_payload["status"] == "ok"
    assert health_payload["auth_enabled"] is True
    assert isinstance(health_payload["storage_used_mb"], (int, float))
    assert health_payload["storage_cap_mb"] > 0

    locked_status = client.get("/api/auth/status")
    assert locked_status.status_code == 200
    assert locked_status.json()["auth_enabled"] is True
    assert locked_status.json()["authenticated"] is False

    # Protected REST & screenshot endpoints reject unauthenticated requests with 401
    assert client.get("/api/profiles").status_code == 401
    assert client.get("/api/spins").status_code == 401
    assert client.get(screenshot_url).status_code == 401
    assert client.get("/api/exports/spins.csv").status_code == 401

    # Unauthenticated WebSocket connection must be rejected with code 4401
    with pytest.raises(WebSocketDisconnect) as ws_reject_exc:
        with client.websocket_connect("/ws/live") as rejected_ws:
            rejected_ws.receive_json()
    assert ws_reject_exc.value.code == 4401

    # Wrong passcode returns 401
    wrong_login = client.post(
        "/api/auth/login",
        json={"passcode": "wrong-passcode", "display_name": "Alex"},
    )
    assert wrong_login.status_code == 401

    # Valid passcode + display_name returns token and records friend in users table
    valid_login = client.post(
        "/api/auth/login",
        json={"passcode": "friends-secret-pass-2026", "display_name": "FriendAlex"},
    )
    assert valid_login.status_code == 200
    login_payload = valid_login.json()
    access_token = login_payload["token"]
    assert isinstance(access_token, str) and "." in access_token
    assert login_payload["username"] == "FriendAlex"
    assert login_payload["auth_enabled"] is True
    assert login_payload["expires_at"] > int(time.time())

    db_session = database_connection.SessionFactory()
    try:
        saved_user = db_session.execute(
            select(User).where(User.username == "FriendAlex")
        ).scalar_one_or_none()
        assert saved_user is not None
    finally:
        db_session.close()

    # Auth status recognizes Bearer token
    auth_headers = {"Authorization": f"Bearer {access_token}"}
    authed_status = client.get("/api/auth/status", headers=auth_headers)
    assert authed_status.status_code == 200
    assert authed_status.json()["authenticated"] is True
    assert authed_status.json()["username"] == "FriendAlex"

    # Bearer token unlocks REST endpoints
    assert client.get("/api/profiles", headers=auth_headers).status_code == 200
    assert client.get("/api/spins", headers=auth_headers).status_code == 200

    # Query ?token= unlocks screenshot <img> tags and download links
    screenshot_response = client.get(f"{screenshot_url}?token={access_token}")
    assert screenshot_response.status_code == 200
    assert len(screenshot_response.content) > 100

    # Query ?token= unlocks WebSocket and responds to JSON heartbeat ping with pong
    with client.websocket_connect(f"/ws/live?token={access_token}") as authed_ws:
        initial_ws_event = authed_ws.receive_json()
        assert initial_ws_event["event_type"] == "monitoring_status"
        assert initial_ws_event["payload"]["connected"] is True

        authed_ws.send_text(json.dumps({"type": "ping"}))
        pong_event = authed_ws.receive_json()
        assert pong_event["event_type"] == "pong"

    logout_response = client.post("/api/auth/logout")
    assert logout_response.status_code == 200
    assert logout_response.json()["status"] == "logged_out"


def test_continuous_template_bank_learns_broadcasts_fast_matches_and_respects_cap(
    isolated_cloud_environment,
    monkeypatch,
):
    client = isolated_cloud_environment["client"]
    monkeypatch.setenv("ROULETTE_MAX_TEMPLATES_PER_NUMBER", "2")

    profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Template Learning Session", "game_profile_id": profile_id, "starting_bankroll": 500.0},
    ).json()["id"]

    # Initially empty learned template bank
    initial_bank = client.get(f"/api/learning/templates?profile_id={profile_id}").json()
    assert initial_bank["total_templates"] == 0
    assert initial_bank["covered_count"] == 0
    assert initial_bank["max_templates_per_number"] == 2
    assert initial_bank["auto_learn_active"] is True

    badge_23_bgr = render_roulette_number_badge("23")
    badge_23_b64 = base64.b64encode(encode_bgr_to_png_bytes(badge_23_bgr)).decode("ascii")

    # Capture spin #1 and confirm it while listening on WebSocket for template_bank_updated
    with client.websocket_connect("/ws/live") as live_websocket:
        assert live_websocket.receive_json()["event_type"] == "monitoring_status"

        capture_response = client.post(
            "/api/recognition/process-frame",
            json={
                "cropped_image_base64": badge_23_b64,
                "profile_id": profile_id,
                "session_id": session_id,
                "force_capture": True,
            },
        )
        assert capture_response.status_code == 200
        capture_payload = capture_response.json()
        spin_id = capture_payload["spin"]["id"]
        sample_id = capture_payload["learning_sample_id"]

        confirm_response = client.post(
            "/api/recognition/confirm",
            json={
                "spin_id": spin_id,
                "learning_sample_id": sample_id,
                "confirmed_number": "23",
            },
        )
        assert confirm_response.status_code == 200
        confirm_payload = confirm_response.json()
        assert confirm_payload["template_bank"]["total_templates"] == 1
        assert "23" in confirm_payload["template_bank"]["covered_numbers"]

        # Drain broadcasted events and assert template_bank_updated arrived
        received_template_event = None
        for _ in range(12):
            event_message = live_websocket.receive_json()
            if event_message.get("event_type") == "template_bank_updated":
                received_template_event = event_message
                break
        assert received_template_event is not None
        assert received_template_event["payload"]["total_templates"] == 1
        assert "23" in received_template_event["payload"]["covered_numbers"]

    # GET /api/learning/templates reflects updated bank immediately
    updated_bank = client.get(f"/api/learning/templates?profile_id={profile_id}").json()
    assert updated_bank["total_templates"] >= 1
    assert "23" in updated_bank["covered_numbers"]
    assert updated_bank["template_counts_by_number"]["23"] == 1

    # Subsequent recognize_result on the same visual badge matches fast via learned_template_bank
    db_session = database_connection.SessionFactory()
    try:
        game_profile = db_session.get(database_connection.GameProfile, profile_id)
        start_clock = time.perf_counter()
        learned_recognition = recognize_result(
            badge_23_bgr,
            game_profile=game_profile,
            already_cropped=True,
        )
        elapsed_ms = (time.perf_counter() - start_clock) * 1000.0
    finally:
        db_session.close()

    assert learned_recognition["detected_number"] == "23"
    assert learned_recognition["recognition_method"] == "learned_template_bank"
    assert learned_recognition["confidence"] >= 93.0
    assert elapsed_ms < 250.0

    # Add 3 more verified samples for "23" (total 4 verified) and verify cap of 2 is strictly enforced
    for _ in range(3):
        extra_capture = client.post(
            "/api/recognition/process-frame",
            json={
                "cropped_image_base64": badge_23_b64,
                "profile_id": profile_id,
                "session_id": session_id,
                "force_capture": True,
            },
        )
        assert extra_capture.status_code == 200
        extra_sample_id = extra_capture.json()["learning_sample_id"]
        extra_confirm = client.post(
            "/api/learning/samples/confirm",
            json={"sample_id": extra_sample_id, "confirmed_number": "23"},
        )
        assert extra_confirm.status_code == 200

    capped_bank = client.get(f"/api/learning/templates?profile_id={profile_id}").json()
    assert capped_bank["max_templates_per_number"] == 2
    assert capped_bank["template_counts_by_number"]["23"] == 2
    assert capped_bank["total_templates"] == 2


def test_share_screen_layout_auto_memory_exact_and_aspect_ratio_matching(
    isolated_cloud_environment,
):
    client = isolated_cloud_environment["client"]
    profile_id = client.get("/api/profiles").json()[0]["id"]

    # Remember ROB RUN 1280x598 layout
    save_robrun = client.post(
        f"/api/profiles/{profile_id}/remember-screen-layout",
        json={
            "screen_width": 1280,
            "screen_height": 598,
            "region_x": 0.43,
            "region_y": 0.15,
            "region_width": 0.14,
            "region_height": 0.13,
            "secondary_regions": {
                "countdown_timer": {"x": 0.44, "y": 0.02, "width": 0.12, "height": 0.08}
            },
            "source_label": "ROB RUN Window",
        },
    )
    assert save_robrun.status_code == 200
    assert save_robrun.json()["status"] == "remembered"
    assert save_robrun.json()["layout_key"] == "1280x598"
    assert save_robrun.json()["remembered_count"] == 1

    # Remember 1920x1080 (16:9) layout on the same profile
    save_full_hd = client.post(
        f"/api/profiles/{profile_id}/remember-screen-layout",
        json={
            "screen_width": 1920,
            "screen_height": 1080,
            "region_x": 0.46,
            "region_y": 0.18,
            "region_width": 0.10,
            "region_height": 0.11,
            "source_label": "1080p Monitor",
        },
    )
    assert save_full_hd.status_code == 200
    assert save_full_hd.json()["layout_key"] == "1920x1080"
    assert save_full_hd.json()["remembered_count"] == 2

    # Exact match for 1280x598
    exact_robrun = client.get(
        f"/api/profiles/{profile_id}/match-screen-layout?width=1280&height=598"
    )
    assert exact_robrun.status_code == 200
    exact_robrun_payload = exact_robrun.json()
    assert exact_robrun_payload["matched"] is True
    assert exact_robrun_payload["match_type"] == "exact"
    assert exact_robrun_payload["layout"]["region_x"] == pytest.approx(0.43)
    assert exact_robrun_payload["layout"]["region_y"] == pytest.approx(0.15)

    # Exact match for 1920x1080
    exact_1080p = client.get(
        f"/api/profiles/{profile_id}/match-screen-layout?width=1920&height=1080"
    )
    assert exact_1080p.status_code == 200
    assert exact_1080p.json()["matched"] is True
    assert exact_1080p.json()["match_type"] == "exact"
    assert exact_1080p.json()["layout"]["region_x"] == pytest.approx(0.46)

    # Scaled 16:9 resolution (2560x1440) matches 1920x1080 via aspect_ratio
    scaled_1440p = client.get(
        f"/api/profiles/{profile_id}/match-screen-layout?width=2560&height=1440"
    )
    assert scaled_1440p.status_code == 200
    scaled_payload = scaled_1440p.json()
    assert scaled_payload["matched"] is True
    assert scaled_payload["match_type"] == "aspect_ratio"
    assert scaled_payload["layout"]["layout_key"] == "1920x1080"
    assert scaled_payload["layout"]["region_x"] == pytest.approx(0.46)

    # Unmatched square aspect ratio (1000x1000) falls back cleanly to default
    unmatched_square = client.get(
        f"/api/profiles/{profile_id}/match-screen-layout?width=1000&height=1000"
    )
    assert unmatched_square.status_code == 200
    assert unmatched_square.json()["matched"] is False
    assert unmatched_square.json()["match_type"] == "default"


def test_storage_cap_auto_pruning_preserves_verified_learning_samples(
    isolated_cloud_environment,
    monkeypatch,
):
    client = isolated_cloud_environment["client"]
    screenshots_directory = isolated_cloud_environment["screenshots_directory"]
    profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Storage Pruning Session", "game_profile_id": profile_id, "starting_bankroll": 300.0},
    ).json()["id"]

    # Create 1 verified sample crop first
    verified_badge_b64 = base64.b64encode(
        encode_bgr_to_png_bytes(render_roulette_number_badge("32"))
    ).decode("ascii")
    verified_capture = client.post(
        "/api/recognition/process-frame",
        json={
            "cropped_image_base64": verified_badge_b64,
            "profile_id": profile_id,
            "session_id": session_id,
            "force_capture": True,
        },
    )
    assert verified_capture.status_code == 200
    verified_sample_id = verified_capture.json()["learning_sample_id"]
    verified_filename = verified_capture.json()["screenshot_url"].rsplit("/", 1)[-1]
    verified_file_path = screenshots_directory / verified_filename
    assert verified_file_path.is_file()

    confirm_resp = client.post(
        "/api/learning/samples/confirm",
        json={"sample_id": verified_sample_id, "confirmed_number": "32"},
    )
    assert confirm_resp.status_code == 200

    # Seed older unverified screenshot files totaling > 0.02 MB so a 0.01 MB cap triggers pruning
    old_unverified_files: list[Path] = []
    base_mtime = time.time() - 3600.0
    for index in range(3):
        unverified_file = screenshots_directory / f"old_unverified_{index}.jpg"
        unverified_file.write_bytes(os.urandom(8 * 1024))
        os.utime(unverified_file, (base_mtime + index * 10, base_mtime + index * 10))
        old_unverified_files.append(unverified_file)

    # Set tiny 0.01 MB storage cap and trigger frame capture (which runs automatic pruning)
    monkeypatch.setenv("ROULETTE_MAX_SCREENSHOT_STORAGE_MB", "0.01")
    trigger_badge_b64 = base64.b64encode(
        encode_bgr_to_png_bytes(render_roulette_number_badge("11"))
    ).decode("ascii")
    trigger_capture = client.post(
        "/api/recognition/process-frame",
        json={
            "cropped_image_base64": trigger_badge_b64,
            "profile_id": profile_id,
            "session_id": session_id,
            "force_capture": True,
        },
    )
    assert trigger_capture.status_code == 200

    # Oldest unverified files must be pruned while the verified sample file stays intact
    assert not old_unverified_files[0].exists()
    assert verified_file_path.is_file()


def test_cloud_deployment_config_files_exist_and_parse_cleanly():
    dockerfile_path = BACKEND_DIRECTORY / "Dockerfile"
    railway_json_path = BACKEND_DIRECTORY / "railway.json"
    vercel_json_path = FRONTEND_DIRECTORY / "vercel.json"
    frontend_env_example_path = FRONTEND_DIRECTORY / ".env.example"

    assert dockerfile_path.is_file()
    assert railway_json_path.is_file()
    assert vercel_json_path.is_file()
    assert frontend_env_example_path.is_file()

    dockerfile_text = dockerfile_path.read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in dockerfile_text
    assert "DATA_DIR=/data" in dockerfile_text
    assert "alembic upgrade head" in dockerfile_text
    assert "run_roulette_intelligence_api_server:app" in dockerfile_text
    assert "--workers 1" in dockerfile_text

    railway_config = json.loads(railway_json_path.read_text(encoding="utf-8"))
    assert railway_config["build"]["builder"] == "DOCKERFILE"
    assert railway_config["deploy"]["healthcheckPath"] == "/api/health"
    assert railway_config["deploy"]["restartPolicyType"] == "ON_FAILURE"

    vercel_config = json.loads(vercel_json_path.read_text(encoding="utf-8"))
    assert isinstance(vercel_config.get("rewrites"), list)
    assert any(
        rule.get("source") == "/(.*)" and rule.get("destination") == "/index.html"
        for rule in vercel_config["rewrites"]
    )

    env_example_text = frontend_env_example_path.read_text(encoding="utf-8")
    for required_var in ("VITE_API_BASE_URL", "VITE_WS_URL", "VITE_DEFAULT_CAPTURE_FPS"):
        assert required_var in env_example_text


def test_above_95_confidence_detection_auto_enrolls_into_template_bank(
    isolated_cloud_environment,
):
    client = isolated_cloud_environment["client"]
    profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Auto Template Session", "game_profile_id": profile_id, "starting_bankroll": 500.0},
    ).json()["id"]

    assert client.get(f"/api/learning/templates?profile_id={profile_id}").json()["total_templates"] == 0

    badge_17_b64 = base64.b64encode(
        encode_bgr_to_png_bytes(render_roulette_number_badge("17"))
    ).decode("ascii")
    capture_resp = client.post(
        "/api/recognition/process-frame",
        json={
            "cropped_image_base64": badge_17_b64,
            "profile_id": profile_id,
            "session_id": session_id,
            "force_capture": True,
        },
    )
    assert capture_resp.status_code == 200
    payload = capture_resp.json()
    assert payload["recognition"]["detected_number"] == "17"
    assert payload["recognition"]["confidence"] > 95.0
    assert payload["template_bank"] is not None
    assert payload["template_bank"]["total_templates"] == 1
    assert "17" in payload["template_bank"]["covered_numbers"]

    # Immediately reflected on GET /api/learning/templates without manual confirmation
    bank = client.get(f"/api/learning/templates?profile_id={profile_id}").json()
    assert bank["total_templates"] == 1
    assert "17" in bank["covered_numbers"]

