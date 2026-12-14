import asyncio
import os
import sqlite3
import tempfile

from build_farm_dashboard_and_buttons import (
    CustomCycleMinutesModal,
    ProfitSetupModal,
    SyncRemainingTimeModal,
    build_error_logs_embed,
    build_farm_help_embed,
    parse_minutes_input,
)
from calculate_grow_cycle_and_profit_estimates import (
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    format_duration_text,
)
from manage_farm_timer_sqlite_database import (
    clear_bot_error_logs,
    create_weed_farm,
    delete_weed_farm,
    find_farm_by_name,
    initialize_farm_database,
    list_recent_bot_error_logs,
    list_recent_harvest_entries,
    list_running_farms,
    record_bot_error_log,
    record_farm_harvest_and_restart,
    reset_farm_stats_for_wipe,
    update_farm_fields,
)


def verify_grow_cycle_math():
    assert calculate_grow_cycle_seconds(0, 0, 0, FORMULA_TIME_REDUCTION, None) == 3600
    assert calculate_grow_cycle_seconds(1, 0, 0, FORMULA_TIME_REDUCTION, None) == 3168
    assert calculate_grow_cycle_seconds(0, 1, 0, FORMULA_TIME_REDUCTION, None) == 3096
    assert calculate_grow_cycle_seconds(0, 0, 1, FORMULA_TIME_REDUCTION, None) == 2736
    assert calculate_grow_cycle_seconds(1, 1, 0, FORMULA_TIME_REDUCTION, None) == 2664
    assert calculate_grow_cycle_seconds(1, 0, 1, FORMULA_TIME_REDUCTION, None) == 2304
    assert calculate_grow_cycle_seconds(0, 1, 1, FORMULA_TIME_REDUCTION, None) == 2232
    assert calculate_grow_cycle_seconds(1, 1, 1, FORMULA_TIME_REDUCTION, None) == 1800

    # Up to 3 of each booster per table (3 fans = +36%, 3 pumps = +42%, 3 UVs = +72%)
    assert calculate_grow_cycle_seconds(3, 0, 0, FORMULA_TIME_REDUCTION, None) == 2304
    assert calculate_grow_cycle_seconds(0, 0, 3, FORMULA_TIME_REDUCTION, None) == 1008
    assert calculate_grow_cycle_seconds(3, 3, 3, FORMULA_SPEED_MULTIPLIER, None) == 1440
    # Over-max counts clamp safely to 3
    assert calculate_grow_cycle_seconds(9, 9, 9, FORMULA_SPEED_MULTIPLIER, None) == 1440

    assert calculate_grow_cycle_seconds(1, 1, 1, FORMULA_SPEED_MULTIPLIER, None) == 2400
    assert calculate_grow_cycle_seconds(0, 0, 0, FORMULA_SPEED_MULTIPLIER, 27.5) == 1650

    assert format_duration_text(3600) == "1h 0m"
    assert format_duration_text(3168) == "52m 48s"
    assert format_duration_text(1800) == "30m"

    assert abs(parse_minutes_input("14:30") - 14.5) < 0.0001
    assert abs(parse_minutes_input("30") - 30.0) < 0.0001
    for invalid_duration in ("0:00", "0", "-5", "nan", "inf"):
        try:
            parse_minutes_input(invalid_duration)
            raise AssertionError(f"Expected ValueError for '{invalid_duration}'")
        except ValueError:
            pass


def verify_profit_math():
    estimate = calculate_farm_profit_estimates(
        uncommon_bush_count=2,
        epic_bush_count=4,
        legendary_bush_count=6,
        notoriety_bonus_percent=0,
        cycle_duration_seconds=1800,
    )
    # 1-bag total = (2*4000) + (4*6000) + (6*8000) = 8000 + 24000 + 48000 = 80,000
    assert estimate["total_bush_count"] == 12
    assert estimate["minimum_harvest_dollars"] == 160000
    assert estimate["average_harvest_dollars"] == 240000
    assert estimate["maximum_harvest_dollars"] == 320000
    assert estimate["average_hourly_dollars"] == 480000


def verify_sqlite_persistence():
    with tempfile.TemporaryDirectory() as temp_folder:
        test_database_path = os.path.join(temp_folder, "test_robrun_timers.sqlite3")
        initialize_farm_database(test_database_path)

        created_farm = create_weed_farm(
            database_file_path=test_database_path,
            guild_id=1001,
            channel_id=2002,
            farm_name="Crew Base",
            farm_mode="crew",
            owner_user_id=3003,
            ping_role_id=4004,
        )
        assert created_farm["farm_name"] == "Crew Base"

        lookup_case_insensitive = find_farm_by_name(test_database_path, 1001, "crew base")
        assert lookup_case_insensitive is not None
        assert lookup_case_insensitive["farm_id"] == created_farm["farm_id"]

        updated_farm = update_farm_fields(
            test_database_path,
            created_farm["farm_id"],
            {"fan_count": 3, "water_pump_count": 2, "uv_lamp_count": 3},
        )
        assert updated_farm["fan_count"] == 3
        assert updated_farm["water_pump_count"] == 2
        assert updated_farm["uv_lamp_count"] == 3

        harvested_farm = record_farm_harvest_and_restart(
            database_file_path=test_database_path,
            farm_id=created_farm["farm_id"],
            harvested_by_user_id=5005,
            harvested_by_name="SquadMate",
            current_unix_time=10000,
            next_ready_unix_time=11800,
            estimated_payout=240000,
        )
        assert harvested_farm["is_timer_running"] == 1
        assert harvested_farm["total_harvest_count"] == 1
        assert harvested_farm["estimated_cumulative_earnings"] == 240000
        assert harvested_farm["last_harvested_by_name"] == "SquadMate"
        assert len(list_running_farms(test_database_path)) == 1
        assert len(list_recent_harvest_entries(test_database_path, created_farm["farm_id"])) == 1

        wiped_farm = reset_farm_stats_for_wipe(test_database_path, created_farm["farm_id"])
        assert wiped_farm["total_harvest_count"] == 0
        assert wiped_farm["is_timer_running"] == 0
        assert wiped_farm["uv_lamp_count"] == 3
        assert len(list_recent_harvest_entries(test_database_path, created_farm["farm_id"])) == 0

        delete_weed_farm(test_database_path, created_farm["farm_id"])
        assert find_farm_by_name(test_database_path, 1001, "Crew Base") is None

        record_bot_error_log(test_database_path, "button:test", "ValueError: sample failure", 12345)
        stored_errors = list_recent_bot_error_logs(test_database_path)
        assert len(stored_errors) == 1
        assert stored_errors[0]["error_source"] == "button:test"
        error_embed = build_error_logs_embed(stored_errors)
        assert len(error_embed.fields) == 1
        clear_bot_error_logs(test_database_path)
        assert list_recent_bot_error_logs(test_database_path) == []

    # Verify safe migration from older has_fan/has_water_pump/has_uv_lamp schema
    with tempfile.TemporaryDirectory() as legacy_folder:
        legacy_db_path = os.path.join(legacy_folder, "legacy.sqlite3")
        legacy_conn = sqlite3.connect(legacy_db_path)
        legacy_conn.execute(
            """
            CREATE TABLE weed_farms (
                farm_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                farm_name TEXT NOT NULL,
                farm_mode TEXT NOT NULL DEFAULT 'personal',
                owner_user_id INTEGER NOT NULL,
                has_fan INTEGER NOT NULL DEFAULT 0,
                has_water_pump INTEGER NOT NULL DEFAULT 0,
                has_uv_lamp INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        legacy_conn.execute(
            "INSERT INTO weed_farms (guild_id, channel_id, farm_name, owner_user_id, has_fan, has_water_pump, has_uv_lamp) VALUES (1, 2, 'Old Farm', 3, 1, 0, 1)"
        )
        legacy_conn.commit()
        legacy_conn.close()

        initialize_farm_database(legacy_db_path)
        migrated_farm = find_farm_by_name(legacy_db_path, 1, "Old Farm")
        assert migrated_farm["fan_count"] == 1
        assert migrated_farm["water_pump_count"] == 0
        assert migrated_farm["uv_lamp_count"] == 1


def verify_help_embed():
    help_embed = build_farm_help_embed()
    all_help_text = (help_embed.description or "") + "\n" + "\n".join(
        field.value for field in help_embed.fields
    )
    for field in help_embed.fields:
        assert len(field.value) <= 1024

    expected_commands = [
        "/farm-create",
        "/farm-dashboard",
        "/farm-start",
        "/farm-harvest",
        "/farm-stop",
        "/farm-sync",
        "/farm-stats",
        "/farm-wipe",
        "/farm-delete",
        "/farm-errors",
        "/farm-help",
    ]
    for command_text in expected_commands:
        assert command_text in all_help_text, f"Missing {command_text} from help embed"


def verify_discord_modal_limits():
    long_farm_name = "A" * 40
    sample_farm = {
        "farm_id": 1,
        "farm_name": long_farm_name,
        "uncommon_bush_count": 2,
        "epic_bush_count": 4,
        "legendary_bush_count": 6,
        "notoriety_bonus_percent": 15,
    }

    async def inspect_modals():
        async def noop_handler(*unused_args):
            return None

        modals_to_check = [
            SyncRemainingTimeModal(1, long_farm_name, noop_handler),
            CustomCycleMinutesModal(1, long_farm_name, 30, noop_handler),
            ProfitSetupModal(sample_farm, noop_handler),
        ]
        for modal in modals_to_check:
            assert len(modal.title) <= 45, f"Modal title too long: {modal.title}"
            for modal_item in modal.children:
                assert len(modal_item.label) <= 45, f"Input label too long ({len(modal_item.label)}): {modal_item.label}"

    asyncio.run(inspect_modals())


if __name__ == "__main__":
    verify_grow_cycle_math()
    verify_profit_math()
    verify_sqlite_persistence()
    verify_help_embed()
    verify_discord_modal_limits()
    print("All ROB RUN weed farm timer, profit, help, modal, and SQLite checks passed.")
