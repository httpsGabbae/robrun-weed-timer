import asyncio
import hmac
import math
import os
import sqlite3
import time
from urllib.parse import urlparse

from aiohttp import web

from calculate_grow_cycle_and_profit_estimates import (
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    HARVEST_WARNING_SECONDS,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    clamp_booster_count,
)
from manage_farm_timer_sqlite_database import (
    MAX_TABLES_PER_FARM,
    add_grow_table_to_farm,
    create_weed_farm,
    delete_grow_table,
    find_farm_by_id,
    find_table_by_number,
    list_recent_harvest_entries,
    list_tables_for_farm,
    open_database_connection,
    record_table_harvest_and_restart,
    reset_farm_stats_for_wipe,
    update_farm_fields,
    update_table_fields,
)


DEFAULT_ALLOWED_WEB_ORIGIN = "https://wed-farm-timer-website.vercel.app"
MAX_BUSHES_PER_TABLE = 6


def list_all_farms_for_web_api(database_file_path):
    with open_database_connection(database_file_path) as database_connection:
        farm_rows = database_connection.execute(
            "SELECT * FROM weed_farms ORDER BY farm_name ASC"
        ).fetchall()
    return [dict(farm_row) for farm_row in farm_rows]


def resolve_allowed_origin_for_request(request_origin):
    if not request_origin:
        return None
    cleaned_origin = request_origin.strip().rstrip("/")
    configured_raw = os.getenv("ALLOWED_WEB_ORIGIN", DEFAULT_ALLOWED_WEB_ORIGIN)
    allowed_origins = {
        entry.strip().rstrip("/")
        for entry in configured_raw.split(",")
        if entry.strip()
    }
    if cleaned_origin in allowed_origins:
        return cleaned_origin

    try:
        parsed_origin = urlparse(cleaned_origin)
        if parsed_origin.scheme in ("http", "https") and parsed_origin.hostname in ("localhost", "127.0.0.1"):
            return cleaned_origin
    except ValueError:
        return None

    return None


def verify_passcode_authorization(request):
    configured_passcode = os.getenv("WEB_SYNC_PASSCODE", "").strip()
    if not configured_passcode:
        return "disabled"

    auth_header = request.headers.get("Authorization", "").strip()
    if not auth_header.startswith("Bearer "):
        return "unauthorized"

    provided_passcode = auth_header[len("Bearer "):].strip()
    if not provided_passcode:
        return "unauthorized"

    if hmac.compare_digest(provided_passcode, configured_passcode):
        return "ok"
    return "unauthorized"


def serialize_farm_state_payload(database_file_path, farm_record):
    table_records = list_tables_for_farm(database_file_path, farm_record["farm_id"])
    recent_entries = list_recent_harvest_entries(database_file_path, farm_record["farm_id"], entry_limit=12)

    serialized_tables = []
    for table_record in table_records:
        started_unix = table_record["timer_started_at_unix"]
        ready_unix = table_record["timer_ready_at_unix"]
        serialized_tables.append(
            {
                "tableId": table_record["table_id"],
                "tableNumber": table_record["table_number"],
                "fanCount": clamp_booster_count(table_record["fan_count"]),
                "waterPumpCount": clamp_booster_count(table_record["water_pump_count"]),
                "uvLampCount": clamp_booster_count(table_record["uv_lamp_count"]),
                "customDurationMinutes": table_record["custom_duration_minutes"],
                "uncommonBushCount": int(table_record["uncommon_bush_count"] or 0),
                "epicBushCount": int(table_record["epic_bush_count"] or 0),
                "legendaryBushCount": int(table_record["legendary_bush_count"] or 0),
                "isTimerRunning": bool(table_record["is_timer_running"]),
                "timerStartedAtMs": started_unix * 1000 if started_unix is not None else None,
                "timerReadyAtMs": ready_unix * 1000 if ready_unix is not None else None,
                "fiveMinuteWarningSent": bool(table_record["five_minute_warning_sent"]),
                "readyAlertSent": bool(table_record["ready_alert_sent"]),
                "totalHarvestCount": int(table_record["total_harvest_count"] or 0),
                "estimatedCumulativeEarnings": int(table_record["estimated_cumulative_earnings"] or 0),
            }
        )

    serialized_harvests = [
        {
            "tableNumber": int(entry.get("table_number", 1)),
            "harvestedAtMs": int(entry["harvested_at_unix"]) * 1000,
            "harvestedByName": entry["harvested_by_name"],
            "estimatedPayout": int(entry["estimated_payout"] or 0),
        }
        for entry in recent_entries
    ]

    return {
        "serverTimeMs": int(time.time() * 1000),
        "farmId": farm_record["farm_id"],
        "farmName": farm_record["farm_name"],
        "farmMode": farm_record["farm_mode"],
        "guildId": str(farm_record["guild_id"]),
        "channelId": str(farm_record["channel_id"]),
        "ownerUserId": str(farm_record["owner_user_id"]) if farm_record.get("owner_user_id") else None,
        "pingRoleId": str(farm_record["ping_role_id"]) if farm_record.get("ping_role_id") else None,
        "formulaMode": farm_record["formula_mode"],
        "warningFiveMinutesEnabled": bool(farm_record["warning_five_minutes_enabled"]),
        "notorietyBonusPercent": float(farm_record["notoriety_bonus_percent"] or 0),
        "totalHarvestCount": int(farm_record["total_harvest_count"] or 0),
        "estimatedCumulativeEarnings": int(farm_record["estimated_cumulative_earnings"] or 0),
        "tables": serialized_tables,
        "recentHarvests": serialized_harvests,
    }


def compute_table_cycle_and_payout(farm_record, table_record):
    cycle_seconds = calculate_grow_cycle_seconds(
        fan_count=table_record["fan_count"],
        water_pump_count=table_record["water_pump_count"],
        uv_lamp_count=table_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=table_record["custom_duration_minutes"],
    )
    profit = calculate_farm_profit_estimates(
        uncommon_bush_count=table_record["uncommon_bush_count"],
        epic_bush_count=table_record["epic_bush_count"],
        legendary_bush_count=table_record["legendary_bush_count"],
        notoriety_bonus_percent=farm_record["notoriety_bonus_percent"],
        cycle_duration_seconds=cycle_seconds,
    )
    return cycle_seconds, profit["average_harvest_dollars"]


def build_web_sync_aiohttp_app(
    database_file_path,
    on_farm_updated_callback=None,
    on_test_alarm_callback=None,
    list_discord_targets_callback=None,
    on_farm_created_callback=None,
):
    @web.middleware
    async def cors_and_auth_middleware(request, handler):
        allowed_origin = resolve_allowed_origin_for_request(request.headers.get("Origin"))
        cors_headers = {
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Vary": "Origin",
        }
        if allowed_origin:
            cors_headers["Access-Control-Allow-Origin"] = allowed_origin

        if request.method == "OPTIONS":
            return web.Response(status=204, headers=cors_headers)

        if request.path.startswith("/api/"):
            auth_status = verify_passcode_authorization(request)
            if auth_status == "disabled":
                return web.json_response(
                    {"error": "Web sync is disabled. Set WEB_SYNC_PASSCODE in Railway Variables."},
                    status=503,
                    headers=cors_headers,
                )
            if auth_status != "ok":
                return web.json_response(
                    {"error": "Invalid or missing squad passcode."},
                    status=401,
                    headers=cors_headers,
                )

        response = await handler(request)
        response.headers.update(cors_headers)
        return response

    web_app = web.Application(middlewares=[cors_and_auth_middleware])

    active_refresh_tasks_by_farm = {}
    farms_marked_dirty_for_refresh = set()

    async def run_coalesced_farm_refresh_loop(farm_id):
        try:
            while True:
                farms_marked_dirty_for_refresh.discard(farm_id)
                try:
                    await on_farm_updated_callback(farm_id)
                except asyncio.CancelledError:
                    raise
                except Exception as refresh_error:
                    print(
                        f"[WEB API] Background Discord dashboard refresh failed for farm #{farm_id}: {refresh_error}"
                    )
                if farm_id not in farms_marked_dirty_for_refresh:
                    break
        finally:
            active_refresh_tasks_by_farm.pop(farm_id, None)

    def schedule_background_farm_refresh(farm_id):
        if on_farm_updated_callback is None:
            return
        farms_marked_dirty_for_refresh.add(farm_id)
        existing_task = active_refresh_tasks_by_farm.get(farm_id)
        if existing_task is None or existing_task.done():
            active_refresh_tasks_by_farm[farm_id] = asyncio.create_task(
                run_coalesced_farm_refresh_loop(farm_id)
            )

    async def cancel_pending_refresh_tasks_on_cleanup(app_instance):
        pending_tasks = list(active_refresh_tasks_by_farm.values())
        for task in pending_tasks:
            if not task.done():
                task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)
        active_refresh_tasks_by_farm.clear()
        farms_marked_dirty_for_refresh.clear()

    web_app.on_cleanup.append(cancel_pending_refresh_tasks_on_cleanup)

    async def handle_health_check(request):
        return web.json_response({"status": "ok"})

    async def handle_list_farms(request):
        farms = list_all_farms_for_web_api(database_file_path)
        summaries = []
        for farm_record in farms:
            table_records = list_tables_for_farm(database_file_path, farm_record["farm_id"])
            summaries.append(
                {
                    "farmId": farm_record["farm_id"],
                    "farmName": farm_record["farm_name"],
                    "farmMode": farm_record["farm_mode"],
                    "guildId": str(farm_record["guild_id"]),
                    "channelId": str(farm_record["channel_id"]),
                    "ownerUserId": str(farm_record["owner_user_id"]) if farm_record.get("owner_user_id") else None,
                    "pingRoleId": str(farm_record["ping_role_id"]) if farm_record.get("ping_role_id") else None,
                    "tableCount": len(table_records),
                    "totalHarvestCount": int(farm_record["total_harvest_count"] or 0),
                }
            )
        return web.json_response({"farms": summaries})

    async def handle_list_discord_targets(request):
        if list_discord_targets_callback is None:
            return web.json_response({"channels": [], "roles": [], "members": [], "membersIntentEnabled": False})
        targets_payload = list_discord_targets_callback()
        return web.json_response(
            {
                "channels": targets_payload.get("channels", []),
                "roles": targets_payload.get("roles", []),
                "members": targets_payload.get("members", []),
                "membersIntentEnabled": bool(targets_payload.get("membersIntentEnabled", False)),
            }
        )

    def parse_optional_snowflake_id(raw_value, field_label):
        if raw_value is None or str(raw_value).strip() == "":
            return None, None
        cleaned_text = str(raw_value).strip()
        if not cleaned_text.isdigit() or int(cleaned_text) <= 0:
            return None, f"Invalid {field_label}. Must be a numeric Discord ID."
        return int(cleaned_text), None

    async def handle_create_farm_from_web(request):
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body."}, status=400)

        cleaned_name = str(payload.get("farmName", "")).strip()
        if not cleaned_name or len(cleaned_name) > 40:
            return web.json_response({"error": "Farm name must be 1 to 40 characters."}, status=400)

        try:
            channel_id = int(payload.get("channelId"))
        except (TypeError, ValueError):
            return web.json_response({"error": "Select a valid Discord channel."}, status=400)

        assigned_user_id, user_id_error = parse_optional_snowflake_id(payload.get("assignedUserId"), "Discord user ID")
        if user_id_error:
            return web.json_response({"error": user_id_error}, status=400)

        ping_role_id, role_id_error = parse_optional_snowflake_id(payload.get("pingRoleId"), "Discord role ID")
        if role_id_error:
            return web.json_response({"error": role_id_error}, status=400)

        if assigned_user_id is not None and ping_role_id is not None:
            return web.json_response(
                {"error": "Pick either an assigned person OR a role to ping, not both."},
                status=400,
            )

        guild_id = None
        if list_discord_targets_callback is not None:
            targets_payload = list_discord_targets_callback()
            matched_channel = next(
                (channel for channel in targets_payload.get("channels", []) if int(channel["channelId"]) == channel_id),
                None,
            )
            if matched_channel is None:
                return web.json_response(
                    {"error": "Bot cannot post to that Discord channel. Pick one from the dropdown."},
                    status=400,
                )
            guild_id = int(matched_channel["guildId"])
            valid_role_ids = {
                int(role["roleId"])
                for role in targets_payload.get("roles", [])
                if int(role["guildId"]) == guild_id
            }
            if ping_role_id is not None and ping_role_id not in valid_role_ids:
                return web.json_response({"error": "Selected role does not belong to that server."}, status=400)
            if assigned_user_id is not None and targets_payload.get("membersIntentEnabled") and targets_payload.get("members"):
                valid_member_ids = {
                    int(member["userId"])
                    for member in targets_payload.get("members", [])
                    if int(member["guildId"]) == guild_id
                }
                if assigned_user_id not in valid_member_ids:
                    return web.json_response({"error": "Selected person is not in that Discord server."}, status=400)
        else:
            try:
                guild_id = int(payload.get("guildId", 1))
            except (TypeError, ValueError):
                guild_id = 1

        raw_tables = payload.get("tables")
        table_count = 1
        if isinstance(raw_tables, list) and len(raw_tables) > 0:
            table_count = max(1, min(MAX_TABLES_PER_FARM, len(raw_tables)))

        effective_farm_mode = "personal" if assigned_user_id is not None else "crew"
        effective_owner_user_id = assigned_user_id if assigned_user_id is not None else 0
        effective_ping_role_id = None if assigned_user_id is not None else ping_role_id

        try:
            created_farm = create_weed_farm(
                database_file_path=database_file_path,
                guild_id=guild_id,
                channel_id=channel_id,
                farm_name=cleaned_name,
                farm_mode=effective_farm_mode,
                owner_user_id=effective_owner_user_id,
                ping_role_id=effective_ping_role_id,
                initial_table_count=table_count,
            )
        except sqlite3.IntegrityError:
            return web.json_response(
                {"error": f'A farm named "{cleaned_name}" already exists in that Discord server.'},
                status=409,
            )

        farm_settings_updates = {}
        formula_value = payload.get("formulaMode")
        if formula_value in (FORMULA_TIME_REDUCTION, FORMULA_SPEED_MULTIPLIER):
            farm_settings_updates["formula_mode"] = formula_value
        if "warningFiveMinutesEnabled" in payload:
            farm_settings_updates["warning_five_minutes_enabled"] = 1 if payload["warningFiveMinutesEnabled"] else 0
        if "notorietyBonusPercent" in payload:
            try:
                bonus_value = float(payload["notorietyBonusPercent"])
                if math.isfinite(bonus_value) and 0 <= bonus_value <= 500:
                    farm_settings_updates["notoriety_bonus_percent"] = bonus_value
            except (TypeError, ValueError):
                pass
        if farm_settings_updates:
            update_farm_fields(database_file_path, created_farm["farm_id"], farm_settings_updates)

        if isinstance(raw_tables, list) and len(raw_tables) > 0:
            created_tables = list_tables_for_farm(database_file_path, created_farm["farm_id"])
            now_unix = int(time.time())
            for index, raw_table in enumerate(raw_tables[: len(created_tables)]):
                if not isinstance(raw_table, dict):
                    continue
                target_table = created_tables[index]
                green_count = max(0, int(raw_table.get("uncommonBushCount", 0) or 0))
                purple_count = max(0, int(raw_table.get("epicBushCount", 0) or 0))
                gold_count = max(0, int(raw_table.get("legendaryBushCount", 0) or 0))
                while (green_count + purple_count + gold_count) > MAX_BUSHES_PER_TABLE:
                    if gold_count > 0:
                        gold_count -= 1
                    elif purple_count > 0:
                        purple_count -= 1
                    else:
                        green_count -= 1

                custom_minutes = raw_table.get("customDurationMinutes")
                if custom_minutes is not None:
                    try:
                        parsed_custom = float(custom_minutes)
                        custom_minutes = parsed_custom if (math.isfinite(parsed_custom) and 1 <= parsed_custom <= 1440) else None
                    except (TypeError, ValueError):
                        custom_minutes = None

                table_updates = {
                    "fan_count": clamp_booster_count(raw_table.get("fanCount", 0)),
                    "water_pump_count": clamp_booster_count(raw_table.get("waterPumpCount", 0)),
                    "uv_lamp_count": clamp_booster_count(raw_table.get("uvLampCount", 0)),
                    "custom_duration_minutes": custom_minutes,
                    "uncommon_bush_count": green_count,
                    "epic_bush_count": purple_count,
                    "legendary_bush_count": gold_count,
                }

                if raw_table.get("isTimerRunning") and raw_table.get("timerReadyAtMs"):
                    try:
                        ready_unix = int(round(float(raw_table["timerReadyAtMs"]) / 1000.0))
                        started_unix = (
                            int(round(float(raw_table["timerStartedAtMs"]) / 1000.0))
                            if raw_table.get("timerStartedAtMs")
                            else now_unix
                        )
                        if ready_unix > now_unix - 86400 and ready_unix < now_unix + 86400:
                            remaining_secs = ready_unix - now_unix
                            table_updates.update(
                                {
                                    "is_timer_running": 1,
                                    "timer_started_at_unix": started_unix,
                                    "timer_ready_at_unix": ready_unix,
                                    "five_minute_warning_sent": 1 if remaining_secs <= HARVEST_WARNING_SECONDS else 0,
                                    "ready_alert_sent": 1 if remaining_secs <= 0 else 0,
                                }
                            )
                    except (TypeError, ValueError):
                        pass

                update_table_fields(database_file_path, target_table["table_id"], table_updates)

        if on_farm_created_callback is not None:
            await on_farm_created_callback(created_farm["farm_id"])

        refreshed_farm = find_farm_by_id(database_file_path, created_farm["farm_id"])
        return web.json_response(
            serialize_farm_state_payload(database_file_path, refreshed_farm),
            status=201,
        )

    async def handle_get_farm(request):
        try:
            farm_id = int(request.match_info["farm_id"])
        except ValueError:
            return web.json_response({"error": "Invalid farm ID."}, status=400)

        farm_record = find_farm_by_id(database_file_path, farm_id)
        if farm_record is None:
            return web.json_response({"error": "Farm not found."}, status=404)

        return web.json_response(serialize_farm_state_payload(database_file_path, farm_record))

    async def handle_farm_action(request):
        try:
            farm_id = int(request.match_info["farm_id"])
        except ValueError:
            return web.json_response({"error": "Invalid farm ID."}, status=400)

        farm_record = find_farm_by_id(database_file_path, farm_id)
        if farm_record is None:
            return web.json_response({"error": "Farm not found."}, status=404)

        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body."}, status=400)

        action_name = str(payload.get("action", "")).strip()
        actor_name = str(payload.get("actorName", "Web Dashboard")).strip()[:32] or "Web Dashboard"
        now_unix = int(time.time())

        test_alarm_delivery = None
        if action_name == "start_table":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 1))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)

            remaining_override = payload.get("remainingSeconds")
            if remaining_override is not None:
                try:
                    duration_seconds = int(round(float(remaining_override)))
                except (TypeError, ValueError):
                    return web.json_response({"error": "Invalid remainingSeconds."}, status=400)
                if duration_seconds < 1 or duration_seconds > 86400:
                    return web.json_response({"error": "remainingSeconds must be 1..86400."}, status=400)
            else:
                duration_seconds, _ = compute_table_cycle_and_payout(farm_record, table_record)

            update_table_fields(
                database_file_path,
                table_record["table_id"],
                {
                    "is_timer_running": 1,
                    "timer_started_at_unix": now_unix,
                    "timer_ready_at_unix": now_unix + duration_seconds,
                    "five_minute_warning_sent": 1 if duration_seconds <= HARVEST_WARNING_SECONDS else 0,
                    "ready_alert_sent": 0,
                },
            )

        elif action_name == "start_all":
            all_tables = list_tables_for_farm(database_file_path, farm_id)
            stopped_tables = [table for table in all_tables if not table["is_timer_running"]]
            target_tables = stopped_tables if stopped_tables else all_tables
            for table_record in target_tables:
                cycle_seconds, _ = compute_table_cycle_and_payout(farm_record, table_record)
                update_table_fields(
                    database_file_path,
                    table_record["table_id"],
                    {
                        "is_timer_running": 1,
                        "timer_started_at_unix": now_unix,
                        "timer_ready_at_unix": now_unix + cycle_seconds,
                        "five_minute_warning_sent": 1 if cycle_seconds <= HARVEST_WARNING_SECONDS else 0,
                        "ready_alert_sent": 0,
                    },
                )

        elif action_name == "stop_table":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 1))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)
            update_table_fields(
                database_file_path,
                table_record["table_id"],
                {
                    "is_timer_running": 0,
                    "timer_started_at_unix": None,
                    "timer_ready_at_unix": None,
                    "five_minute_warning_sent": 0,
                    "ready_alert_sent": 0,
                },
            )

        elif action_name == "stop_all":
            for table_record in list_tables_for_farm(database_file_path, farm_id):
                update_table_fields(
                    database_file_path,
                    table_record["table_id"],
                    {
                        "is_timer_running": 0,
                        "timer_started_at_unix": None,
                        "timer_ready_at_unix": None,
                        "five_minute_warning_sent": 0,
                        "ready_alert_sent": 0,
                    },
                )

        elif action_name == "harvest_table":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 1))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)
            cycle_seconds, avg_payout = compute_table_cycle_and_payout(farm_record, table_record)
            record_table_harvest_and_restart(
                database_file_path=database_file_path,
                farm_id=farm_id,
                table_id=table_record["table_id"],
                table_number=table_record["table_number"],
                harvested_by_user_id=0,
                harvested_by_name=actor_name,
                current_unix_time=now_unix,
                next_ready_unix_time=now_unix + cycle_seconds,
                estimated_payout=avg_payout,
            )

        elif action_name == "harvest_all":
            all_tables = list_tables_for_farm(database_file_path, farm_id)
            for table_record in all_tables:
                cycle_seconds, avg_payout = compute_table_cycle_and_payout(farm_record, table_record)
                record_table_harvest_and_restart(
                    database_file_path=database_file_path,
                    farm_id=farm_id,
                    table_id=table_record["table_id"],
                    table_number=table_record["table_number"],
                    harvested_by_user_id=0,
                    harvested_by_name=actor_name,
                    current_unix_time=now_unix,
                    next_ready_unix_time=now_unix + cycle_seconds,
                    estimated_payout=avg_payout,
                )

        elif action_name == "set_table_boosters":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 1))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)
            update_table_fields(
                database_file_path,
                table_record["table_id"],
                {
                    "fan_count": clamp_booster_count(payload.get("fanCount", table_record["fan_count"])),
                    "water_pump_count": clamp_booster_count(
                        payload.get("waterPumpCount", table_record["water_pump_count"])
                    ),
                    "uv_lamp_count": clamp_booster_count(payload.get("uvLampCount", table_record["uv_lamp_count"])),
                    "custom_duration_minutes": None,
                },
            )

        elif action_name == "set_table_custom_minutes":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 1))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)
            raw_minutes = payload.get("customDurationMinutes")
            if raw_minutes is None or raw_minutes == "" or raw_minutes == 0:
                cleaned_minutes = None
            else:
                try:
                    cleaned_minutes = float(raw_minutes)
                except (TypeError, ValueError):
                    return web.json_response({"error": "Invalid customDurationMinutes."}, status=400)
                if not math.isfinite(cleaned_minutes) or cleaned_minutes < 1 or cleaned_minutes > 1440:
                    return web.json_response({"error": "customDurationMinutes must be 1..1440."}, status=400)
            update_table_fields(
                database_file_path,
                table_record["table_id"],
                {"custom_duration_minutes": cleaned_minutes},
            )

        elif action_name == "set_table_bushes":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 1))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)
            try:
                green_count = int(payload.get("uncommonBushCount", 0))
                purple_count = int(payload.get("epicBushCount", 0))
                gold_count = int(payload.get("legendaryBushCount", 0))
            except (TypeError, ValueError):
                return web.json_response({"error": "Bush counts must be whole numbers."}, status=400)
            if green_count < 0 or purple_count < 0 or gold_count < 0 or (green_count + purple_count + gold_count) > MAX_BUSHES_PER_TABLE:
                return web.json_response({"error": f"Each table holds 0..{MAX_BUSHES_PER_TABLE} bushes total."}, status=400)
            update_table_fields(
                database_file_path,
                table_record["table_id"],
                {
                    "uncommon_bush_count": green_count,
                    "epic_bush_count": purple_count,
                    "legendary_bush_count": gold_count,
                },
            )

        elif action_name == "add_table":
            added = add_grow_table_to_farm(database_file_path, farm_id)
            if added is None:
                return web.json_response({"error": f"Maximum {MAX_TABLES_PER_FARM} tables reached."}, status=400)

        elif action_name == "remove_table":
            table_record = find_table_by_number(database_file_path, farm_id, payload.get("tableNumber", 0))
            if table_record is None:
                return web.json_response({"error": "Table not found."}, status=404)
            removed = delete_grow_table(database_file_path, farm_id, table_record["table_id"])
            if not removed:
                return web.json_response({"error": "A room must keep at least 1 table."}, status=400)

        elif action_name == "set_room_settings":
            updates = {}
            if "formulaMode" in payload:
                formula_value = payload["formulaMode"]
                if formula_value not in (FORMULA_TIME_REDUCTION, FORMULA_SPEED_MULTIPLIER):
                    return web.json_response({"error": "Invalid formulaMode."}, status=400)
                updates["formula_mode"] = formula_value
            if "warningFiveMinutesEnabled" in payload:
                updates["warning_five_minutes_enabled"] = 1 if payload["warningFiveMinutesEnabled"] else 0
            if "notorietyBonusPercent" in payload:
                try:
                    bonus_value = float(payload["notorietyBonusPercent"])
                except (TypeError, ValueError):
                    return web.json_response({"error": "Invalid notorietyBonusPercent."}, status=400)
                if not math.isfinite(bonus_value) or bonus_value < 0 or bonus_value > 500:
                    return web.json_response({"error": "notorietyBonusPercent must be 0..500."}, status=400)
                updates["notoriety_bonus_percent"] = bonus_value
            if updates:
                update_farm_fields(database_file_path, farm_id, updates)

        elif action_name == "set_notification_target":
            updates = {}
            target_guild_id = int(farm_record["guild_id"])
            targets_payload = list_discord_targets_callback() if list_discord_targets_callback is not None else None

            if "channelId" in payload and payload["channelId"] is not None and str(payload["channelId"]).strip() != "":
                new_channel_id, channel_error = parse_optional_snowflake_id(payload.get("channelId"), "Discord channel ID")
                if channel_error:
                    return web.json_response({"error": channel_error}, status=400)
                if targets_payload is not None:
                    matched_channel = next(
                        (
                            channel
                            for channel in targets_payload.get("channels", [])
                            if int(channel["channelId"]) == new_channel_id
                        ),
                        None,
                    )
                    if matched_channel is None:
                        return web.json_response(
                            {"error": "Bot cannot post to that Discord channel. Pick one from the dropdown."},
                            status=400,
                        )
                    target_guild_id = int(matched_channel["guildId"])
                updates["channel_id"] = new_channel_id

            assigned_user_id, user_id_error = parse_optional_snowflake_id(
                payload.get("assignedUserId"), "Discord user ID"
            )
            if user_id_error:
                return web.json_response({"error": user_id_error}, status=400)

            ping_role_id, role_id_error = parse_optional_snowflake_id(payload.get("pingRoleId"), "Discord role ID")
            if role_id_error:
                return web.json_response({"error": role_id_error}, status=400)

            if assigned_user_id is not None and ping_role_id is not None:
                return web.json_response(
                    {"error": "Pick either an assigned person OR a role to ping, not both."},
                    status=400,
                )

            if assigned_user_id is not None:
                if (
                    targets_payload is not None
                    and targets_payload.get("membersIntentEnabled")
                    and targets_payload.get("members")
                ):
                    valid_member_ids = {
                        int(member["userId"])
                        for member in targets_payload.get("members", [])
                        if int(member["guildId"]) == target_guild_id
                    }
                    if assigned_user_id not in valid_member_ids:
                        return web.json_response(
                            {"error": "Selected person is not in that Discord server."},
                            status=400,
                        )
                updates["owner_user_id"] = assigned_user_id
                updates["farm_mode"] = "personal"
                updates["ping_role_id"] = None
            elif ping_role_id is not None:
                if targets_payload is not None:
                    valid_role_ids = {
                        int(role["roleId"])
                        for role in targets_payload.get("roles", [])
                        if int(role["guildId"]) == target_guild_id
                    }
                    if ping_role_id not in valid_role_ids:
                        return web.json_response(
                            {"error": "Selected role does not belong to that server."},
                            status=400,
                        )
                updates["owner_user_id"] = 0
                updates["farm_mode"] = "crew"
                updates["ping_role_id"] = ping_role_id
            elif "assignedUserId" in payload or "pingRoleId" in payload:
                updates["owner_user_id"] = 0
                updates["farm_mode"] = "crew"
                updates["ping_role_id"] = None

            if updates:
                update_farm_fields(database_file_path, farm_id, updates)

        elif action_name == "wipe_reset":
            reset_farm_stats_for_wipe(database_file_path, farm_id)

        elif action_name == "test_alarm":
            if on_test_alarm_callback is not None:
                try:
                    test_alarm_delivery = await on_test_alarm_callback(farm_record, actor_name)
                except Exception as alarm_error:
                    return web.json_response(
                        {"error": f"Discord notification failed: {alarm_error}"},
                        status=502,
                    )

        else:
            return web.json_response({"error": f"Unknown action '{action_name}'."}, status=400)

        if on_farm_updated_callback is not None and action_name != "test_alarm":
            schedule_background_farm_refresh(farm_id)

        refreshed_farm = find_farm_by_id(database_file_path, farm_id)
        response_payload = serialize_farm_state_payload(database_file_path, refreshed_farm)
        if isinstance(test_alarm_delivery, dict):
            response_payload["testAlarmDelivery"] = test_alarm_delivery
        return web.json_response(response_payload)

    web_app.router.add_get("/health", handle_health_check)
    web_app.router.add_get("/api/discord-targets", handle_list_discord_targets)
    web_app.router.add_get("/api/farms", handle_list_farms)
    web_app.router.add_post("/api/farms", handle_create_farm_from_web)
    web_app.router.add_get("/api/farms/{farm_id}", handle_get_farm)
    web_app.router.add_post("/api/farms/{farm_id}/action", handle_farm_action)
    return web_app
