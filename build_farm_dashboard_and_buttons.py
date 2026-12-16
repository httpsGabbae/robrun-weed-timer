import math
import time
import discord

from calculate_grow_cycle_and_profit_estimates import (
    FAN_BOOST_PERCENT,
    FORMULA_SPEED_MULTIPLIER,
    MAX_BOOSTERS_PER_TYPE,
    UV_LAMP_BOOST_PERCENT,
    WATER_PUMP_BOOST_PERCENT,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    clamp_booster_count,
    describe_active_boosters,
    format_duration_text,
)
from manage_farm_timer_sqlite_database import MAX_TABLES_PER_FARM


MAX_BUSHES_PER_TABLE = 6


def parse_minutes_input(raw_minutes_text):
    cleaned_text = raw_minutes_text.strip()
    if ":" in cleaned_text:
        minute_part, second_part = cleaned_text.split(":", 1)
        minutes_value = int(minute_part.strip())
        seconds_value = int(second_part.strip())
        if minutes_value < 0 or seconds_value < 0 or seconds_value >= 60:
            raise ValueError("Invalid mm:ss format.")
        if minutes_value == 0 and seconds_value == 0:
            raise ValueError("Duration must be greater than zero.")
        return minutes_value + (seconds_value / 60.0)

    decimal_minutes = float(cleaned_text)
    if not math.isfinite(decimal_minutes) or decimal_minutes <= 0:
        raise ValueError("Duration must be greater than zero.")
    return decimal_minutes


def build_ping_target_mention(farm_record):
    if farm_record["farm_mode"] == "crew" and farm_record["ping_role_id"]:
        return f"<@&{farm_record['ping_role_id']}>"
    if farm_record.get("owner_user_id"):
        return f"<@{farm_record['owner_user_id']}>"
    return "Channel alert"


def format_short_table_boosters(table_record):
    custom_minutes = table_record["custom_duration_minutes"]
    if custom_minutes is not None and custom_minutes > 0:
        return "Custom"

    fan_count = clamp_booster_count(table_record["fan_count"])
    pump_count = clamp_booster_count(table_record["water_pump_count"])
    uv_count = clamp_booster_count(table_record["uv_lamp_count"])

    parts = []
    if fan_count > 0:
        parts.append("Fan")
    if pump_count > 0:
        parts.append("Pump")
    if uv_count > 0:
        parts.append("UV")
    return "+".join(parts) if parts else "No boosters"


def format_table_bush_summary(table_record):
    bush_parts = []
    if table_record["legendary_bush_count"] > 0:
        bush_parts.append(f"{table_record['legendary_bush_count']} Gold")
    if table_record["epic_bush_count"] > 0:
        bush_parts.append(f"{table_record['epic_bush_count']} Purple")
    if table_record["uncommon_bush_count"] > 0:
        bush_parts.append(f"{table_record['uncommon_bush_count']} Green")
    return ", ".join(bush_parts) if bush_parts else "No bushes set"


def build_farm_dashboard_embed(farm_record, table_records, recent_harvest_entries, current_unix_time=None):
    now_unix = int(time.time()) if current_unix_time is None else int(current_unix_time)

    any_ready = False
    any_running = False
    total_bushes = 0
    room_min_harvest = 0
    room_avg_harvest = 0
    room_max_harvest = 0
    room_avg_hourly = 0
    table_lines = []

    for table_record in table_records:
        cycle_seconds = calculate_grow_cycle_seconds(
            fan_count=table_record["fan_count"],
            water_pump_count=table_record["water_pump_count"],
            uv_lamp_count=table_record["uv_lamp_count"],
            formula_mode=farm_record["formula_mode"],
            custom_duration_minutes=table_record["custom_duration_minutes"],
        )
        table_profit = calculate_farm_profit_estimates(
            uncommon_bush_count=table_record["uncommon_bush_count"],
            epic_bush_count=table_record["epic_bush_count"],
            legendary_bush_count=table_record["legendary_bush_count"],
            notoriety_bonus_percent=farm_record["notoriety_bonus_percent"],
            cycle_duration_seconds=cycle_seconds,
        )

        total_bushes += table_profit["total_bush_count"]
        room_min_harvest += table_profit["minimum_harvest_dollars"]
        room_avg_harvest += table_profit["average_harvest_dollars"]
        room_max_harvest += table_profit["maximum_harvest_dollars"]
        room_avg_hourly += table_profit["average_hourly_dollars"]

        is_running = bool(table_record["is_timer_running"]) and table_record["timer_ready_at_unix"] is not None
        ready_unix = table_record["timer_ready_at_unix"]
        if is_running and now_unix >= ready_unix:
            any_ready = True
            any_running = True
            status_label = f"🟢 **READY!** (<t:{ready_unix}:R>)"
        elif is_running:
            any_running = True
            status_label = f"⏳ <t:{ready_unix}:R> (<t:{ready_unix}:t>)"
        else:
            status_label = "⏸️ Stopped"

        booster_tag = format_short_table_boosters(table_record)
        bush_tag = format_table_bush_summary(table_record)
        table_lines.append(
            f"**Table {table_record['table_number']}** — {status_label}\n"
            f"└ `{format_duration_text(cycle_seconds)}` ({booster_tag}) • {bush_tag}"
        )

    if any_ready:
        embed_color = discord.Color.green()
    elif any_running:
        embed_color = discord.Color.teal()
    else:
        embed_color = discord.Color.dark_grey()

    mode_label = "Shared Crew Farm" if farm_record["farm_mode"] == "crew" else "Personal Farm"
    channel_tag = f" | **Channel:** <#{farm_record['channel_id']}>" if farm_record.get("channel_id") else ""
    dashboard_embed = discord.Embed(
        title=f"🌿 {farm_record['farm_name']} — ROB RUN Grow Room",
        description=(
            f"**Mode:** {mode_label} | **Ping Target:** {build_ping_target_mention(farm_record)}{channel_tag}\n"
            "Pick a table in the dropdown below to toggle boosters (1 max each), Green/Purple/Gold bushes, or timer."
        ),
        color=embed_color,
    )

    tables_field_value = "\n".join(table_lines) if table_lines else "No tables yet — click **Add Table**."
    if len(tables_field_value) > 1020:
        tables_field_value = tables_field_value[:1017] + "..."

    dashboard_embed.add_field(
        name=f"🪴 Grow Tables ({len(table_records)}/{MAX_TABLES_PER_FARM})",
        value=tables_field_value,
        inline=False,
    )

    formula_label = "Speed" if farm_record["formula_mode"] == FORMULA_SPEED_MULTIPLIER else "Time-Reduction"
    warning_label = "ON" if farm_record["warning_five_minutes_enabled"] else "OFF"
    notoriety_text = f"+{farm_record['notoriety_bonus_percent']:g}%" if farm_record["notoriety_bonus_percent"] > 0 else "0%"

    if total_bushes > 0:
        room_profit_text = (
            f"**Total Bushes:** `{total_bushes}` | **Notoriety Bonus:** `{notoriety_text}`\n"
            f"**All-Tables Harvest (2–4 bags):** ${room_min_harvest:,} – ${room_max_harvest:,} (avg **${room_avg_harvest:,}**)\n"
            f"**Combined Est. Hourly (avg):** **${room_avg_hourly:,}/hr**\n"
            f"**Formula:** `{formula_label}` | **1-Min Harvest Warning:** `{warning_label}`"
        )
    else:
        room_profit_text = (
            "No bushes configured yet — select a table below and click **Bushes (Green/Purple/Gold)**.\n"
            f"**Formula:** `{formula_label}` | **Notoriety:** `{notoriety_text}` | **1-Min Harvest Warning:** `{warning_label}`"
        )

    dashboard_embed.add_field(
        name="💰 Room Profit & Settings",
        value=room_profit_text,
        inline=False,
    )

    total_harvests = farm_record["total_harvest_count"]
    cumulative_dollars = farm_record["estimated_cumulative_earnings"]
    if total_harvests > 0:
        last_harvester_name = farm_record["last_harvested_by_name"] or "Unknown"
        last_harvest_unix = farm_record["last_harvested_at_unix"]
        last_time_text = f"<t:{last_harvest_unix}:R>" if last_harvest_unix else "N/A"
        log_lines = [
            f"**Total Table Harvests:** `{total_harvests}` | **Est. Earned:** `${cumulative_dollars:,}`",
            f"**Last Harvested By:** {last_harvester_name} ({last_time_text})",
        ]
        if recent_harvest_entries:
            history_preview = []
            for entry in recent_harvest_entries[:3]:
                payout_note = f" (~${entry['estimated_payout']:,})" if entry["estimated_payout"] > 0 else ""
                table_num = entry.get("table_number", 1)
                history_preview.append(
                    f"• Table {table_num} by {entry['harvested_by_name']} <t:{entry['harvested_at_unix']}:R>{payout_note}"
                )
            log_lines.append("\n".join(history_preview))
        harvest_log_text = "\n".join(log_lines)
    else:
        harvest_log_text = "No harvests logged yet since creation or last wipe reset."

    dashboard_embed.add_field(
        name="📋 Harvest Log",
        value=harvest_log_text,
        inline=False,
    )

    dashboard_embed.set_footer(text=f"Farm ID #{farm_record['farm_id']} • ROB RUN Companion Timer")
    return dashboard_embed


def build_farm_dashboard_buttons(farm_record, table_records, current_unix_time=None):
    now_unix = int(time.time()) if current_unix_time is None else int(current_unix_time)
    farm_id = farm_record["farm_id"]
    is_speed_formula = farm_record["formula_mode"] == FORMULA_SPEED_MULTIPLIER
    warning_enabled = bool(farm_record["warning_five_minutes_enabled"])

    ready_count = 0
    select_options = []
    for table_record in table_records:
        is_running = bool(table_record["is_timer_running"]) and table_record["timer_ready_at_unix"] is not None
        if is_running and now_unix >= table_record["timer_ready_at_unix"]:
            ready_count += 1
            option_status = "READY!"
            option_emoji = "🟢"
        elif is_running:
            option_status = "Growing"
            option_emoji = "⏳"
        else:
            option_status = "Stopped"
            option_emoji = "⏸️"

        cycle_seconds = calculate_grow_cycle_seconds(
            fan_count=table_record["fan_count"],
            water_pump_count=table_record["water_pump_count"],
            uv_lamp_count=table_record["uv_lamp_count"],
            formula_mode=farm_record["formula_mode"],
            custom_duration_minutes=table_record["custom_duration_minutes"],
        )
        option_desc = f"{format_duration_text(cycle_seconds)} • {format_short_table_boosters(table_record)} • {format_table_bush_summary(table_record)}"
        select_options.append(
            discord.SelectOption(
                label=f"Table {table_record['table_number']} — {option_status}",
                value=str(table_record["table_id"]),
                description=option_desc[:100],
                emoji=option_emoji,
            )
        )

    dashboard_view = discord.ui.View(timeout=None)

    if select_options:
        dashboard_view.add_item(
            discord.ui.Select(
                placeholder="Select a table to edit boosters, bushes, or timer...",
                custom_id=f"robrun_select_table:{farm_id}",
                options=select_options[:MAX_TABLES_PER_FARM],
                row=0,
            )
        )

    harvest_button_label = f"Harvest All ({ready_count} Ready)" if ready_count > 0 else "Harvest All Tables"
    dashboard_view.add_item(
        discord.ui.Button(
            label=harvest_button_label,
            emoji="🌿",
            style=discord.ButtonStyle.success,
            custom_id=f"robrun_harvest_all:{farm_id}",
            row=1,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label="Start All",
            emoji="▶️",
            style=discord.ButtonStyle.primary,
            custom_id=f"robrun_start_all:{farm_id}",
            row=1,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label="Stop All",
            emoji="⏸️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_stop_all:{farm_id}",
            row=1,
        )
    )
    if len(table_records) < MAX_TABLES_PER_FARM:
        dashboard_view.add_item(
            discord.ui.Button(
                label=f"Add Table ({len(table_records)}/{MAX_TABLES_PER_FARM})",
                emoji="➕",
                style=discord.ButtonStyle.secondary,
                custom_id=f"robrun_add_table:{farm_id}",
                row=1,
            )
        )

    dashboard_view.add_item(
        discord.ui.Button(
            label="Formula: Speed" if is_speed_formula else "Formula: Reduction",
            emoji="📐",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_toggle_formula:{farm_id}",
            row=2,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label=f"1m Warn: {'ON' if warning_enabled else 'OFF'}",
            emoji="🔔",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_toggle_warning:{farm_id}",
            row=2,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label=f"Notoriety: {farm_record['notoriety_bonus_percent']:g}%",
            emoji="⭐",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_open_notoriety:{farm_id}",
            row=2,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label="Wipe Reset",
            emoji="🧹",
            style=discord.ButtonStyle.danger,
            custom_id=f"robrun_wipe_prompt:{farm_id}",
            row=2,
        )
    )

    return dashboard_view


def build_table_control_embed(farm_record, table_record, current_unix_time=None):
    now_unix = int(time.time()) if current_unix_time is None else int(current_unix_time)
    cycle_seconds = calculate_grow_cycle_seconds(
        fan_count=table_record["fan_count"],
        water_pump_count=table_record["water_pump_count"],
        uv_lamp_count=table_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=table_record["custom_duration_minutes"],
    )
    booster_summary = describe_active_boosters(
        fan_count=table_record["fan_count"],
        water_pump_count=table_record["water_pump_count"],
        uv_lamp_count=table_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=table_record["custom_duration_minutes"],
    )
    table_profit = calculate_farm_profit_estimates(
        uncommon_bush_count=table_record["uncommon_bush_count"],
        epic_bush_count=table_record["epic_bush_count"],
        legendary_bush_count=table_record["legendary_bush_count"],
        notoriety_bonus_percent=farm_record["notoriety_bonus_percent"],
        cycle_duration_seconds=cycle_seconds,
    )

    is_running = bool(table_record["is_timer_running"]) and table_record["timer_ready_at_unix"] is not None
    ready_unix = table_record["timer_ready_at_unix"]
    if is_running and now_unix >= ready_unix:
        status_text = f"🟢 **READY TO HARVEST!** (finished <t:{ready_unix}:R>)"
        embed_color = discord.Color.green()
    elif is_running:
        status_text = f"⏳ Ready **<t:{ready_unix}:R>** (at <t:{ready_unix}:t>)"
        embed_color = discord.Color.teal()
    else:
        status_text = "⏸️ Stopped"
        embed_color = discord.Color.blurple()

    table_embed = discord.Embed(
        title=f"🪴 {farm_record['farm_name']} — Table {table_record['table_number']}",
        description=(
            f"**Timer:** {status_text}\n"
            f"**Cycle Length:** `{format_duration_text(cycle_seconds)}`\n"
            f"**Boosters:** {booster_summary}\n"
            "Click **Fan**, **Water Pump**, or **UV Lamp** below to toggle On/Off (1 max each) for this table."
        ),
        color=embed_color,
    )

    if table_profit["total_bush_count"] > 0:
        bush_text = (
            f"**Bushes ({table_profit['total_bush_count']}/{MAX_BUSHES_PER_TABLE}):** {format_table_bush_summary(table_record)}\n"
            f"**Per Harvest (2–4 bags):** ${table_profit['minimum_harvest_dollars']:,} – ${table_profit['maximum_harvest_dollars']:,} "
            f"(avg **${table_profit['average_harvest_dollars']:,}**)\n"
            f"**Est. Hourly (avg):** **${table_profit['average_hourly_dollars']:,}/hr**"
        )
    else:
        bush_text = "No bushes set on this table yet — click **Bushes (Green/Purple/Gold)**."

    table_embed.add_field(name="💰 Table Profit", value=bush_text, inline=False)
    table_embed.set_footer(
        text=f"Table {table_record['table_number']} harvests: {table_record['total_harvest_count']} (~${table_record['estimated_cumulative_earnings']:,})"
    )
    return table_embed


def build_table_control_buttons(table_record, total_table_count):
    table_id = table_record["table_id"]
    table_number = table_record["table_number"]
    is_running = bool(table_record["is_timer_running"])
    fan_count = clamp_booster_count(table_record["fan_count"])
    pump_count = clamp_booster_count(table_record["water_pump_count"])
    uv_count = clamp_booster_count(table_record["uv_lamp_count"])
    has_custom_minutes = (
        table_record["custom_duration_minutes"] is not None
        and table_record["custom_duration_minutes"] > 0
    )

    control_view = discord.ui.View(timeout=None)

    control_view.add_item(
        discord.ui.Button(
            label=f"Harvest Table {table_number}",
            emoji="🌿",
            style=discord.ButtonStyle.success,
            custom_id=f"robrun_table_harvest:{table_id}",
            row=0,
        )
    )
    if is_running:
        control_view.add_item(
            discord.ui.Button(
                label=f"Stop Table {table_number}",
                emoji="⏸️",
                style=discord.ButtonStyle.secondary,
                custom_id=f"robrun_table_stop:{table_id}",
                row=0,
            )
        )
    else:
        control_view.add_item(
            discord.ui.Button(
                label=f"Start Table {table_number}",
                emoji="▶️",
                style=discord.ButtonStyle.primary,
                custom_id=f"robrun_table_start:{table_id}",
                row=0,
            )
        )
    control_view.add_item(
        discord.ui.Button(
            label="Sync Time",
            emoji="⏱️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_table_open_sync:{table_id}",
            row=0,
        )
    )

    control_view.add_item(
        discord.ui.Button(
            label=f"Fan (+{FAN_BOOST_PERCENT}%)" if fan_count > 0 else "Fan (Off)",
            emoji="🌀",
            style=discord.ButtonStyle.success if fan_count > 0 else discord.ButtonStyle.secondary,
            custom_id=f"robrun_table_cycle_fan:{table_id}",
            row=1,
        )
    )
    control_view.add_item(
        discord.ui.Button(
            label=f"Water Pump (+{WATER_PUMP_BOOST_PERCENT}%)" if pump_count > 0 else "Water Pump (Off)",
            emoji="💧",
            style=discord.ButtonStyle.success if pump_count > 0 else discord.ButtonStyle.secondary,
            custom_id=f"robrun_table_cycle_pump:{table_id}",
            row=1,
        )
    )
    control_view.add_item(
        discord.ui.Button(
            label=f"UV Lamp (+{UV_LAMP_BOOST_PERCENT}%)" if uv_count > 0 else "UV Lamp (Off)",
            emoji="🟣",
            style=discord.ButtonStyle.success if uv_count > 0 else discord.ButtonStyle.secondary,
            custom_id=f"robrun_table_cycle_uv:{table_id}",
            row=1,
        )
    )
    control_view.add_item(
        discord.ui.Button(
            label="Reset Boosters",
            emoji="🔄",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_table_reset_boosters:{table_id}",
            row=1,
        )
    )

    control_view.add_item(
        discord.ui.Button(
            label="Bushes (Green/Purple/Gold)",
            emoji="💰",
            style=discord.ButtonStyle.primary,
            custom_id=f"robrun_table_open_bushes:{table_id}",
            row=2,
        )
    )
    control_view.add_item(
        discord.ui.Button(
            label="Custom Mins",
            emoji="✏️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_table_open_custom:{table_id}",
            row=2,
        )
    )
    if has_custom_minutes:
        control_view.add_item(
            discord.ui.Button(
                label="Clear Custom",
                emoji="↩️",
                style=discord.ButtonStyle.danger,
                custom_id=f"robrun_table_clear_custom:{table_id}",
                row=2,
            )
        )
    if total_table_count > 1:
        control_view.add_item(
            discord.ui.Button(
                label="Remove Table",
                emoji="🗑️",
                style=discord.ButtonStyle.danger,
                custom_id=f"robrun_table_delete:{table_id}",
                row=2,
            )
        )

    return control_view


def build_room_ready_ping_buttons(farm_id):
    ping_view = discord.ui.View(timeout=None)
    ping_view.add_item(
        discord.ui.Button(
            label="Harvested All (Sync & Restart)",
            emoji="🌿",
            style=discord.ButtonStyle.success,
            custom_id=f"robrun_harvest_all_from_ping:{farm_id}",
            row=0,
        )
    )
    ping_view.add_item(
        discord.ui.Button(
            label="Stop All Tables",
            emoji="⏸️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_stop_all_from_ping:{farm_id}",
            row=0,
        )
    )
    return ping_view


def build_wipe_confirmation_buttons(farm_id):
    confirmation_view = discord.ui.View(timeout=None)
    confirmation_view.add_item(
        discord.ui.Button(
            label="Yes, Reset Stats & Stop All Tables",
            emoji="🧹",
            style=discord.ButtonStyle.danger,
            custom_id=f"robrun_wipe_confirm:{farm_id}",
            row=0,
        )
    )
    return confirmation_view


def build_test_alarm_buttons():
    test_view = discord.ui.View(timeout=None)
    test_view.add_item(
        discord.ui.Button(
            label="Test Confirmed (Dismiss)",
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id="robrun_dismiss_test_alarm:0",
            row=0,
        )
    )
    return test_view


def build_farm_help_embed():
    help_embed = discord.Embed(
        title="🌿 ROB RUN Weed Farm Timer — Command & Button Guide",
        description=(
            "Track **1–6 Grow Tables** per farm—each with its own boosters (1 Fan, 1 Pump, 1 UV max), "
            "Green/Purple/Gold bushes, countdown, and alerts.\n"
            "*Tip: `farm_name` and `table_number` are optional on most commands.*"
        ),
        color=discord.Color.green(),
    )

    help_embed.add_field(
        name="🛠️ Setup & Overview Commands",
        value=(
            "`/farm-create` — Create a Grow Room with 1–6 tables and assign a `@person` (or `@role`).\n"
            "`/farm-assign` — Assign or change a farm's `@person` ping target and dedicated `#channel`.\n"
            "`/farm-dashboard` — Post or move a farm's interactive dashboard to this channel.\n"
            "`/farm-stats` — View every farm in this server, or detailed table status & history for one farm.\n"
            "`/farm-errors` — View or clear recent bot error logs (server admins only).\n"
            "`/test-alarm` — Send a real test notification ping to this channel (default 10s delay) without touching farm stats.\n"
            "`/farm-help` — Show this command and button guide."
        ),
        inline=False,
    )

    help_embed.add_field(
        name="⏳ Timer & Maintenance Commands",
        value=(
            "`/farm-start` — Start one table (`table_number`) or all tables at their own booster speeds.\n"
            "`/farm-harvest` — Log a harvest and restart one table (`table_number`) or all ready/active tables.\n"
            "`/farm-stop` — Pause one table or all tables.\n"
            "`/farm-sync` — Sync exact remaining time (`14`, `14.5`, or `14:30`) on a table (default Table 1).\n"
            "`/farm-wipe` — Reset harvest stats & stop all tables after a server wipe (keeps tables, boosters & bushes).\n"
            "`/farm-delete` — Permanently delete a farm (owner or server admin only)."
        ),
        inline=False,
    )

    help_embed.add_field(
        name="🎛️ Room Dashboard & Per-Table Controls",
        value=(
            "📋 **Table Dropdown** — Pick Table 1–6 to toggle **1 Fan / 1 Pump / 1 UV**, **Green/Purple/Gold bushes**, custom minutes, or harvest/sync it individually.\n"
            "🌿 **Harvest Ready / All**, ▶️ **Start All**, ⏸️ **Stop All**, ➕ **Add Table** — Fast room-wide actions.\n"
            "📐 **Formula**, ⭐ **Notoriety %**, 🔔 **1m Warn**, 🧹 **Wipe Reset** — Room-wide settings."
        ),
        inline=False,
    )

    help_embed.set_footer(text="ROB RUN Companion Timer • Per-table tracking (up to 6 tables × 6 bushes)")
    return help_embed


def build_error_logs_embed(error_log_entries):
    if not error_log_entries:
        return discord.Embed(
            title="🪵 Bot Error Logs",
            description="No errors recorded! Everything has been running cleanly.",
            color=discord.Color.green(),
        )

    logs_embed = discord.Embed(
        title=f"🪵 Recent Bot Error Logs (Last {len(error_log_entries)})",
        description="Run `/farm-errors clear_logs:True` to clear this list.",
        color=discord.Color.orange(),
    )
    for error_entry in error_log_entries[:8]:
        short_message = error_entry["error_message"].replace("```", "'''")
        if len(short_message) > 350:
            short_message = short_message[:347] + "..."
        logs_embed.add_field(
            name=f"#{error_entry['error_id']} • {error_entry['error_source']}",
            value=f"<t:{error_entry['occurred_at_unix']}:R>\n```{short_message}```",
            inline=False,
        )
    return logs_embed


class SyncTableRemainingTimeModal(discord.ui.Modal):
    def __init__(self, table_id, table_number, farm_name, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Sync Table {table_number} — {farm_name[:22]}")
        self.table_id = table_id
        self.on_submit_handler = on_submit_handler
        self.on_error_handler = on_error_handler
        self.remaining_time_input = discord.ui.TextInput(
            label="Time Remaining (minutes or mm:ss)",
            placeholder="Examples: 14, 14.5, or 14:30",
            required=True,
            max_length=12,
        )
        self.add_item(self.remaining_time_input)

    async def on_submit(self, discord_interaction):
        try:
            remaining_minutes = parse_minutes_input(self.remaining_time_input.value)
        except ValueError:
            await discord_interaction.response.send_message(
                "Please enter a valid positive time like `14`, `14.5`, or `14:30`.",
                ephemeral=True,
            )
            return

        if remaining_minutes > 1440:
            await discord_interaction.response.send_message(
                "Remaining time cannot exceed 1440 minutes (24 hours).",
                ephemeral=True,
            )
            return

        await self.on_submit_handler(discord_interaction, self.table_id, remaining_minutes)

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:SyncTableRemainingTimeModal", error_details)


class CustomTableCycleMinutesModal(discord.ui.Modal):
    def __init__(self, table_id, table_number, farm_name, current_custom_minutes, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Table {table_number} Cycle — {farm_name[:22]}")
        self.table_id = table_id
        self.on_submit_handler = on_submit_handler
        self.on_error_handler = on_error_handler
        default_text = ""
        if current_custom_minutes is not None and current_custom_minutes > 0:
            default_text = f"{current_custom_minutes:g}"

        self.custom_minutes_input = discord.ui.TextInput(
            label="Custom Cycle Minutes (blank to clear)",
            placeholder="Examples: 30, 45:36, or leave blank",
            default=default_text,
            required=False,
            max_length=12,
        )
        self.add_item(self.custom_minutes_input)

    async def on_submit(self, discord_interaction):
        raw_value = self.custom_minutes_input.value.strip()
        if raw_value == "" or raw_value == "0":
            await self.on_submit_handler(discord_interaction, self.table_id, None)
            return

        try:
            parsed_minutes = parse_minutes_input(raw_value)
        except ValueError:
            await discord_interaction.response.send_message(
                "Please enter a valid positive duration like `30`, `37.2`, or `45:36` (or leave blank to clear).",
                ephemeral=True,
            )
            return

        if parsed_minutes < 1 or parsed_minutes > 1440:
            await discord_interaction.response.send_message(
                "Custom cycle duration must be between 1 and 1440 minutes.",
                ephemeral=True,
            )
            return

        await self.on_submit_handler(discord_interaction, self.table_id, parsed_minutes)

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:CustomTableCycleMinutesModal", error_details)


class TableBushesSetupModal(discord.ui.Modal):
    def __init__(self, table_record, farm_name, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Table {table_record['table_number']} Bushes — {farm_name[:20]}")
        self.table_id = table_record["table_id"]
        self.on_submit_handler = on_submit_handler
        self.on_error_handler = on_error_handler

        self.uncommon_count_input = discord.ui.TextInput(
            label="Green / Uncommon Bushes ($4k/bag)",
            default=str(table_record["uncommon_bush_count"]),
            required=True,
            max_length=2,
        )
        self.epic_count_input = discord.ui.TextInput(
            label="Purple / Epic Bushes ($6k/bag)",
            default=str(table_record["epic_bush_count"]),
            required=True,
            max_length=2,
        )
        self.legendary_count_input = discord.ui.TextInput(
            label="Gold / Legendary Bushes ($8k/bag)",
            default=str(table_record["legendary_bush_count"]),
            required=True,
            max_length=2,
        )

        self.add_item(self.uncommon_count_input)
        self.add_item(self.epic_count_input)
        self.add_item(self.legendary_count_input)

    async def on_submit(self, discord_interaction):
        try:
            uncommon_count = int(self.uncommon_count_input.value.strip())
            epic_count = int(self.epic_count_input.value.strip())
            legendary_count = int(self.legendary_count_input.value.strip())
        except ValueError:
            await discord_interaction.response.send_message(
                "Please enter whole numbers (0–6) for Green, Purple, and Gold bushes.",
                ephemeral=True,
            )
            return

        if uncommon_count < 0 or epic_count < 0 or legendary_count < 0:
            await discord_interaction.response.send_message(
                "Bush counts cannot be negative.",
                ephemeral=True,
            )
            return

        if (uncommon_count + epic_count + legendary_count) > MAX_BUSHES_PER_TABLE:
            await discord_interaction.response.send_message(
                f"Each Grow Table holds up to {MAX_BUSHES_PER_TABLE} bushes total (Green + Purple + Gold <= {MAX_BUSHES_PER_TABLE}).",
                ephemeral=True,
            )
            return

        await self.on_submit_handler(
            discord_interaction,
            self.table_id,
            uncommon_count,
            epic_count,
            legendary_count,
        )

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:TableBushesSetupModal", error_details)


class RoomNotorietyModal(discord.ui.Modal):
    def __init__(self, farm_record, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Notoriety Bonus — {farm_record['farm_name'][:24]}")
        self.farm_id = farm_record["farm_id"]
        self.on_submit_handler = on_submit_handler
        self.on_error_handler = on_error_handler

        self.notoriety_bonus_input = discord.ui.TextInput(
            label="Notoriety Price Bonus % (0 = base)",
            default=f"{farm_record['notoriety_bonus_percent']:g}",
            required=True,
            max_length=6,
        )
        self.add_item(self.notoriety_bonus_input)

    async def on_submit(self, discord_interaction):
        try:
            notoriety_bonus = float(self.notoriety_bonus_input.value.strip())
        except ValueError:
            await discord_interaction.response.send_message(
                "Please enter a valid number for Notoriety Bonus % (e.g., 0, 10, 25).",
                ephemeral=True,
            )
            return

        if not math.isfinite(notoriety_bonus) or notoriety_bonus < 0 or notoriety_bonus > 500:
            await discord_interaction.response.send_message(
                "Notoriety bonus must be between 0 and 500%.",
                ephemeral=True,
            )
            return

        await self.on_submit_handler(discord_interaction, self.farm_id, notoriety_bonus)

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:RoomNotorietyModal", error_details)
