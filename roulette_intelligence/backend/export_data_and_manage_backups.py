import csv
import io
import json
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from configure_app_paths_and_settings import (
    ensure_storage_directories,
    get_backups_directory,
    get_screenshots_directory,
    get_sqlite_file_path_from_url,
)
from define_sqlite_database_models_and_connection import (
    BetRecord,
    LearningSample,
    SessionRecord,
    SpinRecord,
)


def _format_iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def export_spins_to_csv(database_session: Session, session_id: int | None = None) -> str:
    query = select(SpinRecord).order_by(SpinRecord.detected_at.asc(), SpinRecord.id.asc())
    if session_id is not None:
        query = query.where(SpinRecord.session_id == session_id)
    spins = list(database_session.execute(query).scalars().all())

    output_buffer = io.StringIO()
    writer = csv.writer(output_buffer)
    writer.writerow(
        [
            "id",
            "session_id",
            "sequence_number",
            "winning_number",
            "winning_color",
            "verification_status",
            "recognition_log_id",
            "detected_at",
            "verified_at",
        ]
    )
    for spin in spins:
        writer.writerow(
            [
                spin.id,
                spin.session_id,
                spin.sequence_number,
                spin.winning_number,
                spin.winning_color,
                spin.verification_status,
                spin.recognition_log_id or "",
                _format_iso(spin.detected_at),
                _format_iso(spin.verified_at),
            ]
        )
    return output_buffer.getvalue()


def export_bets_to_csv(database_session: Session, session_id: int | None = None) -> str:
    query = select(BetRecord).order_by(BetRecord.created_at.asc(), BetRecord.id.asc())
    if session_id is not None:
        query = query.where(BetRecord.session_id == session_id)
    bets = list(database_session.execute(query).scalars().all())

    output_buffer = io.StringIO()
    writer = csv.writer(output_buffer)
    writer.writerow(
        [
            "id",
            "session_id",
            "associated_spin_id",
            "bet_type",
            "selection",
            "amount",
            "payout",
            "net_profit",
            "status",
            "created_at",
            "settled_at",
        ]
    )
    for bet in bets:
        writer.writerow(
            [
                bet.id,
                bet.session_id,
                bet.associated_spin_id or "",
                bet.bet_type,
                bet.selection,
                round(bet.amount, 2),
                round(bet.payout, 2),
                round(bet.net_profit, 2),
                bet.status,
                _format_iso(bet.created_at),
                _format_iso(bet.settled_at),
            ]
        )
    return output_buffer.getvalue()


def export_sessions_to_csv(database_session: Session) -> str:
    sessions = list(
        database_session.execute(
            select(SessionRecord).order_by(SessionRecord.started_at.asc(), SessionRecord.id.asc())
        ).scalars().all()
    )

    output_buffer = io.StringIO()
    writer = csv.writer(output_buffer)
    writer.writerow(
        [
            "id",
            "name",
            "game_profile_id",
            "starting_bankroll",
            "ending_bankroll",
            "currency",
            "session_budget",
            "status",
            "started_at",
            "ended_at",
        ]
    )
    for session_row in sessions:
        writer.writerow(
            [
                session_row.id,
                session_row.name,
                session_row.game_profile_id or "",
                round(session_row.starting_bankroll, 2),
                round(session_row.ending_bankroll, 2) if session_row.ending_bankroll is not None else "",
                session_row.currency,
                round(session_row.session_budget, 2) if session_row.session_budget is not None else "",
                session_row.status,
                _format_iso(session_row.started_at),
                _format_iso(session_row.ended_at),
            ]
        )
    return output_buffer.getvalue()


def _resolve_safe_screenshot_file(raw_screenshot_path: str) -> Path | None:
    if not raw_screenshot_path:
        return None
    screenshots_directory = get_screenshots_directory().resolve()
    filename_only = Path(raw_screenshot_path).name
    if not filename_only or filename_only in {".", ".."}:
        return None
    candidate = (screenshots_directory / filename_only).resolve()
    if candidate.parent != screenshots_directory or not candidate.is_file():
        return None
    return candidate


def build_labeled_dataset_zip(
    database_session: Session,
    verified_only: bool = True,
) -> bytes:
    query = select(LearningSample).order_by(LearningSample.created_at.asc(), LearningSample.id.asc())
    if verified_only:
        query = query.where(LearningSample.is_verified.is_(True))
    samples = list(database_session.execute(query).scalars().all())

    metadata_buffer = io.StringIO()
    metadata_writer = csv.writer(metadata_buffer)
    metadata_writer.writerow(
        [
            "sample_id",
            "game_profile_id",
            "relative_image_path",
            "detected_number",
            "confirmed_number",
            "confidence",
            "recognition_method",
            "preprocessing_version",
            "is_verified",
            "is_correct",
            "dataset_split",
            "created_at",
            "verified_at",
        ]
    )

    manifest_records: list[dict[str, Any]] = []
    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        added_filenames: set[str] = set()
        for sample in samples:
            safe_file = _resolve_safe_screenshot_file(sample.screenshot_path)
            safe_basename = safe_file.name if safe_file else Path(sample.screenshot_path).name
            relative_image_path = f"images/{safe_basename}" if safe_basename else ""

            if safe_file is not None and relative_image_path not in added_filenames:
                archive.write(safe_file, arcname=relative_image_path)
                added_filenames.add(relative_image_path)

            metadata_writer.writerow(
                [
                    sample.id,
                    sample.game_profile_id or "",
                    relative_image_path,
                    sample.detected_number or "",
                    sample.confirmed_number or "",
                    round(sample.confidence, 2),
                    sample.recognition_method,
                    sample.preprocessing_version,
                    sample.is_verified,
                    sample.is_correct if sample.is_correct is not None else "",
                    sample.dataset_split,
                    _format_iso(sample.created_at),
                    _format_iso(sample.verified_at),
                ]
            )

            manifest_records.append(
                {
                    "sample_id": sample.id,
                    "game_profile_id": sample.game_profile_id,
                    "relative_image_path": relative_image_path,
                    "detected_number": sample.detected_number,
                    "confirmed_number": sample.confirmed_number,
                    "confidence": round(sample.confidence, 2),
                    "recognition_method": sample.recognition_method,
                    "preprocessing_version": sample.preprocessing_version,
                    "is_verified": sample.is_verified,
                    "is_correct": sample.is_correct,
                    "dataset_split": sample.dataset_split,
                    "created_at": _format_iso(sample.created_at),
                    "verified_at": _format_iso(sample.verified_at),
                }
            )

        archive.writestr("metadata.csv", metadata_buffer.getvalue())
        manifest_payload = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "verified_only": verified_only,
            "sample_count": len(manifest_records),
            "samples": manifest_records,
        }
        archive.writestr("dataset_manifest.json", json.dumps(manifest_payload, indent=2))

    return zip_buffer.getvalue()


def create_sqlite_database_backup(database_url: str | None = None) -> dict[str, Any]:
    ensure_storage_directories()
    source_sqlite_path = get_sqlite_file_path_from_url(database_url)
    if source_sqlite_path is None or not source_sqlite_path.exists():
        raise ValueError("SQLite database file is not available for file-based backup.")

    backups_directory = get_backups_directory()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    backup_filename = f"roulette_db_backup_{timestamp}.sqlite3"
    backup_file_path = backups_directory / backup_filename

    source_connection = sqlite3.connect(str(source_sqlite_path))
    destination_connection = sqlite3.connect(str(backup_file_path))
    try:
        source_connection.backup(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()

    return {
        "filename": backup_filename,
        "backup_type": "database",
        "size_bytes": backup_file_path.stat().st_size,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "download_url": f"/api/backups/download/{backup_filename}",
    }


def create_screenshots_archive_backup() -> dict[str, Any]:
    ensure_storage_directories()
    screenshots_directory = get_screenshots_directory()
    backups_directory = get_backups_directory()

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    archive_filename = f"roulette_screenshots_backup_{timestamp}.zip"
    archive_file_path = backups_directory / archive_filename

    file_count = 0
    with zipfile.ZipFile(archive_file_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(screenshots_directory.iterdir()):
            if file_path.is_file():
                archive.write(file_path, arcname=file_path.name)
                file_count += 1

    return {
        "filename": archive_filename,
        "backup_type": "screenshots",
        "file_count": file_count,
        "size_bytes": archive_file_path.stat().st_size,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "download_url": f"/api/backups/download/{archive_filename}",
    }


def list_backup_files() -> list[dict[str, Any]]:
    ensure_storage_directories()
    backups_directory = get_backups_directory()
    entries: list[dict[str, Any]] = []

    for file_path in sorted(backups_directory.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if not file_path.is_file():
            continue
        stat_result = file_path.stat()
        backup_type = "database" if file_path.suffix == ".sqlite3" else "screenshots"
        entries.append(
            {
                "filename": file_path.name,
                "backup_type": backup_type,
                "size_bytes": stat_result.st_size,
                "created_at": datetime.fromtimestamp(stat_result.st_mtime, tz=timezone.utc).isoformat(),
                "download_url": f"/api/backups/download/{file_path.name}",
            }
        )
    return entries


def resolve_safe_backup_download_path(filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    backups_directory = get_backups_directory().resolve()
    candidate = (backups_directory / filename).resolve()
    if candidate.parent != backups_directory or not candidate.is_file():
        return None
    return candidate
