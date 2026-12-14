import hmac
import math
import os
import time
from urllib.parse import urlparse

from aiohttp import web

from calculate_grow_cycle_and_profit_estimates import (
    FIVE_MINUTE_WARNING_SECONDS,
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    clamp_booster_count,
)
from manage_farm_timer_sqlite_database import (
    MAX_TABLES_PER_FARM,
    add_grow_table_to_farm,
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
                    "tableCount": len(table_records),
                    "totalHarvestCount": int(farm_record["total_harvest_count"] or 0),
                }
            )
        return web.json_response({"farms": summaries})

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
                    "five_minute_warning_sent": 1 if duration_seconds <= FIVE_MINUTE_WARNING_SECONDS else 0,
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
                        "five_minute_warning_sent": 1 if cycle_seconds <= FIVE_MINUTE_WARNING_SECONDS else 0,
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
            ready_tables = [
                table for table in all_tables
                if table["is_timer_running"] and table["timer_ready_at_unix"] and now_unix >= table["timer_ready_at_unix"]
            ]
            target_tables = ready_tables if ready_tables else all_tables
            for table_record in target_tables:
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

        elif action_name == "wipe_reset":
            reset_farm_stats_for_wipe(database_file_path, farm_id)

        elif action_name == "test_alarm":
            if on_test_alarm_callback is not None:
                await on_test_alarm_callback(farm_record, actor_name)

        else:
            return web.json_response({"error": f"Unknown action '{action_name}'."}, status=400)

        if on_farm_updated_callback is not None and action_name != "test_alarm":
            await on_farm_updated_callback(farm_id)

        refreshed_farm = find_farm_by_id(database_file_path, farm_id)
        return web.json_response(serialize_farm_state_payload(database_file_path, refreshed_farm))

    web_app.router.add_get("/health", handle_health_check)
    web_app.router.add_get("/api/farms", handle_list_farms)
    web_app.router.add_get("/api/farms/{farm_id}", handle_get_farm)
    web_app.router.add_post("/api/farms/{farm_id}/action", handle_farm_action)
    return web_app
