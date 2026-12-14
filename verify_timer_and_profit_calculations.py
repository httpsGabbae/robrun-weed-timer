import os
import tempfile

from build_farm_dashboard_and_buttons import build_farm_help_embed, parse_minutes_input
from calculate_grow_cycle_and_profit_estimates import (
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    format_duration_text,
)
from manage_farm_timer_sqlite_database import (
    create_weed_farm,
    delete_weed_farm,
    find_farm_by_name,
    initialize_farm_database,
    list_recent_harvest_entries,
    list_running_farms,
    record_farm_harvest_and_restart,
    reset_farm_stats_for_wipe,
    update_farm_fields,
)


def verify_grow_cycle_math():
    assert calculate_grow_cycle_seconds(False, False, False, FORMULA_TIME_REDUCTION, None) == 3600
    assert calculate_grow_cycle_seconds(True, False, False, FORMULA_TIME_REDUCTION, None) == 3168
    assert calculate_grow_cycle_seconds(False, True, False, FORMULA_TIME_REDUCTION, None) == 3096
    assert calculate_grow_cycle_seconds(False, False, True, FORMULA_TIME_REDUCTION, None) == 2736
    assert calculate_grow_cycle_seconds(True, True, False, FORMULA_TIME_REDUCTION, None) == 2664
    assert calculate_grow_cycle_seconds(True, False, True, FORMULA_TIME_REDUCTION, None) == 2304
    assert calculate_grow_cycle_seconds(False, True, True, FORMULA_TIME_REDUCTION, None) == 2232
    assert calculate_grow_cycle_seconds(True, True, True, FORMULA_TIME_REDUCTION, None) == 1800

    assert calculate_grow_cycle_seconds(True, True, True, FORMULA_SPEED_MULTIPLIER, None) == 2400
    assert calculate_grow_cycle_seconds(False, False, False, FORMULA_SPEED_MULTIPLIER, 27.5) == 1650

    assert format_duration_text(3600) == "1h 0m"
    assert format_duration_text(3168) == "52m 48s"
    assert format_duration_text(1800) == "30m"

    assert abs(parse_minutes_input("14:30") - 14.5) < 0.0001
    assert abs(parse_minutes_input("30") - 30.0) < 0.0001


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
            {"has_fan": 1, "has_water_pump": 1, "has_uv_lamp": 1},
        )
        assert updated_farm["has_uv_lamp"] == 1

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
        assert wiped_farm["has_uv_lamp"] == 1
        assert len(list_recent_harvest_entries(test_database_path, created_farm["farm_id"])) == 0

        delete_weed_farm(test_database_path, created_farm["farm_id"])
        assert find_farm_by_name(test_database_path, 1001, "Crew Base") is None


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
        "/farm-help",
    ]
    for command_text in expected_commands:
        assert command_text in all_help_text, f"Missing {command_text} from help embed"


if __name__ == "__main__":
    verify_grow_cycle_math()
    verify_profit_math()
    verify_sqlite_persistence()
    verify_help_embed()
    print("All ROB RUN weed farm timer, profit, help, and SQLite checks passed.")
