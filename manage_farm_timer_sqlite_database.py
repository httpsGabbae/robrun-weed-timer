from contextlib import contextmanager
import os
import sqlite3


ALLOWED_FARM_UPDATE_COLUMNS = {
    "channel_id",
    "farm_name",
    "farm_mode",
    "owner_user_id",
    "ping_role_id",
    "fan_count",
    "water_pump_count",
    "uv_lamp_count",
    "formula_mode",
    "custom_duration_minutes",
    "warning_five_minutes_enabled",
    "uncommon_bush_count",
    "epic_bush_count",
    "legendary_bush_count",
    "notoriety_bonus_percent",
    "is_timer_running",
    "timer_started_at_unix",
    "timer_ready_at_unix",
    "five_minute_warning_sent",
    "ready_alert_sent",
    "dashboard_channel_id",
    "dashboard_message_id",
    "total_harvest_count",
    "estimated_cumulative_earnings",
    "last_harvested_by_user_id",
    "last_harvested_by_name",
    "last_harvested_at_unix",
}


def resolve_database_file_path(explicit_database_path=None):
    if explicit_database_path:
        parent_folder = os.path.dirname(explicit_database_path)
        if parent_folder:
            os.makedirs(parent_folder, exist_ok=True)
        return explicit_database_path

    data_directory_path = os.getenv("DATA_DIR", "data").strip() or "data"
    os.makedirs(data_directory_path, exist_ok=True)
    return os.path.join(data_directory_path, "robrun_weed_farm_timers.sqlite3")


@contextmanager
def open_database_connection(database_file_path):
    database_connection = sqlite3.connect(database_file_path, timeout=10.0)
    database_connection.row_factory = sqlite3.Row
    database_connection.execute("PRAGMA foreign_keys = ON")
    database_connection.execute("PRAGMA busy_timeout = 5000")
    try:
        with database_connection:
            yield database_connection
    finally:
        database_connection.close()


def initialize_farm_database(database_file_path):
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute("PRAGMA journal_mode = WAL")
        database_connection.execute("PRAGMA synchronous = NORMAL")
        database_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS weed_farms (
                farm_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                farm_name TEXT NOT NULL COLLATE NOCASE,
                farm_mode TEXT NOT NULL DEFAULT 'personal',
                owner_user_id INTEGER NOT NULL,
                ping_role_id INTEGER,
                fan_count INTEGER NOT NULL DEFAULT 0,
                water_pump_count INTEGER NOT NULL DEFAULT 0,
                uv_lamp_count INTEGER NOT NULL DEFAULT 0,
                formula_mode TEXT NOT NULL DEFAULT 'time_reduction',
                custom_duration_minutes REAL,
                warning_five_minutes_enabled INTEGER NOT NULL DEFAULT 1,
                uncommon_bush_count INTEGER NOT NULL DEFAULT 0,
                epic_bush_count INTEGER NOT NULL DEFAULT 0,
                legendary_bush_count INTEGER NOT NULL DEFAULT 0,
                notoriety_bonus_percent REAL NOT NULL DEFAULT 0,
                is_timer_running INTEGER NOT NULL DEFAULT 0,
                timer_started_at_unix INTEGER,
                timer_ready_at_unix INTEGER,
                five_minute_warning_sent INTEGER NOT NULL DEFAULT 0,
                ready_alert_sent INTEGER NOT NULL DEFAULT 0,
                dashboard_channel_id INTEGER,
                dashboard_message_id INTEGER,
                total_harvest_count INTEGER NOT NULL DEFAULT 0,
                estimated_cumulative_earnings INTEGER NOT NULL DEFAULT 0,
                last_harvested_by_user_id INTEGER,
                last_harvested_by_name TEXT,
                last_harvested_at_unix INTEGER,
                UNIQUE(guild_id, farm_name)
            )
            """
        )

        existing_columns = {
            column_info["name"]
            for column_info in database_connection.execute("PRAGMA table_info(weed_farms)").fetchall()
        }
        if "fan_count" not in existing_columns:
            database_connection.execute("ALTER TABLE weed_farms ADD COLUMN fan_count INTEGER NOT NULL DEFAULT 0")
            if "has_fan" in existing_columns:
                database_connection.execute("UPDATE weed_farms SET fan_count = has_fan")
        if "water_pump_count" not in existing_columns:
            database_connection.execute("ALTER TABLE weed_farms ADD COLUMN water_pump_count INTEGER NOT NULL DEFAULT 0")
            if "has_water_pump" in existing_columns:
                database_connection.execute("UPDATE weed_farms SET water_pump_count = has_water_pump")
        if "uv_lamp_count" not in existing_columns:
            database_connection.execute("ALTER TABLE weed_farms ADD COLUMN uv_lamp_count INTEGER NOT NULL DEFAULT 0")
            if "has_uv_lamp" in existing_columns:
                database_connection.execute("UPDATE weed_farms SET uv_lamp_count = has_uv_lamp")
        database_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS harvest_history_entries (
                entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                farm_id INTEGER NOT NULL,
                harvested_by_user_id INTEGER NOT NULL,
                harvested_by_name TEXT NOT NULL,
                harvested_at_unix INTEGER NOT NULL,
                estimated_payout INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (farm_id) REFERENCES weed_farms(farm_id) ON DELETE CASCADE
            )
            """
        )
        database_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS bot_error_logs (
                error_id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at_unix INTEGER NOT NULL,
                error_source TEXT NOT NULL,
                error_message TEXT NOT NULL
            )
            """
        )


def create_weed_farm(
    database_file_path,
    guild_id,
    channel_id,
    farm_name,
    farm_mode,
    owner_user_id,
    ping_role_id=None,
):
    cleaned_farm_name = farm_name.strip()
    with open_database_connection(database_file_path) as database_connection:
        insert_cursor = database_connection.execute(
            """
            INSERT INTO weed_farms (
                guild_id,
                channel_id,
                farm_name,
                farm_mode,
                owner_user_id,
                ping_role_id
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                guild_id,
                channel_id,
                cleaned_farm_name,
                farm_mode,
                owner_user_id,
                ping_role_id,
            ),
        )
        new_farm_id = insert_cursor.lastrowid

    return find_farm_by_id(database_file_path, new_farm_id)


def find_farm_by_id(database_file_path, farm_id):
    with open_database_connection(database_file_path) as database_connection:
        farm_row = database_connection.execute(
            "SELECT * FROM weed_farms WHERE farm_id = ?",
            (farm_id,),
        ).fetchone()
    return dict(farm_row) if farm_row is not None else None


def find_farm_by_name(database_file_path, guild_id, farm_name):
    cleaned_farm_name = farm_name.strip()
    with open_database_connection(database_file_path) as database_connection:
        farm_row = database_connection.execute(
            "SELECT * FROM weed_farms WHERE guild_id = ? AND farm_name = ?",
            (guild_id, cleaned_farm_name),
        ).fetchone()
    return dict(farm_row) if farm_row is not None else None


def list_farms_in_guild(database_file_path, guild_id):
    with open_database_connection(database_file_path) as database_connection:
        farm_rows = database_connection.execute(
            "SELECT * FROM weed_farms WHERE guild_id = ? ORDER BY farm_name ASC",
            (guild_id,),
        ).fetchall()
    return [dict(farm_row) for farm_row in farm_rows]


def list_running_farms(database_file_path):
    with open_database_connection(database_file_path) as database_connection:
        farm_rows = database_connection.execute(
            "SELECT * FROM weed_farms WHERE is_timer_running = 1 AND timer_ready_at_unix IS NOT NULL"
        ).fetchall()
    return [dict(farm_row) for farm_row in farm_rows]


def update_farm_fields(database_file_path, farm_id, updated_fields):
    if not updated_fields:
        return find_farm_by_id(database_file_path, farm_id)

    for column_name in updated_fields.keys():
        if column_name not in ALLOWED_FARM_UPDATE_COLUMNS:
            raise ValueError(f"Column '{column_name}' is not allowed to be updated.")

    assignment_clauses = [f"{column_name} = ?" for column_name in updated_fields.keys()]
    parameter_values = list(updated_fields.values())
    parameter_values.append(farm_id)

    update_sql = f"UPDATE weed_farms SET {', '.join(assignment_clauses)} WHERE farm_id = ?"
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(update_sql, parameter_values)

    return find_farm_by_id(database_file_path, farm_id)


def record_farm_harvest_and_restart(
    database_file_path,
    farm_id,
    harvested_by_user_id,
    harvested_by_name,
    current_unix_time,
    next_ready_unix_time,
    estimated_payout,
):
    remaining_seconds = next_ready_unix_time - current_unix_time
    skip_five_minute_warning = 1 if remaining_seconds <= 300 else 0

    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(
            """
            INSERT INTO harvest_history_entries (
                farm_id,
                harvested_by_user_id,
                harvested_by_name,
                harvested_at_unix,
                estimated_payout
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                farm_id,
                harvested_by_user_id,
                harvested_by_name,
                current_unix_time,
                estimated_payout,
            ),
        )
        database_connection.execute(
            """
            UPDATE weed_farms
            SET
                is_timer_running = 1,
                timer_started_at_unix = ?,
                timer_ready_at_unix = ?,
                five_minute_warning_sent = ?,
                ready_alert_sent = 0,
                total_harvest_count = total_harvest_count + 1,
                estimated_cumulative_earnings = estimated_cumulative_earnings + ?,
                last_harvested_by_user_id = ?,
                last_harvested_by_name = ?,
                last_harvested_at_unix = ?
            WHERE farm_id = ?
            """,
            (
                current_unix_time,
                next_ready_unix_time,
                skip_five_minute_warning,
                estimated_payout,
                harvested_by_user_id,
                harvested_by_name,
                current_unix_time,
                farm_id,
            ),
        )

    return find_farm_by_id(database_file_path, farm_id)


def list_recent_harvest_entries(database_file_path, farm_id, entry_limit=5):
    with open_database_connection(database_file_path) as database_connection:
        history_rows = database_connection.execute(
            """
            SELECT *
            FROM harvest_history_entries
            WHERE farm_id = ?
            ORDER BY harvested_at_unix DESC, entry_id DESC
            LIMIT ?
            """,
            (farm_id, entry_limit),
        ).fetchall()
    return [dict(history_row) for history_row in history_rows]


def reset_farm_stats_for_wipe(database_file_path, farm_id):
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(
            "DELETE FROM harvest_history_entries WHERE farm_id = ?",
            (farm_id,),
        )
        database_connection.execute(
            """
            UPDATE weed_farms
            SET
                is_timer_running = 0,
                timer_started_at_unix = NULL,
                timer_ready_at_unix = NULL,
                five_minute_warning_sent = 0,
                ready_alert_sent = 0,
                total_harvest_count = 0,
                estimated_cumulative_earnings = 0,
                last_harvested_by_user_id = NULL,
                last_harvested_by_name = NULL,
                last_harvested_at_unix = NULL
            WHERE farm_id = ?
            """,
            (farm_id,),
        )

    return find_farm_by_id(database_file_path, farm_id)


def delete_weed_farm(database_file_path, farm_id):
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(
            "DELETE FROM weed_farms WHERE farm_id = ?",
            (farm_id,),
        )


def record_bot_error_log(
    database_file_path,
    error_source,
    error_message,
    occurred_at_unix,
    max_stored_entries=50,
):
    trimmed_source = str(error_source)[:80]
    trimmed_message = str(error_message)[:800]
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(
            """
            INSERT INTO bot_error_logs (occurred_at_unix, error_source, error_message)
            VALUES (?, ?, ?)
            """,
            (int(occurred_at_unix), trimmed_source, trimmed_message),
        )
        database_connection.execute(
            """
            DELETE FROM bot_error_logs
            WHERE error_id NOT IN (
                SELECT error_id
                FROM bot_error_logs
                ORDER BY error_id DESC
                LIMIT ?
            )
            """,
            (max_stored_entries,),
        )


def list_recent_bot_error_logs(database_file_path, entry_limit=10):
    with open_database_connection(database_file_path) as database_connection:
        error_rows = database_connection.execute(
            """
            SELECT *
            FROM bot_error_logs
            ORDER BY error_id DESC
            LIMIT ?
            """,
            (entry_limit,),
        ).fetchall()
    return [dict(error_row) for error_row in error_rows]


def clear_bot_error_logs(database_file_path):
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute("DELETE FROM bot_error_logs")
