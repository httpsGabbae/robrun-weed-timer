from contextlib import contextmanager
import os
import sqlite3

from calculate_grow_cycle_and_profit_estimates import HARVEST_WARNING_SECONDS


MAX_TABLES_PER_FARM = 6

ALLOWED_FARM_UPDATE_COLUMNS = {
    "channel_id",
    "farm_name",
    "farm_mode",
    "owner_user_id",
    "ping_role_id",
    "formula_mode",
    "warning_five_minutes_enabled",
    "notoriety_bonus_percent",
    "dashboard_channel_id",
    "dashboard_message_id",
    "total_harvest_count",
    "estimated_cumulative_earnings",
    "last_harvested_by_user_id",
    "last_harvested_by_name",
    "last_harvested_at_unix",
}

ALLOWED_TABLE_UPDATE_COLUMNS = {
    "fan_count",
    "water_pump_count",
    "uv_lamp_count",
    "custom_duration_minutes",
    "uncommon_bush_count",
    "epic_bush_count",
    "legendary_bush_count",
    "is_timer_running",
    "timer_started_at_unix",
    "timer_ready_at_unix",
    "five_minute_warning_sent",
    "ready_alert_sent",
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
                formula_mode TEXT NOT NULL DEFAULT 'speed_multiplier',
                warning_five_minutes_enabled INTEGER NOT NULL DEFAULT 1,
                notoriety_bonus_percent REAL NOT NULL DEFAULT 0,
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

        database_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS grow_tables (
                table_id INTEGER PRIMARY KEY AUTOINCREMENT,
                farm_id INTEGER NOT NULL,
                table_number INTEGER NOT NULL,
                fan_count INTEGER NOT NULL DEFAULT 0,
                water_pump_count INTEGER NOT NULL DEFAULT 0,
                uv_lamp_count INTEGER NOT NULL DEFAULT 0,
                custom_duration_minutes REAL,
                uncommon_bush_count INTEGER NOT NULL DEFAULT 0,
                epic_bush_count INTEGER NOT NULL DEFAULT 0,
                legendary_bush_count INTEGER NOT NULL DEFAULT 0,
                is_timer_running INTEGER NOT NULL DEFAULT 0,
                timer_started_at_unix INTEGER,
                timer_ready_at_unix INTEGER,
                five_minute_warning_sent INTEGER NOT NULL DEFAULT 0,
                ready_alert_sent INTEGER NOT NULL DEFAULT 0,
                total_harvest_count INTEGER NOT NULL DEFAULT 0,
                estimated_cumulative_earnings INTEGER NOT NULL DEFAULT 0,
                last_harvested_by_user_id INTEGER,
                last_harvested_by_name TEXT,
                last_harvested_at_unix INTEGER,
                FOREIGN KEY (farm_id) REFERENCES weed_farms(farm_id) ON DELETE CASCADE,
                UNIQUE(farm_id, table_number)
            )
            """
        )

        database_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS harvest_history_entries (
                entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                farm_id INTEGER NOT NULL,
                table_number INTEGER NOT NULL DEFAULT 1,
                harvested_by_user_id INTEGER NOT NULL,
                harvested_by_name TEXT NOT NULL,
                harvested_at_unix INTEGER NOT NULL,
                estimated_payout INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (farm_id) REFERENCES weed_farms(farm_id) ON DELETE CASCADE
            )
            """
        )

        history_columns = {
            column_info["name"]
            for column_info in database_connection.execute("PRAGMA table_info(harvest_history_entries)").fetchall()
        }
        if "table_number" not in history_columns:
            database_connection.execute(
                "ALTER TABLE harvest_history_entries ADD COLUMN table_number INTEGER NOT NULL DEFAULT 1"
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

        # Migrate any existing whole-room farms into Table 1 so zero data is lost on upgrade
        farm_columns = {
            column_info["name"]
            for column_info in database_connection.execute("PRAGMA table_info(weed_farms)").fetchall()
        }
        existing_farms = database_connection.execute("SELECT * FROM weed_farms").fetchall()
        for legacy_farm in existing_farms:
            legacy_dict = dict(legacy_farm)
            existing_table_count = database_connection.execute(
                "SELECT COUNT(*) FROM grow_tables WHERE farm_id = ?",
                (legacy_dict["farm_id"],),
            ).fetchone()[0]
            if existing_table_count > 0:
                continue

            migrated_fans = legacy_dict.get("fan_count", legacy_dict.get("has_fan", 0)) if (
                "fan_count" in farm_columns or "has_fan" in farm_columns
            ) else 0
            migrated_pumps = legacy_dict.get("water_pump_count", legacy_dict.get("has_water_pump", 0)) if (
                "water_pump_count" in farm_columns or "has_water_pump" in farm_columns
            ) else 0
            migrated_uvs = legacy_dict.get("uv_lamp_count", legacy_dict.get("has_uv_lamp", 0)) if (
                "uv_lamp_count" in farm_columns or "has_uv_lamp" in farm_columns
            ) else 0

            database_connection.execute(
                """
                INSERT INTO grow_tables (
                    farm_id,
                    table_number,
                    fan_count,
                    water_pump_count,
                    uv_lamp_count,
                    custom_duration_minutes,
                    uncommon_bush_count,
                    epic_bush_count,
                    legendary_bush_count,
                    is_timer_running,
                    timer_started_at_unix,
                    timer_ready_at_unix,
                    five_minute_warning_sent,
                    ready_alert_sent,
                    total_harvest_count,
                    estimated_cumulative_earnings,
                    last_harvested_by_user_id,
                    last_harvested_by_name,
                    last_harvested_at_unix
                )
                VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    legacy_dict["farm_id"],
                    int(migrated_fans or 0),
                    int(migrated_pumps or 0),
                    int(migrated_uvs or 0),
                    legacy_dict.get("custom_duration_minutes"),
                    int(legacy_dict.get("uncommon_bush_count", 0) or 0),
                    int(legacy_dict.get("epic_bush_count", 0) or 0),
                    int(legacy_dict.get("legendary_bush_count", 0) or 0),
                    int(legacy_dict.get("is_timer_running", 0) or 0),
                    legacy_dict.get("timer_started_at_unix"),
                    legacy_dict.get("timer_ready_at_unix"),
                    int(legacy_dict.get("five_minute_warning_sent", 0) or 0),
                    int(legacy_dict.get("ready_alert_sent", 0) or 0),
                    int(legacy_dict.get("total_harvest_count", 0) or 0),
                    int(legacy_dict.get("estimated_cumulative_earnings", 0) or 0),
                    legacy_dict.get("last_harvested_by_user_id"),
                    legacy_dict.get("last_harvested_by_name"),
                    legacy_dict.get("last_harvested_at_unix"),
                ),
            )


def create_weed_farm(
    database_file_path,
    guild_id,
    channel_id,
    farm_name,
    farm_mode,
    owner_user_id,
    ping_role_id=None,
    initial_table_count=1,
):
    cleaned_farm_name = farm_name.strip()
    safe_table_count = max(1, min(MAX_TABLES_PER_FARM, int(initial_table_count)))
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
        for table_number in range(1, safe_table_count + 1):
            database_connection.execute(
                "INSERT INTO grow_tables (farm_id, table_number) VALUES (?, ?)",
                (new_farm_id, table_number),
            )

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


def update_farm_fields(database_file_path, farm_id, updated_fields):
    if not updated_fields:
        return find_farm_by_id(database_file_path, farm_id)

    for column_name in updated_fields.keys():
        if column_name not in ALLOWED_FARM_UPDATE_COLUMNS:
            raise ValueError(f"Column '{column_name}' is not allowed to be updated on weed_farms.")

    assignment_clauses = [f"{column_name} = ?" for column_name in updated_fields.keys()]
    parameter_values = list(updated_fields.values())
    parameter_values.append(farm_id)

    update_sql = f"UPDATE weed_farms SET {', '.join(assignment_clauses)} WHERE farm_id = ?"
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(update_sql, parameter_values)

    return find_farm_by_id(database_file_path, farm_id)


def list_tables_for_farm(database_file_path, farm_id):
    with open_database_connection(database_file_path) as database_connection:
        table_rows = database_connection.execute(
            "SELECT * FROM grow_tables WHERE farm_id = ? ORDER BY table_number ASC",
            (farm_id,),
        ).fetchall()
    return [dict(table_row) for table_row in table_rows]


def find_table_by_id(database_file_path, table_id):
    with open_database_connection(database_file_path) as database_connection:
        table_row = database_connection.execute(
            "SELECT * FROM grow_tables WHERE table_id = ?",
            (table_id,),
        ).fetchone()
    return dict(table_row) if table_row is not None else None


def find_table_by_number(database_file_path, farm_id, table_number):
    with open_database_connection(database_file_path) as database_connection:
        table_row = database_connection.execute(
            "SELECT * FROM grow_tables WHERE farm_id = ? AND table_number = ?",
            (farm_id, int(table_number)),
        ).fetchone()
    return dict(table_row) if table_row is not None else None


def add_grow_table_to_farm(database_file_path, farm_id):
    existing_tables = list_tables_for_farm(database_file_path, farm_id)
    if len(existing_tables) >= MAX_TABLES_PER_FARM:
        return None

    used_numbers = {table["table_number"] for table in existing_tables}
    next_number = next(
        candidate for candidate in range(1, MAX_TABLES_PER_FARM + 1) if candidate not in used_numbers
    )

    with open_database_connection(database_file_path) as database_connection:
        insert_cursor = database_connection.execute(
            "INSERT INTO grow_tables (farm_id, table_number) VALUES (?, ?)",
            (farm_id, next_number),
        )
        new_table_id = insert_cursor.lastrowid

    return find_table_by_id(database_file_path, new_table_id)


def delete_grow_table(database_file_path, farm_id, table_id):
    existing_tables = list_tables_for_farm(database_file_path, farm_id)
    if len(existing_tables) <= 1:
        return False

    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(
            "DELETE FROM grow_tables WHERE table_id = ? AND farm_id = ?",
            (table_id, farm_id),
        )
    return True


def update_table_fields(database_file_path, table_id, updated_fields):
    if not updated_fields:
        return find_table_by_id(database_file_path, table_id)

    for column_name in updated_fields.keys():
        if column_name not in ALLOWED_TABLE_UPDATE_COLUMNS:
            raise ValueError(f"Column '{column_name}' is not allowed to be updated on grow_tables.")

    assignment_clauses = [f"{column_name} = ?" for column_name in updated_fields.keys()]
    parameter_values = list(updated_fields.values())
    parameter_values.append(table_id)

    update_sql = f"UPDATE grow_tables SET {', '.join(assignment_clauses)} WHERE table_id = ?"
    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(update_sql, parameter_values)

    return find_table_by_id(database_file_path, table_id)


def list_running_tables_with_farms(database_file_path):
    with open_database_connection(database_file_path) as database_connection:
        joined_rows = database_connection.execute(
            """
            SELECT
                grow_tables.*,
                weed_farms.guild_id,
                weed_farms.channel_id,
                weed_farms.farm_name,
                weed_farms.farm_mode,
                weed_farms.owner_user_id,
                weed_farms.ping_role_id,
                weed_farms.formula_mode,
                weed_farms.warning_five_minutes_enabled,
                weed_farms.notoriety_bonus_percent,
                weed_farms.dashboard_channel_id,
                weed_farms.dashboard_message_id
            FROM grow_tables
            INNER JOIN weed_farms ON grow_tables.farm_id = weed_farms.farm_id
            WHERE grow_tables.is_timer_running = 1
              AND grow_tables.timer_ready_at_unix IS NOT NULL
            ORDER BY grow_tables.timer_ready_at_unix ASC
            """
        ).fetchall()
    return [dict(joined_row) for joined_row in joined_rows]


def record_table_harvest_and_restart(
    database_file_path,
    farm_id,
    table_id,
    table_number,
    harvested_by_user_id,
    harvested_by_name,
    current_unix_time,
    next_ready_unix_time,
    estimated_payout,
):
    remaining_seconds = next_ready_unix_time - current_unix_time
    skip_harvest_warning = 1 if remaining_seconds <= HARVEST_WARNING_SECONDS else 0

    with open_database_connection(database_file_path) as database_connection:
        database_connection.execute(
            """
            INSERT INTO harvest_history_entries (
                farm_id,
                table_number,
                harvested_by_user_id,
                harvested_by_name,
                harvested_at_unix,
                estimated_payout
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                farm_id,
                table_number,
                harvested_by_user_id,
                harvested_by_name,
                current_unix_time,
                estimated_payout,
            ),
        )
        database_connection.execute(
            """
            UPDATE grow_tables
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
            WHERE table_id = ?
            """,
            (
                current_unix_time,
                next_ready_unix_time,
                skip_harvest_warning,
                estimated_payout,
                harvested_by_user_id,
                harvested_by_name,
                current_unix_time,
                table_id,
            ),
        )
        database_connection.execute(
            """
            UPDATE weed_farms
            SET
                total_harvest_count = total_harvest_count + 1,
                estimated_cumulative_earnings = estimated_cumulative_earnings + ?,
                last_harvested_by_user_id = ?,
                last_harvested_by_name = ?,
                last_harvested_at_unix = ?
            WHERE farm_id = ?
            """,
            (
                estimated_payout,
                harvested_by_user_id,
                harvested_by_name,
                current_unix_time,
                farm_id,
            ),
        )

    return find_table_by_id(database_file_path, table_id)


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
            UPDATE grow_tables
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
        database_connection.execute(
            """
            UPDATE weed_farms
            SET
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
