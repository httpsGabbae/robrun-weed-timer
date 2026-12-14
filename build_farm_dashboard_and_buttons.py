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
    return f"<@{farm_record['owner_user_id']}>"


def build_farm_dashboard_embed(farm_record, recent_harvest_entries, current_unix_time=None):
    now_unix = int(time.time()) if current_unix_time is None else int(current_unix_time)

    cycle_seconds = calculate_grow_cycle_seconds(
        fan_count=farm_record["fan_count"],
        water_pump_count=farm_record["water_pump_count"],
        uv_lamp_count=farm_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=farm_record["custom_duration_minutes"],
    )

    is_running = bool(farm_record["is_timer_running"]) and farm_record["timer_ready_at_unix"] is not None
    ready_unix = farm_record["timer_ready_at_unix"]

    if is_running and now_unix >= ready_unix:
        embed_color = discord.Color.green()
        countdown_text = f"**READY TO HARVEST!**\nFinished <t:{ready_unix}:R> (<t:{ready_unix}:t>)"
    elif is_running:
        embed_color = discord.Color.teal()
        countdown_text = f"Ready **<t:{ready_unix}:R>** (at <t:{ready_unix}:t>)"
    else:
        embed_color = discord.Color.dark_grey()
        countdown_text = "Stopped — click **Start** or **Harvested (Restart)** to begin."

    mode_label = "Shared Crew Farm" if farm_record["farm_mode"] == "crew" else "Personal Farm"
    dashboard_embed = discord.Embed(
        title=f"🌿 {farm_record['farm_name']} — ROB RUN Weed Farm",
        description=f"**Mode:** {mode_label} | **Ping Target:** {build_ping_target_mention(farm_record)}",
        color=embed_color,
    )

    dashboard_embed.add_field(
        name="⏳ Timer Status",
        value=countdown_text,
        inline=False,
    )

    booster_description = describe_active_boosters(
        fan_count=farm_record["fan_count"],
        water_pump_count=farm_record["water_pump_count"],
        uv_lamp_count=farm_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=farm_record["custom_duration_minutes"],
    )
    warning_label = "ON" if farm_record["warning_five_minutes_enabled"] else "OFF"

    dashboard_embed.add_field(
        name="⚙️ Cycle & Boosters",
        value=(
            f"**Cycle Length:** `{format_duration_text(cycle_seconds)}`\n"
            f"**Setup:** {booster_description}\n"
            f"**5-Min Heads-Up:** `{warning_label}`"
        ),
        inline=False,
    )

    profit_estimates = calculate_farm_profit_estimates(
        uncommon_bush_count=farm_record["uncommon_bush_count"],
        epic_bush_count=farm_record["epic_bush_count"],
        legendary_bush_count=farm_record["legendary_bush_count"],
        notoriety_bonus_percent=farm_record["notoriety_bonus_percent"],
        cycle_duration_seconds=cycle_seconds,
    )

    if profit_estimates["total_bush_count"] > 0:
        bush_parts = []
        if farm_record["legendary_bush_count"] > 0:
            bush_parts.append(f"{farm_record['legendary_bush_count']} Legendary")
        if farm_record["epic_bush_count"] > 0:
            bush_parts.append(f"{farm_record['epic_bush_count']} Epic")
        if farm_record["uncommon_bush_count"] > 0:
            bush_parts.append(f"{farm_record['uncommon_bush_count']} Uncommon")

        bonus_note = ""
        if farm_record["notoriety_bonus_percent"] > 0:
            bonus_note = f" (+{farm_record['notoriety_bonus_percent']:g}% notoriety)"

        profit_text = (
            f"**Bushes ({profit_estimates['total_bush_count']}):** {', '.join(bush_parts)}{bonus_note}\n"
            f"**Per Harvest (2–4 bags):** "
            f"${profit_estimates['minimum_harvest_dollars']:,} – ${profit_estimates['maximum_harvest_dollars']:,} "
            f"(avg **${profit_estimates['average_harvest_dollars']:,}**)\n"
            f"**Est. Hourly (avg):** **${profit_estimates['average_hourly_dollars']:,}/hr**"
        )
    else:
        profit_text = "Not configured yet — click **Profit Setup** to enter your bush counts."

    dashboard_embed.add_field(
        name="💰 Profit Estimate",
        value=profit_text,
        inline=False,
    )

    total_harvests = farm_record["total_harvest_count"]
    cumulative_dollars = farm_record["estimated_cumulative_earnings"]
    if total_harvests > 0:
        last_harvester_name = farm_record["last_harvested_by_name"] or "Unknown"
        last_harvest_unix = farm_record["last_harvested_at_unix"]
        last_time_text = f"<t:{last_harvest_unix}:R>" if last_harvest_unix else "N/A"
        log_lines = [
            f"**Total Harvests:** `{total_harvests}` | **Est. Earned:** `${cumulative_dollars:,}`",
            f"**Last Harvested By:** {last_harvester_name} ({last_time_text})",
        ]
        if recent_harvest_entries:
            history_preview = []
            for entry in recent_harvest_entries[:3]:
                payout_note = f" (~${entry['estimated_payout']:,})" if entry["estimated_payout"] > 0 else ""
                history_preview.append(
                    f"• {entry['harvested_by_name']} <t:{entry['harvested_at_unix']}:R>{payout_note}"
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


def build_farm_dashboard_buttons(farm_record):
    farm_id = farm_record["farm_id"]
    is_running = bool(farm_record["is_timer_running"])
    warning_enabled = bool(farm_record["warning_five_minutes_enabled"])

    dashboard_view = discord.ui.View(timeout=None)

    dashboard_view.add_item(
        discord.ui.Button(
            label="Harvested (Restart)",
            emoji="🌿",
            style=discord.ButtonStyle.success,
            custom_id=f"robrun_harvest:{farm_id}",
            row=0,
        )
    )

    if is_running:
        dashboard_view.add_item(
            discord.ui.Button(
                label="Stop Timer",
                emoji="⏸️",
                style=discord.ButtonStyle.secondary,
                custom_id=f"robrun_stop:{farm_id}",
                row=0,
            )
        )
    else:
        dashboard_view.add_item(
            discord.ui.Button(
                label="Start Timer",
                emoji="▶️",
                style=discord.ButtonStyle.primary,
                custom_id=f"robrun_start:{farm_id}",
                row=0,
            )
        )

    dashboard_view.add_item(
        discord.ui.Button(
            label="Sync Time",
            emoji="⏱️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_open_sync:{farm_id}",
            row=0,
        )
    )

    dashboard_view.add_item(
        discord.ui.Button(
            label="Boosters & Formula",
            emoji="⚙️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_open_boosters:{farm_id}",
            row=1,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label="Profit Setup",
            emoji="💰",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_open_profit:{farm_id}",
            row=1,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label=f"5m Warn: {'ON' if warning_enabled else 'OFF'}",
            emoji="🔔",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_toggle_warning:{farm_id}",
            row=1,
        )
    )
    dashboard_view.add_item(
        discord.ui.Button(
            label="Wipe Reset",
            emoji="🧹",
            style=discord.ButtonStyle.danger,
            custom_id=f"robrun_wipe_prompt:{farm_id}",
            row=1,
        )
    )

    return dashboard_view


def build_ready_ping_buttons(farm_id):
    ping_view = discord.ui.View(timeout=None)
    ping_view.add_item(
        discord.ui.Button(
            label="Harvested (Restart Timer)",
            emoji="🌿",
            style=discord.ButtonStyle.success,
            custom_id=f"robrun_harvest_from_ping:{farm_id}",
            row=0,
        )
    )
    ping_view.add_item(
        discord.ui.Button(
            label="Stop Timer",
            emoji="⏸️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_stop_from_ping:{farm_id}",
            row=0,
        )
    )
    return ping_view


def build_booster_settings_embed(farm_record):
    cycle_seconds = calculate_grow_cycle_seconds(
        fan_count=farm_record["fan_count"],
        water_pump_count=farm_record["water_pump_count"],
        uv_lamp_count=farm_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=farm_record["custom_duration_minutes"],
    )
    booster_summary = describe_active_boosters(
        fan_count=farm_record["fan_count"],
        water_pump_count=farm_record["water_pump_count"],
        uv_lamp_count=farm_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=farm_record["custom_duration_minutes"],
    )

    settings_embed = discord.Embed(
        title=f"⚙️ Boosters & Formula — {farm_record['farm_name']}",
        description=(
            f"**Current Cycle Length:** `{format_duration_text(cycle_seconds)}`\n"
            f"**Active Config:** {booster_summary}\n\n"
            "Click **Fans**, **Pumps**, or **UV Lamps** to add `+1` per table (cycles `0 → 1 → 2 → 3 → 0`).\n"
            "Changes save immediately and apply on your next **Start** or **Harvested** click "
            "(use **Sync Time** to adjust an already-running countdown)."
        ),
        color=discord.Color.blurple(),
    )
    return settings_embed


def build_booster_settings_buttons(farm_record):
    farm_id = farm_record["farm_id"]
    fan_count = clamp_booster_count(farm_record["fan_count"])
    water_pump_count = clamp_booster_count(farm_record["water_pump_count"])
    uv_lamp_count = clamp_booster_count(farm_record["uv_lamp_count"])
    is_speed_formula = farm_record["formula_mode"] == FORMULA_SPEED_MULTIPLIER
    has_custom_minutes = (
        farm_record["custom_duration_minutes"] is not None
        and farm_record["custom_duration_minutes"] > 0
    )

    settings_view = discord.ui.View(timeout=None)
    settings_view.add_item(
        discord.ui.Button(
            label=f"Fans: {fan_count}/{MAX_BOOSTERS_PER_TYPE} (+{fan_count * FAN_BOOST_PERCENT}%)",
            emoji="🌀",
            style=discord.ButtonStyle.success if fan_count > 0 else discord.ButtonStyle.secondary,
            custom_id=f"robrun_toggle_fan:{farm_id}",
            row=0,
        )
    )
    settings_view.add_item(
        discord.ui.Button(
            label=f"Pumps: {water_pump_count}/{MAX_BOOSTERS_PER_TYPE} (+{water_pump_count * WATER_PUMP_BOOST_PERCENT}%)",
            emoji="💧",
            style=discord.ButtonStyle.success if water_pump_count > 0 else discord.ButtonStyle.secondary,
            custom_id=f"robrun_toggle_pump:{farm_id}",
            row=0,
        )
    )
    settings_view.add_item(
        discord.ui.Button(
            label=f"UV Lamps: {uv_lamp_count}/{MAX_BOOSTERS_PER_TYPE} (+{uv_lamp_count * UV_LAMP_BOOST_PERCENT}%)",
            emoji="🟣",
            style=discord.ButtonStyle.success if uv_lamp_count > 0 else discord.ButtonStyle.secondary,
            custom_id=f"robrun_toggle_uv:{farm_id}",
            row=0,
        )
    )
    settings_view.add_item(
        discord.ui.Button(
            label="Formula: Speed" if is_speed_formula else "Formula: Reduction",
            emoji="📐",
            style=discord.ButtonStyle.primary,
            custom_id=f"robrun_toggle_formula:{farm_id}",
            row=1,
        )
    )
    settings_view.add_item(
        discord.ui.Button(
            label="Set Custom Minutes",
            emoji="✏️",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_open_custom_minutes:{farm_id}",
            row=1,
        )
    )
    settings_view.add_item(
        discord.ui.Button(
            label="Reset Boosters",
            emoji="🔄",
            style=discord.ButtonStyle.secondary,
            custom_id=f"robrun_reset_boosters:{farm_id}",
            row=1,
        )
    )
    if has_custom_minutes:
        settings_view.add_item(
            discord.ui.Button(
                label="Clear Custom Timer",
                emoji="↩️",
                style=discord.ButtonStyle.danger,
                custom_id=f"robrun_clear_custom_minutes:{farm_id}",
                row=1,
            )
        )
    return settings_view


def build_wipe_confirmation_buttons(farm_id):
    confirmation_view = discord.ui.View(timeout=None)
    confirmation_view.add_item(
        discord.ui.Button(
            label="Yes, Reset Stats & Stop Timer",
            emoji="🧹",
            style=discord.ButtonStyle.danger,
            custom_id=f"robrun_wipe_confirm:{farm_id}",
            row=0,
        )
    )
    return confirmation_view


def build_farm_help_embed():
    help_embed = discord.Embed(
        title="🌿 ROB RUN Weed Farm Timer — Command & Button Guide",
        description=(
            "Track whole-room grow timers, boosters, harvest logs, and profit estimates.\n"
            "*Tip: On most commands, `farm_name` is optional if your server/channel only has one farm.*"
        ),
        color=discord.Color.green(),
    )

    help_embed.add_field(
        name="🛠️ Setup & Overview Commands",
        value=(
            "`/farm-create` — Create a **personal** (`@you`) or shared **crew** (`@role`) farm and post its live dashboard.\n"
            "`/farm-dashboard` — Post or move a farm's interactive button dashboard to this channel.\n"
            "`/farm-stats` — View every farm in this server, or detailed harvest history for one farm.\n"
            "`/farm-errors` — View or clear recent bot error logs (server admins only).\n"
            "`/farm-help` — Show this command and button guide."
        ),
        inline=False,
    )

    help_embed.add_field(
        name="⏳ Timer & Maintenance Commands",
        value=(
            "`/farm-start` — Start or restart a grow countdown without logging a harvest.\n"
            "`/farm-harvest` — Log a harvest (+profit & harvester name) and immediately restart the next cycle.\n"
            "`/farm-stop` — Pause/stop an active countdown.\n"
            "`/farm-sync` — Sync an in-progress timer by exact time remaining (`14`, `14.5`, or `14:30`).\n"
            "`/farm-wipe` — Reset harvest stats & stop the timer after a server wipe (keeps boosters & bushes).\n"
            "`/farm-delete` — Permanently delete a farm (owner or server admin only)."
        ),
        inline=False,
    )

    help_embed.add_field(
        name="🎛️ Dashboard & Ping Buttons",
        value=(
            "🌿 **Harvested (Restart)** — Logs the harvest and restarts the countdown (also on ready pings).\n"
            "▶️ **Start** / ⏸️ **Stop Timer** — Start or pause without logging a harvest.\n"
            "⏱️ **Sync Time** — Set exact remaining time mid-cycle.\n"
            "⚙️ **Boosters & Formula** — Add 0–3 Fans (+12% each), 0–3 Pumps (+14% each), 0–3 UV Lamps (+24% each), switch formula, or set custom minutes.\n"
            "💰 **Profit Setup** — Enter Uncommon/Epic/Legendary bush counts & Notoriety %.\n"
            "🔔 **5m Warn** — Toggle the 5-minute heads-up ping. | 🧹 **Wipe Reset** — Clear season stats."
        ),
        inline=False,
    )

    help_embed.set_footer(text="ROB RUN Companion Timer • 100% standalone Discord bot")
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


class SyncRemainingTimeModal(discord.ui.Modal):
    def __init__(self, farm_id, farm_name, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Sync Time — {farm_name[:30]}")
        self.farm_id = farm_id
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

        await self.on_submit_handler(discord_interaction, self.farm_id, remaining_minutes)

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:SyncRemainingTimeModal", error_details)


class CustomCycleMinutesModal(discord.ui.Modal):
    def __init__(self, farm_id, farm_name, current_custom_minutes, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Custom Cycle — {farm_name[:28]}")
        self.farm_id = farm_id
        self.on_submit_handler = on_submit_handler
        self.on_error_handler = on_error_handler
        default_text = ""
        if current_custom_minutes is not None and current_custom_minutes > 0:
            default_text = f"{current_custom_minutes:g}"

        self.custom_minutes_input = discord.ui.TextInput(
            label="Custom Cycle Minutes (leave blank to clear)",
            placeholder="Examples: 30, 37.2, or 45:36",
            default=default_text,
            required=False,
            max_length=12,
        )
        self.add_item(self.custom_minutes_input)

    async def on_submit(self, discord_interaction):
        raw_value = self.custom_minutes_input.value.strip()
        if raw_value == "" or raw_value == "0":
            await self.on_submit_handler(discord_interaction, self.farm_id, None)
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

        await self.on_submit_handler(discord_interaction, self.farm_id, parsed_minutes)

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:CustomCycleMinutesModal", error_details)


class ProfitSetupModal(discord.ui.Modal):
    def __init__(self, farm_record, on_submit_handler, on_error_handler=None):
        super().__init__(title=f"Profit Setup — {farm_record['farm_name'][:28]}")
        self.farm_id = farm_record["farm_id"]
        self.on_submit_handler = on_submit_handler
        self.on_error_handler = on_error_handler

        self.uncommon_count_input = discord.ui.TextInput(
            label="Uncommon Bushes ($4,000/bag)",
            default=str(farm_record["uncommon_bush_count"]),
            required=True,
            max_length=4,
        )
        self.epic_count_input = discord.ui.TextInput(
            label="Epic Bushes ($6,000/bag)",
            default=str(farm_record["epic_bush_count"]),
            required=True,
            max_length=4,
        )
        self.legendary_count_input = discord.ui.TextInput(
            label="Legendary Bushes ($8,000/bag)",
            default=str(farm_record["legendary_bush_count"]),
            required=True,
            max_length=4,
        )
        self.notoriety_bonus_input = discord.ui.TextInput(
            label="Notoriety Bonus % (0 for base price)",
            default=f"{farm_record['notoriety_bonus_percent']:g}",
            required=True,
            max_length=6,
        )

        self.add_item(self.uncommon_count_input)
        self.add_item(self.epic_count_input)
        self.add_item(self.legendary_count_input)
        self.add_item(self.notoriety_bonus_input)

    async def on_submit(self, discord_interaction):
        try:
            uncommon_count = int(self.uncommon_count_input.value.strip())
            epic_count = int(self.epic_count_input.value.strip())
            legendary_count = int(self.legendary_count_input.value.strip())
            notoriety_bonus = float(self.notoriety_bonus_input.value.strip())
        except ValueError:
            await discord_interaction.response.send_message(
                "Please enter whole numbers for bush counts and a number for notoriety %.",
                ephemeral=True,
            )
            return

        if (
            not math.isfinite(notoriety_bonus)
            or uncommon_count < 0
            or epic_count < 0
            or legendary_count < 0
            or notoriety_bonus < 0
        ):
            await discord_interaction.response.send_message(
                "Bush counts and notoriety bonus cannot be negative.",
                ephemeral=True,
            )
            return

        if (uncommon_count + epic_count + legendary_count) > 200 or notoriety_bonus > 500:
            await discord_interaction.response.send_message(
                "Please enter realistic bush counts (max 200) and notoriety bonus (max 500%).",
                ephemeral=True,
            )
            return

        await self.on_submit_handler(
            discord_interaction,
            self.farm_id,
            uncommon_count,
            epic_count,
            legendary_count,
            notoriety_bonus,
        )

    async def on_error(self, discord_interaction, error_details):
        if self.on_error_handler is not None:
            await self.on_error_handler(discord_interaction, "modal:ProfitSetupModal", error_details)
