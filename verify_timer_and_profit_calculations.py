import asyncio
import os
import sqlite3
import tempfile
import time
from types import SimpleNamespace

from aiohttp import ClientSession, web
import discord
from discord import app_commands

from build_farm_dashboard_and_buttons import (
    CustomTableCycleMinutesModal,
    RoomNotorietyModal,
    SyncTableRemainingTimeModal,
    TableBushesSetupModal,
    build_error_logs_embed,
    build_farm_dashboard_buttons,
    build_farm_dashboard_embed,
    build_farm_help_embed,
    build_room_ready_ping_buttons,
    build_table_control_buttons,
    build_table_control_embed,
    build_test_alarm_buttons,
    build_wipe_confirmation_buttons,
    parse_minutes_input,
)
from calculate_grow_cycle_and_profit_estimates import (
    FIVE_MINUTE_WARNING_SECONDS,
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    HARVEST_WARNING_SECONDS,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    format_duration_text,
)
from manage_farm_timer_sqlite_database import (
    add_grow_table_to_farm,
    clear_bot_error_logs,
    create_weed_farm,
    delete_grow_table,
    delete_weed_farm,
    find_farm_by_id,
    find_farm_by_name,
    initialize_farm_database,
    list_recent_bot_error_logs,
    list_recent_harvest_entries,
    list_running_tables_with_farms,
    list_tables_for_farm,
    record_bot_error_log,
    record_table_harvest_and_restart,
    reset_farm_stats_for_wipe,
    update_table_fields,
)
from run_robrun_weed_farm_discord_bot import (
    slash_command_tree,
    sync_slash_commands_on_startup,
)
from serve_web_sync_api_for_railway import build_web_sync_aiohttp_app


def verify_grow_cycle_math():
    assert HARVEST_WARNING_SECONDS == 60
    assert FIVE_MINUTE_WARNING_SECONDS == 60
    assert calculate_grow_cycle_seconds(0, 0, 0, FORMULA_TIME_REDUCTION, None) == 3600
    assert calculate_grow_cycle_seconds(1, 0, 0, FORMULA_TIME_REDUCTION, None) == 3168
    assert calculate_grow_cycle_seconds(0, 1, 0, FORMULA_TIME_REDUCTION, None) == 3096
    assert calculate_grow_cycle_seconds(0, 0, 1, FORMULA_TIME_REDUCTION, None) == 2736
    assert calculate_grow_cycle_seconds(1, 1, 0, FORMULA_TIME_REDUCTION, None) == 2664
    assert calculate_grow_cycle_seconds(1, 0, 1, FORMULA_TIME_REDUCTION, None) == 2304
    assert calculate_grow_cycle_seconds(0, 1, 1, FORMULA_TIME_REDUCTION, None) == 2232
    assert calculate_grow_cycle_seconds(1, 1, 1, FORMULA_TIME_REDUCTION, None) == 1800

    # Strictly 1 max each (Fan +12%, Pump +14%, UV +24% -> max +50% = 30m Reduction / 40m Speed)
    assert calculate_grow_cycle_seconds(3, 0, 0, FORMULA_TIME_REDUCTION, None) == 3168
    assert calculate_grow_cycle_seconds(0, 0, 3, FORMULA_TIME_REDUCTION, None) == 2736
    assert calculate_grow_cycle_seconds(3, 3, 3, FORMULA_TIME_REDUCTION, None) == 1800
    assert calculate_grow_cycle_seconds(3, 3, 3, FORMULA_SPEED_MULTIPLIER, None) == 2400
    assert calculate_grow_cycle_seconds(9, 9, 9, FORMULA_SPEED_MULTIPLIER, None) == 2400

    assert calculate_grow_cycle_seconds(1, 1, 1, FORMULA_SPEED_MULTIPLIER, None) == 2400
    assert calculate_grow_cycle_seconds(0, 0, 0, FORMULA_SPEED_MULTIPLIER, 27.5) == 1650

    assert format_duration_text(3600) == "1h 0m"
    assert format_duration_text(2736) == "45m 36s"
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
    # Table 1: 6 Green (Uncommon) bushes with only 1 UV Lamp (45m 36s = 2736s)
    green_uv_table = calculate_farm_profit_estimates(
        uncommon_bush_count=6,
        epic_bush_count=0,
        legendary_bush_count=0,
        notoriety_bonus_percent=0,
        cycle_duration_seconds=2736,
    )
    assert green_uv_table["total_bush_count"] == 6
    assert green_uv_table["minimum_harvest_dollars"] == 48000
    assert green_uv_table["average_harvest_dollars"] == 72000
    assert green_uv_table["maximum_harvest_dollars"] == 96000
    assert green_uv_table["average_hourly_dollars"] == round(72000 * (3600 / 2736))

    # Table 2: 6 Gold (Legendary) bushes maxed (30m = 1800s)
    gold_max_table = calculate_farm_profit_estimates(
        uncommon_bush_count=0,
        epic_bush_count=0,
        legendary_bush_count=6,
        notoriety_bonus_percent=0,
        cycle_duration_seconds=1800,
    )
    assert gold_max_table["average_harvest_dollars"] == 144000
    assert gold_max_table["average_hourly_dollars"] == 288000


def verify_sqlite_per_table_persistence_and_migration():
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
            initial_table_count=2,
        )
        tables = list_tables_for_farm(test_database_path, created_farm["farm_id"])
        assert len(tables) == 2

        # Configure Table 1: Green plants + UV only; Table 2: Gold plants + 1/1/1 boosters
        table_one = update_table_fields(
            test_database_path,
            tables[0]["table_id"],
            {"uv_lamp_count": 1, "uncommon_bush_count": 6},
        )
        table_two = update_table_fields(
            test_database_path,
            tables[1]["table_id"],
            {"fan_count": 1, "water_pump_count": 1, "uv_lamp_count": 1, "legendary_bush_count": 6},
        )
        assert table_one["uv_lamp_count"] == 1 and table_one["fan_count"] == 0
        assert table_two["legendary_bush_count"] == 6

        # Harvest Table 1 independently
        record_table_harvest_and_restart(
            database_file_path=test_database_path,
            farm_id=created_farm["farm_id"],
            table_id=table_one["table_id"],
            table_number=1,
            harvested_by_user_id=5005,
            harvested_by_name="SquadMate",
            current_unix_time=10000,
            next_ready_unix_time=12736,
            estimated_payout=72000,
        )
        running_tables = list_running_tables_with_farms(test_database_path)
        assert len(running_tables) == 1
        assert running_tables[0]["table_number"] == 1

        refreshed_farm = find_farm_by_id(test_database_path, created_farm["farm_id"])
        assert refreshed_farm["total_harvest_count"] == 1
        assert refreshed_farm["estimated_cumulative_earnings"] == 72000

        # Add up to 6 tables max, then verify 7th is rejected
        for _ in range(4):
            assert add_grow_table_to_farm(test_database_path, created_farm["farm_id"]) is not None
        assert add_grow_table_to_farm(test_database_path, created_farm["farm_id"]) is None

        all_six_tables = list_tables_for_farm(test_database_path, created_farm["farm_id"])
        assert len(all_six_tables) == 6
        assert delete_grow_table(test_database_path, created_farm["farm_id"], all_six_tables[-1]["table_id"]) is True
        assert len(list_tables_for_farm(test_database_path, created_farm["farm_id"])) == 5

        # Wipe reset stops all tables and clears stats while keeping tables, boosters, and bushes
        reset_farm_stats_for_wipe(test_database_path, created_farm["farm_id"])
        assert list_running_tables_with_farms(test_database_path) == []
        wiped_tables = list_tables_for_farm(test_database_path, created_farm["farm_id"])
        assert wiped_tables[0]["uv_lamp_count"] == 1
        assert wiped_tables[0]["uncommon_bush_count"] == 6

        # Verify error logs table
        record_bot_error_log(test_database_path, "component:test", "ValueError: sample failure", 12345)
        stored_errors = list_recent_bot_error_logs(test_database_path)
        assert len(stored_errors) == 1
        assert len(build_error_logs_embed(stored_errors).fields) == 1
        clear_bot_error_logs(test_database_path)
        assert list_recent_bot_error_logs(test_database_path) == []

        delete_weed_farm(test_database_path, created_farm["farm_id"])
        assert find_farm_by_name(test_database_path, 1001, "Crew Base") is None

    # Verify zero-data-loss migration from older whole-room weed_farms table into grow_tables Table 1
    with tempfile.TemporaryDirectory() as legacy_folder:
        legacy_db_path = os.path.join(legacy_folder, "legacy_whole_room.sqlite3")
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
                last_harvested_at_unix INTEGER
            )
            """
        )
        legacy_conn.execute(
            """
            INSERT INTO weed_farms (
                guild_id, channel_id, farm_name, owner_user_id,
                uv_lamp_count, uncommon_bush_count, is_timer_running, timer_ready_at_unix, total_harvest_count
            )
            VALUES (1, 2, 'Old Room', 3, 1, 6, 1, 99999, 4)
            """
        )
        legacy_conn.commit()
        legacy_conn.close()

        initialize_farm_database(legacy_db_path)
        migrated_farm = find_farm_by_name(legacy_db_path, 1, "Old Room")
        migrated_tables = list_tables_for_farm(legacy_db_path, migrated_farm["farm_id"])
        assert len(migrated_tables) == 1
        assert migrated_tables[0]["table_number"] == 1
        assert migrated_tables[0]["uv_lamp_count"] == 1
        assert migrated_tables[0]["uncommon_bush_count"] == 6
        assert migrated_tables[0]["is_timer_running"] == 1
        assert migrated_tables[0]["total_harvest_count"] == 4


def verify_help_embeds_views_and_modals():
    help_embed = build_farm_help_embed()
    all_help_text = (help_embed.description or "") + "\n" + "\n".join(
        field.value for field in help_embed.fields
    )
    for field in help_embed.fields:
        assert len(field.value) <= 1024

    for command_text in (
        "/farm-create",
        "/farm-assign",
        "/farm-dashboard",
        "/farm-start",
        "/farm-harvest",
        "/farm-stop",
        "/farm-sync",
        "/farm-stats",
        "/farm-wipe",
        "/farm-delete",
        "/farm-errors",
        "/test-alarm",
        "/farm-help",
    ):
        assert command_text in all_help_text, f"Missing {command_text} from help embed"

    long_farm_name = "A" * 40
    sample_farm = {
        "farm_id": 1,
        "farm_name": long_farm_name,
        "farm_mode": "crew",
        "owner_user_id": 1,
        "ping_role_id": 2,
        "formula_mode": FORMULA_TIME_REDUCTION,
        "warning_five_minutes_enabled": 1,
        "notoriety_bonus_percent": 10,
        "total_harvest_count": 2,
        "estimated_cumulative_earnings": 216000,
        "last_harvested_by_name": "Doru",
        "last_harvested_at_unix": 1000,
    }
    sample_tables = [
        {
            "table_id": 10,
            "farm_id": 1,
            "table_number": 1,
            "fan_count": 0,
            "water_pump_count": 0,
            "uv_lamp_count": 1,
            "custom_duration_minutes": None,
            "uncommon_bush_count": 6,
            "epic_bush_count": 0,
            "legendary_bush_count": 0,
            "is_timer_running": 1,
            "timer_started_at_unix": 1000,
            "timer_ready_at_unix": 3736,
            "total_harvest_count": 1,
            "estimated_cumulative_earnings": 72000,
        },
        {
            "table_id": 11,
            "farm_id": 1,
            "table_number": 2,
            "fan_count": 1,
            "water_pump_count": 1,
            "uv_lamp_count": 1,
            "custom_duration_minutes": None,
            "uncommon_bush_count": 0,
            "epic_bush_count": 0,
            "legendary_bush_count": 6,
            "is_timer_running": 1,
            "timer_started_at_unix": 1000,
            "timer_ready_at_unix": 2800,
            "total_harvest_count": 1,
            "estimated_cumulative_earnings": 144000,
        },
    ]

    room_embed = build_farm_dashboard_embed(sample_farm, sample_tables, [], current_unix_time=2000)
    assert all(len(field.value) <= 1024 for field in room_embed.fields)
    room_embed_text = "\n".join(field.value for field in room_embed.fields)
    assert "1-Min Harvest Warning" in room_embed_text
    assert "5-Min" not in room_embed_text
    table_embed = build_table_control_embed(sample_farm, sample_tables[0], current_unix_time=2000)
    assert "45m 36s" in table_embed.description

    async def inspect_discord_components():
        async def noop_handler(*unused_args):
            return None

        dashboard_view = build_farm_dashboard_buttons(sample_farm, sample_tables, current_unix_time=2000)
        button_labels = [getattr(item, "label", "") for item in dashboard_view.children]
        assert any("1m Warn:" in label for label in button_labels)
        assert not any("5m Warn:" in label for label in button_labels)
        build_table_control_buttons(sample_tables[0], len(sample_tables))
        build_room_ready_ping_buttons(1)
        build_test_alarm_buttons()
        build_wipe_confirmation_buttons(1)

        modals_to_check = [
            SyncTableRemainingTimeModal(10, 1, long_farm_name, noop_handler),
            CustomTableCycleMinutesModal(10, 1, long_farm_name, 30, noop_handler),
            TableBushesSetupModal(sample_tables[0], long_farm_name, noop_handler),
            RoomNotorietyModal(sample_farm, noop_handler),
        ]
        for modal in modals_to_check:
            assert len(modal.title) <= 45, f"Modal title too long ({len(modal.title)}): {modal.title}"
            for modal_item in modal.children:
                assert len(modal_item.label) <= 45, f"Input label too long ({len(modal_item.label)}): {modal_item.label}"

    asyncio.run(inspect_discord_components())


def verify_web_sync_api():
    async def run_api_checks():
        with tempfile.TemporaryDirectory() as temp_folder:
            db_path = os.path.join(temp_folder, "api_test.sqlite3")
            initialize_farm_database(db_path)
            farm = create_weed_farm(
                database_file_path=db_path,
                guild_id=1,
                channel_id=2,
                farm_name="Crew Base",
                farm_mode="crew",
                owner_user_id=3,
                initial_table_count=1,
            )

            def fake_discord_targets():
                return {
                    "channels": [
                        {"guildId": "1", "guildName": "Squad Server", "channelId": "222", "channelName": "weed-farm"},
                        {"guildId": "1", "guildName": "Squad Server", "channelId": "444", "channelName": "alex-farm"},
                    ],
                    "roles": [
                        {"guildId": "1", "roleId": "333", "roleName": "Farmers"}
                    ],
                    "members": [
                        {"guildId": "1", "userId": "777001", "displayName": "Alex", "username": "alex"},
                        {"guildId": "1", "userId": "777002", "displayName": "Mike", "username": "mike"},
                    ],
                    "membersIntentEnabled": True,
                }

            app = build_web_sync_aiohttp_app(db_path, list_discord_targets_callback=fake_discord_targets)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            bound_port = site._server.sockets[0].getsockname()[1]
            base_url = f"http://127.0.0.1:{bound_port}"

            previous_passcode = os.environ.get("WEB_SYNC_PASSCODE")
            previous_origin = os.environ.get("ALLOWED_WEB_ORIGIN")
            try:
                async with ClientSession() as session:
                    async with session.get(f"{base_url}/health") as resp:
                        assert resp.status == 200

                    # Fail closed when passcode is unset
                    os.environ.pop("WEB_SYNC_PASSCODE", None)
                    async with session.get(f"{base_url}/api/farms") as resp:
                        assert resp.status == 503

                    os.environ["WEB_SYNC_PASSCODE"] = "super-secret-squad-code"
                    os.environ["ALLOWED_WEB_ORIGIN"] = "https://wed-farm-timer-website.vercel.app"

                    # Reject wrong passcode
                    async with session.get(
                        f"{base_url}/api/farms",
                        headers={"Authorization": "Bearer wrong", "Origin": "https://evil.example.com"},
                    ) as resp:
                        assert resp.status == 401
                        assert "Access-Control-Allow-Origin" not in resp.headers

                    valid_headers = {
                        "Authorization": "Bearer super-secret-squad-code",
                        "Origin": "https://wed-farm-timer-website.vercel.app",
                    }
                    async with session.get(f"{base_url}/api/farms", headers=valid_headers) as resp:
                        assert resp.status == 200
                        assert resp.headers.get("Access-Control-Allow-Origin") == "https://wed-farm-timer-website.vercel.app"
                        data = await resp.json()
                        assert len(data["farms"]) == 1
                        assert data["farms"][0]["farmName"] == "Crew Base"

                    # Set boosters (clamped to 1 max) + bushes + sync timer + harvest
                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "set_table_boosters", "tableNumber": 1, "uvLampCount": 3},
                    ) as resp:
                        assert resp.status == 200
                        state = await resp.json()
                        assert state["tables"][0]["uvLampCount"] == 1

                    # Reject > 6 bushes on one table
                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "set_table_bushes", "tableNumber": 1, "uncommonBushCount": 7},
                    ) as resp:
                        assert resp.status == 400

                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "set_table_bushes", "tableNumber": 1, "uncommonBushCount": 6},
                    ) as resp:
                        assert resp.status == 200
                        state = await resp.json()
                        assert state["tables"][0]["uncommonBushCount"] == 6

                    # Verify 1-minute (60s) pre-harvest warning threshold:
                    # 120s remaining keeps warning armed (False), 60s remaining skips immediate warning (True).
                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "start_table", "tableNumber": 1, "remainingSeconds": 120},
                    ) as resp:
                        assert resp.status == 200
                        state = await resp.json()
                        assert state["tables"][0]["isTimerRunning"] is True
                        assert state["tables"][0]["fiveMinuteWarningSent"] is False

                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "start_table", "tableNumber": 1, "remainingSeconds": 60},
                    ) as resp:
                        assert resp.status == 200
                        state = await resp.json()
                        assert state["tables"][0]["isTimerRunning"] is True
                        assert state["tables"][0]["fiveMinuteWarningSent"] is True

                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "start_table", "tableNumber": 1, "remainingSeconds": 1350},
                    ) as resp:
                        assert resp.status == 200
                        state = await resp.json()
                        assert state["tables"][0]["isTimerRunning"] is True
                        assert state["tables"][0]["fiveMinuteWarningSent"] is False

                    async with session.post(
                        f"{base_url}/api/farms/{farm['farm_id']}/action",
                        headers=valid_headers,
                        json={"action": "harvest_table", "tableNumber": 1, "actorName": "WebPlayer"},
                    ) as resp:
                        assert resp.status == 200
                        state = await resp.json()
                        assert state["totalHarvestCount"] == 1
                        assert state["recentHarvests"][0]["harvestedByName"] == "WebPlayer"

                    # Create a new farm from website carrying over existing website tables/boosters/bushes
                    async with session.get(f"{base_url}/api/discord-targets", headers=valid_headers) as resp:
                        assert resp.status == 200
                        targets = await resp.json()
                        assert targets["channels"][0]["channelName"] == "weed-farm"
                        assert targets["membersIntentEnabled"] is True
                        assert targets["members"][0]["userId"] == "777001"

                    async with session.post(
                        f"{base_url}/api/farms",
                        headers=valid_headers,
                        json={
                            "farmName": "Alex Personal Room",
                            "channelId": "444",
                            "assignedUserId": "777001",
                            "formulaMode": "time_reduction",
                            "notorietyBonusPercent": 15,
                            "tables": [
                                {"uvLampCount": 1, "uncommonBushCount": 6},
                                {"fanCount": 1, "waterPumpCount": 1, "uvLampCount": 1, "legendaryBushCount": 6},
                            ],
                        },
                    ) as resp:
                        assert resp.status == 201
                        created_state = await resp.json()
                        assert created_state["farmName"] == "Alex Personal Room"
                        assert created_state["farmMode"] == "personal"
                        assert created_state["channelId"] == "444"
                        assert created_state["ownerUserId"] == "777001"
                        assert created_state["pingRoleId"] is None
                        assert len(created_state["tables"]) == 2
                        assert created_state["tables"][0]["uvLampCount"] == 1
                        assert created_state["tables"][0]["uncommonBushCount"] == 6
                        assert created_state["tables"][1]["legendaryBushCount"] == 6

                        # Reassign farm to Mike and move alerts to channel 222
                        web_farm_id = created_state["farmId"]
                        async with session.post(
                            f"{base_url}/api/farms/{web_farm_id}/action",
                            headers=valid_headers,
                            json={
                                "action": "set_notification_target",
                                "channelId": "222",
                                "assignedUserId": "777002",
                            },
                        ) as assign_resp:
                            assert assign_resp.status == 200
                            reassigned_state = await assign_resp.json()
                            assert reassigned_state["channelId"] == "222"
                            assert reassigned_state["ownerUserId"] == "777002"
                            assert reassigned_state["farmMode"] == "personal"

                        # Reject picking both person and role simultaneously
                        async with session.post(
                            f"{base_url}/api/farms/{web_farm_id}/action",
                            headers=valid_headers,
                            json={
                                "action": "set_notification_target",
                                "assignedUserId": "777002",
                                "pingRoleId": "333",
                            },
                        ) as conflict_resp:
                            assert conflict_resp.status == 400

                        # Stagger Table 1 (10s left) and Table 2 (20m left), then Harvest All early:
                        # both tables must restart together at the exact same timestamp so the next alert is unified.
                        async with session.post(
                            f"{base_url}/api/farms/{web_farm_id}/action",
                            headers=valid_headers,
                            json={"action": "start_table", "tableNumber": 1, "remainingSeconds": 10},
                        ) as start_one_resp:
                            assert start_one_resp.status == 200
                        async with session.post(
                            f"{base_url}/api/farms/{web_farm_id}/action",
                            headers=valid_headers,
                            json={"action": "start_table", "tableNumber": 2, "remainingSeconds": 1200},
                        ) as start_two_resp:
                            assert start_two_resp.status == 200

                        async with session.post(
                            f"{base_url}/api/farms/{web_farm_id}/action",
                            headers=valid_headers,
                            json={"action": "harvest_all", "actorName": "SyncTester"},
                        ) as harvest_all_resp:
                            assert harvest_all_resp.status == 200
                            synced_state = await harvest_all_resp.json()
                            assert synced_state["totalHarvestCount"] == 2
                            assert len(synced_state["tables"]) == 2
                            assert synced_state["tables"][0]["isTimerRunning"] is True
                            assert synced_state["tables"][1]["isTimerRunning"] is True
                            assert (
                                synced_state["tables"][0]["timerStartedAtMs"]
                                == synced_state["tables"][1]["timerStartedAtMs"]
                            )
                            assert synced_state["tables"][0]["readyAlertSent"] is False
                            assert synced_state["tables"][1]["readyAlertSent"] is False
            finally:
                if previous_passcode is None:
                    os.environ.pop("WEB_SYNC_PASSCODE", None)
                else:
                    os.environ["WEB_SYNC_PASSCODE"] = previous_passcode
                if previous_origin is None:
                    os.environ.pop("ALLOWED_WEB_ORIGIN", None)
                else:
                    os.environ["ALLOWED_WEB_ORIGIN"] = previous_origin
                await runner.cleanup()

    asyncio.run(run_api_checks())


def verify_nonblocking_coalesced_farm_refresh():
    async def run_coalescing_checks():
        with tempfile.TemporaryDirectory() as temp_folder:
            db_path = os.path.join(temp_folder, "coalesce_test.sqlite3")
            initialize_farm_database(db_path)
            farm = create_weed_farm(
                database_file_path=db_path,
                guild_id=1,
                channel_id=2,
                farm_name="Speed Base",
                farm_mode="crew",
                owner_user_id=3,
                initial_table_count=1,
            )

            refresh_invocations = []

            async def slow_discord_refresh(refreshed_farm_id):
                refresh_invocations.append(refreshed_farm_id)
                await asyncio.sleep(0.35)

            app = build_web_sync_aiohttp_app(
                db_path,
                on_farm_updated_callback=slow_discord_refresh,
            )
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            bound_port = site._server.sockets[0].getsockname()[1]
            base_url = f"http://127.0.0.1:{bound_port}"

            previous_passcode = os.environ.get("WEB_SYNC_PASSCODE")
            try:
                os.environ["WEB_SYNC_PASSCODE"] = "fast-bush-secret"
                headers = {"Authorization": "Bearer fast-bush-secret"}
                async with ClientSession() as session:
                    started_at = time.monotonic()
                    for count in range(1, 5):
                        async with session.post(
                            f"{base_url}/api/farms/{farm['farm_id']}/action",
                            headers=headers,
                            json={
                                "action": "set_table_bushes",
                                "tableNumber": 1,
                                "uncommonBushCount": count,
                                "epicBushCount": 0,
                                "legendaryBushCount": 0,
                            },
                        ) as resp:
                            assert resp.status == 200
                            payload = await resp.json()
                            assert payload["tables"][0]["uncommonBushCount"] == count
                    elapsed_seconds = time.monotonic() - started_at
                    assert elapsed_seconds < 0.3, (
                        f"4 rapid set_table_bushes calls took {elapsed_seconds:.3f}s; "
                        "HTTP response must not block on slow Discord refresh callback"
                    )

                    # Allow background coalesced refresh loop to finish
                    await asyncio.sleep(0.85)
                    assert 1 <= len(refresh_invocations) <= 2, (
                        f"Expected 1-2 coalesced Discord refreshes for 4 rapid updates, got {len(refresh_invocations)}"
                    )
                    assert all(fid == farm["farm_id"] for fid in refresh_invocations)
            finally:
                if previous_passcode is None:
                    os.environ.pop("WEB_SYNC_PASSCODE", None)
                else:
                    os.environ["WEB_SYNC_PASSCODE"] = previous_passcode
                await runner.cleanup()

    asyncio.run(run_coalescing_checks())


def verify_slash_command_registration_and_startup_sync():
    registered_commands = slash_command_tree.get_commands()
    registered_command_names = [command.name for command in registered_commands]
    assert len(registered_command_names) == len(set(registered_command_names)), (
        f"Duplicate slash command names found: {registered_command_names}"
    )
    assert len(registered_command_names) == 13

    help_embed = build_farm_help_embed()
    all_help_text = (help_embed.description or "") + "\n" + "\n".join(
        field.value for field in help_embed.fields
    )
    for command_name in registered_command_names:
        assert f"/{command_name}" in all_help_text, f"Command /{command_name} missing from help embed"

    expected_autocomplete_map = {
        command.name: {parameter.name: parameter.autocomplete for parameter in command.parameters}
        for command in registered_commands
    }

    async def run_startup_sync_checks():
        recorded_http_calls = []
        fail_global_sync_error = None
        forbidden_guild_ids = set()

        class FakeCommandSyncHttp:
            async def bulk_upsert_global_commands(self, application_id, payload):
                recorded_http_calls.append(("global", None, [item["name"] for item in payload]))
                if fail_global_sync_error is not None:
                    raise fail_global_sync_error
                return []

            async def bulk_upsert_guild_commands(self, application_id, guild_id, payload):
                recorded_http_calls.append(("guild", guild_id, [item["name"] for item in payload]))
                if guild_id in forbidden_guild_ids:
                    fake_response = SimpleNamespace(status=403, reason="Forbidden")
                    raise discord.Forbidden(fake_response, {"code": 50001, "message": "Missing Access"})
                return []

        test_client = discord.Client(intents=discord.Intents.none())
        test_client._connection.application_id = 999000111
        test_command_tree = app_commands.CommandTree(test_client)
        test_command_tree._http = FakeCommandSyncHttp()
        for registered_command in registered_commands:
            test_command_tree.add_command(registered_command)

        guild_one = discord.Object(id=123456789012345678)
        guild_two = discord.Object(id=987654321098765432)
        reported_errors = []

        def record_sync_error(error_source, error_details):
            reported_errors.append((error_source, error_details))

        # 1. Numeric DISCORD_GUILD_ID syncs commands to the guild and clears stale global commands.
        guild_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one, guild_two],
            configured_guild_id_text=str(guild_one.id),
            error_reporter=record_sync_error,
        )
        assert guild_sync_ok is True
        assert reported_errors == []
        assert recorded_http_calls == [
            ("guild", guild_one.id, registered_command_names),
            ("global", None, []),
        ]

        # In-memory global and guild trees must remain intact with callbacks and autocomplete preserved.
        restored_global_commands = test_command_tree.get_commands()
        guild_scoped_commands = test_command_tree.get_commands(guild=guild_one)
        assert [command.name for command in restored_global_commands] == registered_command_names
        assert [command.name for command in guild_scoped_commands] == registered_command_names
        assert {
            command.name: {parameter.name: parameter.autocomplete for parameter in command.parameters}
            for command in restored_global_commands
        } == expected_autocomplete_map

        # Calling guild sync again must still sync every command (verifying nothing was lost).
        recorded_http_calls.clear()
        second_guild_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one, guild_two],
            configured_guild_id_text=str(guild_one.id),
            error_reporter=record_sync_error,
        )
        assert second_guild_sync_ok is True
        assert recorded_http_calls == [
            ("guild", guild_one.id, registered_command_names),
            ("global", None, []),
        ]

        # 2. Empty DISCORD_GUILD_ID syncs globally and clears stale guild commands on all connected guilds.
        recorded_http_calls.clear()
        global_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one, guild_two],
            configured_guild_id_text="",
            error_reporter=record_sync_error,
        )
        assert global_sync_ok is True
        assert reported_errors == []
        assert recorded_http_calls == [
            ("global", None, registered_command_names),
            ("guild", guild_one.id, []),
            ("guild", guild_two.id, []),
        ]
        assert [command.name for command in test_command_tree.get_commands()] == registered_command_names
        assert test_command_tree.get_commands(guild=guild_one) == []
        assert test_command_tree.get_commands(guild=guild_two) == []

        # 3. Non-numeric DISCORD_GUILD_ID logs an error, syncs globally, and clears stale guild commands.
        recorded_http_calls.clear()
        reported_errors.clear()
        invalid_guild_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one],
            configured_guild_id_text="https://discord.gg/example-invite",
            error_reporter=record_sync_error,
        )
        assert invalid_guild_sync_ok is True
        assert len(reported_errors) == 1
        assert reported_errors[0][0] == "startup:DISCORD_GUILD_ID"
        assert recorded_http_calls == [
            ("global", None, registered_command_names),
            ("guild", guild_one.id, []),
        ]

        # 4. If clearing stale global commands fails in guild mode, in-memory global commands are still restored.
        recorded_http_calls.clear()
        reported_errors.clear()
        fake_error_response = SimpleNamespace(status=500, reason="Internal Server Error")
        fail_global_sync_error = discord.HTTPException(fake_error_response, "Discord outage")
        partial_guild_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one],
            configured_guild_id_text=str(guild_one.id),
            error_reporter=record_sync_error,
        )
        fail_global_sync_error = None
        assert partial_guild_sync_ok is False
        assert reported_errors[0][0] == "startup:clear_global_commands"
        assert [command.name for command in test_command_tree.get_commands()] == registered_command_names

        # 5. If clearing one guild fails with Forbidden in global mode, other guilds are still cleared.
        recorded_http_calls.clear()
        reported_errors.clear()
        forbidden_guild_ids.add(guild_one.id)
        partial_global_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one, guild_two],
            configured_guild_id_text="",
            error_reporter=record_sync_error,
        )
        forbidden_guild_ids.clear()
        assert partial_global_sync_ok is False
        assert reported_errors[0][0] == f"startup:clear_guild_commands:{guild_one.id}"
        assert recorded_http_calls == [
            ("global", None, registered_command_names),
            ("guild", guild_one.id, []),
            ("guild", guild_two.id, []),
        ]

        # 6. An empty global tree refuses to sync so it can never wipe guild or global commands.
        empty_client = discord.Client(intents=discord.Intents.none())
        empty_client._connection.application_id = 999000222
        empty_command_tree = app_commands.CommandTree(empty_client)
        empty_command_tree._http = FakeCommandSyncHttp()
        recorded_http_calls.clear()
        empty_guild_sync_ok = await sync_slash_commands_on_startup(
            command_tree=empty_command_tree,
            connected_guilds=[guild_one],
            configured_guild_id_text=str(guild_one.id),
            error_reporter=record_sync_error,
        )
        assert empty_guild_sync_ok is False
        assert recorded_http_calls == []

        # 7. Overlapping sync during guild-mode global clear cannot wipe guild commands.
        global_clear_started = asyncio.Event()
        allow_global_clear_finish = asyncio.Event()

        class PausingGlobalClearHttp(FakeCommandSyncHttp):
            async def bulk_upsert_global_commands(self, application_id, payload):
                global_clear_started.set()
                await allow_global_clear_finish.wait()
                return await super().bulk_upsert_global_commands(application_id, payload)

        test_command_tree._http = PausingGlobalClearHttp()
        recorded_http_calls.clear()
        first_sync_task = asyncio.create_task(
            sync_slash_commands_on_startup(
                command_tree=test_command_tree,
                connected_guilds=[guild_one],
                configured_guild_id_text=str(guild_one.id),
                error_reporter=record_sync_error,
            )
        )
        await global_clear_started.wait()
        # While first_sync_task is awaiting global clear, _global_commands is temporarily empty.
        overlapping_sync_ok = await sync_slash_commands_on_startup(
            command_tree=test_command_tree,
            connected_guilds=[guild_one],
            configured_guild_id_text=str(guild_one.id),
            error_reporter=record_sync_error,
        )
        assert overlapping_sync_ok is False
        allow_global_clear_finish.set()
        assert await first_sync_task is True
        assert recorded_http_calls == [
            ("guild", guild_one.id, registered_command_names),
            ("global", None, []),
        ]
        assert [command.name for command in test_command_tree.get_commands()] == registered_command_names
        assert [command.name for command in test_command_tree.get_commands(guild=guild_one)] == registered_command_names

    asyncio.run(run_startup_sync_checks())


if __name__ == "__main__":
    verify_grow_cycle_math()
    verify_profit_math()
    verify_sqlite_per_table_persistence_and_migration()
    verify_help_embeds_views_and_modals()
    verify_web_sync_api()
    verify_nonblocking_coalesced_farm_refresh()
    verify_slash_command_registration_and_startup_sync()
    print("All ROB RUN per-table timer, profit, migration, help, modal, API, slash sync, and SQLite checks passed.")
