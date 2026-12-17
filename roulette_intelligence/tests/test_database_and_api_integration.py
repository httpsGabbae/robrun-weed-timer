import base64
import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

BACKEND_DIRECTORY = Path(__file__).resolve().parent.parent / "backend"
TESTS_DIRECTORY = Path(__file__).resolve().parent
for import_path in (str(BACKEND_DIRECTORY), str(TESTS_DIRECTORY)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

import define_sqlite_database_models_and_connection as database_connection
import run_roulette_intelligence_api_server as api_server
from generate_synthetic_roulette_frames import encode_bgr_to_png_bytes, render_roulette_number_badge
from vision.evaluate_recognition_accuracy_and_templates import assign_dataset_split


@pytest.fixture()
def isolated_api_environment(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    screenshots_dir = data_dir / "screenshots"
    backups_dir = data_dir / "backups"
    sqlite_path = data_dir / "integration_test.sqlite3"
    database_url = f"sqlite:///{sqlite_path.as_posix()}"

    monkeypatch.setenv("ROULETTE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ROULETTE_SCREENSHOTS_DIR", str(screenshots_dir))
    monkeypatch.setenv("ROULETTE_BACKUPS_DIR", str(backups_dir))
    monkeypatch.setenv("ROULETTE_DATABASE_URL", database_url)

    database_connection.reconfigure_database_connection(database_url)
    api_server.spin_lifecycle_registry._detectors.clear()
    api_server.previous_full_frames_by_scope.clear()

    with TestClient(api_server.app) as client:
        yield {
            "client": client,
            "data_dir": data_dir,
            "screenshots_dir": screenshots_dir,
            "backups_dir": backups_dir,
            "sqlite_path": sqlite_path,
            "database_url": database_url,
        }

    database_connection.database_engine.dispose()


def test_alembic_migration_creates_all_eight_tables_and_enforces_foreign_keys(tmp_path):
    alembic_db_path = tmp_path / "alembic_migrated.sqlite3"
    alembic_db_url = f"sqlite:///{alembic_db_path.as_posix()}"
    env = os.environ.copy()
    env["ROULETTE_DATABASE_URL"] = alembic_db_url
    env["ROULETTE_DATA_DIR"] = str(tmp_path)

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIRECTORY),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Alembic upgrade failed: {result.stderr}\n{result.stdout}"

    engine = database_connection.create_database_engine(alembic_db_url)
    try:
        table_names = set(inspect(engine).get_table_names())
        expected_tables = {
            "users",
            "game_profiles",
            "sessions",
            "recognition_logs",
            "spins",
            "learning_samples",
            "bets",
            "bankroll_transactions",
        }
        assert expected_tables.issubset(table_names)

        with engine.connect() as connection:
            fk_enabled = connection.execute(text("PRAGMA foreign_keys")).scalar()
            assert fk_enabled == 1

            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO spins (session_id, sequence_number, winning_number, winning_color, "
                        "detected_at, verification_status) "
                        "VALUES (999999, 1, '17', 'black', CURRENT_TIMESTAMP, 'manual')"
                    )
                )
                connection.commit()
    finally:
        engine.dispose()


def test_session_lifecycle_and_simulated_restart_recovery(isolated_api_environment):
    client = isolated_api_environment["client"]
    database_url = isolated_api_environment["database_url"]

    # Empty state check: analytics must have 0 spins (zero hardcoded data)
    empty_overview = client.get("/api/analytics/overview").json()
    assert empty_overview["total_spins"] == 0
    assert empty_overview["latest_spin"] is None
    assert empty_overview["red_percentage"] == 0.0

    profiles = client.get("/api/profiles").json()
    assert len(profiles) >= 1
    default_profile_id = profiles[0]["id"]

    created = client.post(
        "/api/sessions",
        json={
            "name": "Evening ROB RUN Session",
            "game_profile_id": default_profile_id,
            "starting_bankroll": 500.0,
            "currency": "USD",
            "session_budget": 150.0,
        },
    )
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert created.json()["status"] == "active"

    paused = client.post(f"/api/sessions/{session_id}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    resumed = client.post(f"/api/sessions/{session_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"

    spin_resp = client.post(
        "/api/spins",
        json={"session_id": session_id, "winning_number": "17", "verification_status": "manual"},
    )
    assert spin_resp.status_code == 201

    # Simulate backend restart by reconnecting DB engine and opening a fresh TestClient
    database_connection.reconfigure_database_connection(database_url)
    with TestClient(api_server.app) as restarted_client:
        recovered_session = restarted_client.get(f"/api/sessions/{session_id}")
        assert recovered_session.status_code == 200
        assert recovered_session.json()["status"] == "active"
        assert recovered_session.json()["spin_count"] == 1

        ended = restarted_client.post(f"/api/sessions/{session_id}/end")
        assert ended.status_code == 200
        assert ended.json()["status"] == "ended"
        assert ended.json()["ended_at"] is not None


def test_spin_persistence_correction_deletion_screenshots_and_path_traversal_blocked(
    isolated_api_environment,
):
    client = isolated_api_environment["client"]
    screenshots_dir = isolated_api_environment["screenshots_dir"]

    profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Recognition Test", "game_profile_id": profile_id, "starting_bankroll": 200.0},
    ).json()["id"]

    badge_bytes = encode_bgr_to_png_bytes(render_roulette_number_badge("23"))
    badge_b64 = base64.b64encode(badge_bytes).decode("ascii")

    process_resp = client.post(
        "/api/recognition/process-frame",
        json={
            "cropped_image_base64": badge_b64,
            "profile_id": profile_id,
            "session_id": session_id,
            "force_capture": True,
        },
    )
    assert process_resp.status_code == 200
    payload = process_resp.json()
    assert payload["recognition"]["detected_number"] == "23"
    assert payload["spin"] is not None
    spin_id = payload["spin"]["id"]
    screenshot_url = payload["screenshot_url"]
    assert screenshot_url is not None and screenshot_url.startswith("/api/screenshots/")

    # Screenshot must be served cleanly from disk (not DB blob)
    img_resp = client.get(screenshot_url)
    assert img_resp.status_code == 200
    assert img_resp.content.startswith(b"\x89PNG\r\n\x1a\n")
    saved_filename = screenshot_url.rsplit("/", 1)[-1]
    assert (screenshots_dir / saved_filename).is_file()

    # Path traversal must be strictly blocked on both screenshot & backup download routes
    for traversal_path in [
        "/api/screenshots/..%2F..%2Frequirements.txt",
        "/api/screenshots/..\\..\\requirements.txt",
        "/api/screenshots/sub/file.png",
        "/api/backups/download/..%2Fintegration_test.sqlite3",
        "/api/backups/download/..\\integration_test.sqlite3",
    ]:
        blocked = client.get(traversal_path)
        assert blocked.status_code in {400, 404}

    # Correct the spin number from 23 -> 24
    corrected = client.put(f"/api/spins/{spin_id}", json={"winning_number": "24"})
    assert corrected.status_code == 200
    assert corrected.json()["winning_number"] == "24"
    assert corrected.json()["winning_color"] == "black"
    assert corrected.json()["verification_status"] == "user_corrected"

    # Delete the spin and verify it is removed
    deleted = client.delete(f"/api/spins/{spin_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/spins/{spin_id}").status_code == 404


def test_learning_center_verification_accuracy_and_split_separation(isolated_api_environment):
    client = isolated_api_environment["client"]
    profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Learning Test", "game_profile_id": profile_id, "starting_bankroll": 100.0},
    ).json()["id"]

    sample_ids = []
    for number_text in ("17", "23", "8"):
        png_bytes = encode_bgr_to_png_bytes(render_roulette_number_badge(number_text))
        resp = client.post(
            "/api/recognition/process-frame",
            data={
                "profile_id": str(profile_id),
                "session_id": str(session_id),
                "force_capture": "true",
            },
            files={"file": (f"{number_text}.png", png_bytes, "image/png")},
        )
        assert resp.status_code == 200
        sample_ids.append(resp.json()["learning_sample_id"])

    # Before verification: 3 unverified samples must NOT count toward the 100 target or accuracy
    progress_before = client.get("/api/learning/progress").json()
    assert progress_before["total_samples"] == 3
    assert progress_before["verified_count"] == 0
    assert progress_before["unverified_count"] == 3
    assert progress_before["progress_percent"] == 0.0

    accuracy_before = client.get("/api/learning/accuracy").json()
    assert accuracy_before["verified_samples"] == 0
    assert accuracy_before["unverified_samples_excluded"] == 3
    assert accuracy_before["overall_accuracy_percent"] is None

    # Confirm sample 1 as correct (17 == 17)
    confirm_1 = client.post(
        "/api/learning/samples/confirm",
        json={"sample_id": sample_ids[0], "confirmed_number": "17"},
    )
    assert confirm_1.status_code == 200
    assert confirm_1.json()["sample"]["is_verified"] is True
    assert confirm_1.json()["sample"]["is_correct"] is True

    # Correct sample 2 as wrong (detected 23, user says actual was 24)
    confirm_2 = client.post(
        "/api/learning/samples/confirm",
        json={"sample_id": sample_ids[1], "confirmed_number": "24"},
    )
    assert confirm_2.status_code == 200
    assert confirm_2.json()["sample"]["is_verified"] is True
    assert confirm_2.json()["sample"]["is_correct"] is False

    # Sample 3 remains unverified -> verified_count == 2, accuracy == 1 / 2 == 50.0%
    progress_after = client.get("/api/learning/progress").json()
    assert progress_after["verified_count"] == 2
    assert progress_after["unverified_count"] == 1
    assert progress_after["progress_percent"] == 2.0

    evaluation = client.get("/api/learning/evaluation").json()
    assert evaluation["verified_samples"] == 2
    assert evaluation["unverified_samples_excluded"] == 1
    assert evaluation["correct_predictions"] == 1
    assert evaluation["incorrect_predictions"] == 1
    assert evaluation["overall_accuracy_percent"] == 50.0
    assert evaluation["model_trained"] is False

    # Verify deterministic 60/20/20 train/validation/test split separation across 1..100
    splits = [assign_dataset_split(index) for index in range(1, 101)]
    assert splits[:60] == ["train"] * 60
    assert splits[60:80] == ["validation"] * 20
    assert splits[80:100] == ["test"] * 20


def test_analytics_math_exports_dataset_zip_backup_and_websocket(isolated_api_environment):
    client = isolated_api_environment["client"]
    data_dir = isolated_api_environment["data_dir"]

    profile_id = client.get("/api/profiles").json()[0]["id"]
    session_id = client.post(
        "/api/sessions",
        json={"name": "Analytics & Export Session", "game_profile_id": profile_id, "starting_bankroll": 1000.0},
    ).json()["id"]

    # Record 5 known spins: 1 (red, odd, low), 3 (red, odd, low), 3 (red, odd, low), 2 (black, even, low), 0 (green)
    spin_ids = []
    for num in ["1", "3", "3", "2", "0"]:
        resp = client.post(
            "/api/spins",
            json={"session_id": session_id, "winning_number": num, "verification_status": "user_confirmed"},
        )
        assert resp.status_code == 201
        spin_ids.append(resp.json()["id"])

    # Place one bet so bets.csv is populated
    bet_resp = client.post(
        "/api/bets",
        json={
            "session_id": session_id,
            "associated_spin_id": spin_ids[0],
            "bet_type": "red",
            "selection": "red",
            "amount": 50.0,
        },
    )
    assert bet_resp.status_code == 201

    # Verify exact analytics math
    overview = client.get(f"/api/analytics/overview?session_id={session_id}").json()
    assert overview["total_spins"] == 5
    assert overview["red_percentage"] == 60.0
    assert overview["black_percentage"] == 20.0
    assert overview["green_percentage"] == 20.0
    assert overview["odd_percentage"] == 60.0
    assert overview["even_percentage"] == 20.0
    assert overview["low_percentage"] == 80.0
    assert overview["high_percentage"] == 0.0

    streaks = client.get(f"/api/analytics/streaks?session_id={session_id}").json()
    assert streaks["streaks"]["red"]["longest_streak"] == 3
    assert streaks["streaks"]["green"]["current_streak"] == 1
    assert streaks["repeated_number"]["longest_number"] == "3"
    assert streaks["repeated_number"]["longest_streak"] == 2

    frequency = client.get(f"/api/analytics/frequency?session_id={session_id}").json()
    freq_by_num = {item["number"]: item for item in frequency["frequencies"]}
    assert freq_by_num["3"]["count"] == 2
    assert freq_by_num["3"]["observed_pct"] == 40.0
    assert freq_by_num["0"]["count"] == 1

    # CSV exports
    for endpoint, expected_rows in [
        ("/api/exports/spins.csv", 5),
        ("/api/exports/bets.csv", 1),
        ("/api/exports/sessions.csv", 1),
    ]:
        csv_resp = client.get(endpoint)
        assert csv_resp.status_code == 200
        rows = list(csv.reader(io.StringIO(csv_resp.text)))
        assert len(rows) == expected_rows + 1

    # Add 1 verified learning sample via frame upload so dataset.zip contains an image + metadata
    badge_bytes = encode_bgr_to_png_bytes(render_roulette_number_badge("17"))
    frame_resp = client.post(
        "/api/recognition/process-frame",
        data={"profile_id": str(profile_id), "session_id": str(session_id), "force_capture": "true"},
        files={"file": ("17.png", badge_bytes, "image/png")},
    )
    sample_id = frame_resp.json()["learning_sample_id"]
    client.post(
        "/api/learning/samples/confirm",
        json={"sample_id": sample_id, "confirmed_number": "17"},
    )

    dataset_resp = client.get("/api/exports/dataset.zip")
    assert dataset_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dataset_resp.content), "r") as archive:
        archive_names = archive.namelist()
        assert "metadata.csv" in archive_names
        assert "dataset_manifest.json" in archive_names
        image_members = [name for name in archive_names if name.startswith("images/")]
        assert len(image_members) == 1

        # Verify ZERO local absolute host paths leaked in metadata or manifest
        metadata_text = archive.read("metadata.csv").decode("utf-8")
        manifest_text = archive.read("dataset_manifest.json").decode("utf-8")
        for leaked_token in (str(data_dir), ":\\", "/Users/", "C:/", "D:/", "d:\\", "c:\\"):
            assert leaked_token not in metadata_text
            assert leaked_token not in manifest_text

        manifest_data = json.loads(manifest_text)
        assert manifest_data["sample_count"] == 1

    # SQLite database backup + download + restoration integrity check
    backup_resp = client.post("/api/backups/database")
    assert backup_resp.status_code == 200
    backup_info = backup_resp.json()
    backup_download = client.get(backup_info["download_url"])
    assert backup_download.status_code == 200

    restored_path = data_dir / "restored_check.sqlite3"
    restored_path.write_bytes(backup_download.content)
    restored_conn = sqlite3.connect(str(restored_path))
    try:
        integrity_status = restored_conn.execute("PRAGMA integrity_check").fetchone()[0]
        assert integrity_status == "ok"
        restored_spin_count = restored_conn.execute("SELECT COUNT(*) FROM spins").fetchone()[0]
        assert restored_spin_count == 6
    finally:
        restored_conn.close()

    # Live WebSocket smoke check
    with client.websocket_connect("/ws/live") as websocket:
        initial_event = websocket.receive_json()
        assert initial_event["event_type"] == "monitoring_status"
        assert initial_event["payload"]["connected"] is True

        websocket.send_text("ping")
        pong_event = websocket.receive_json()
        assert pong_event["event_type"] == "pong"
