import os
import sqlite3
import time
import traceback
from typing import Literal, Optional

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from build_farm_dashboard_and_buttons import (
    CustomCycleMinutesModal,
    ProfitSetupModal,
    SyncRemainingTimeModal,
    build_booster_settings_buttons,
    build_booster_settings_embed,
    build_error_logs_embed,
    build_farm_dashboard_buttons,
    build_farm_dashboard_embed,
    build_farm_help_embed,
    build_ping_target_mention,
    build_ready_ping_buttons,
    build_wipe_confirmation_buttons,
    parse_minutes_input,
)
from calculate_grow_cycle_and_profit_estimates import (
    FIVE_MINUTE_WARNING_SECONDS,
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    MAX_BOOSTERS_PER_TYPE,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    clamp_booster_count,
    format_duration_text,
)
from manage_farm_timer_sqlite_database import (
    clear_bot_error_logs,
    create_weed_farm,
    delete_weed_farm,
    find_farm_by_id,
    find_farm_by_name,
    initialize_farm_database,
    list_farms_in_guild,
    list_recent_bot_error_logs,
    list_recent_harvest_entries,
    list_running_farms,
    record_bot_error_log,
    record_farm_harvest_and_restart,
    reset_farm_stats_for_wipe,
    resolve_database_file_path,
    update_farm_fields,
)


load_dotenv()

DATABASE_FILE_PATH = resolve_database_file_path()
initialize_farm_database(DATABASE_FILE_PATH)

DISCORD_INTENTS = discord.Intents.default()
bot_client = discord.Client(intents=DISCORD_INTENTS)
slash_command_tree = app_commands.CommandTree(bot_client)
has_synced_slash_commands = False


def capture_and_store_bot_error(error_source, error_details):
    formatted_traceback = "".join(
        traceback.format_exception(type(error_details), error_details, error_details.__traceback__)
    )
    bot_token_value = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if bot_token_value:
        formatted_traceback = formatted_traceback.replace(bot_token_value, "[REDACTED_TOKEN]")

    print(f"[ERROR] {error_source}:\n{formatted_traceback}")
    summary_lines = [line.strip() for line in formatted_traceback.splitlines() if line.strip()]
    concise_summary = f"{type(error_details).__name__}: {error_details}"
    if len(summary_lines) >= 2:
        concise_summary = f"{concise_summary}\n{summary_lines[-2]}"
    if bot_token_value:
        concise_summary = concise_summary.replace(bot_token_value, "[REDACTED_TOKEN]")

    try:
        record_bot_error_log(
            database_file_path=DATABASE_FILE_PATH,
            error_source=error_source,
            error_message=concise_summary,
            occurred_at_unix=int(time.time()),
        )
    except Exception as storage_error:
        print(f"[ERROR] Failed to write bot_error_logs: {storage_error}")


async def send_interaction_error_reply(discord_interaction, error_source, error_details):
    capture_and_store_bot_error(error_source, error_details)
    user_notice = (
        f"⚠️ Something went wrong (`{type(error_details).__name__}`). "
        "Server admins can run `/farm-errors` to inspect the full log."
    )
    try:
        if not discord_interaction.response.is_done():
            await discord_interaction.response.send_message(user_notice, ephemeral=True)
        else:
            await discord_interaction.followup.send(user_notice, ephemeral=True)
    except discord.HTTPException:
        pass


def can_user_control_farm(discord_interaction, farm_record):
    if farm_record["farm_mode"] == "crew":
        return True
    if discord_interaction.user.id == farm_record["owner_user_id"]:
        return True
    if getattr(discord_interaction.user.guild_permissions, "manage_guild", False):
        return True
    return False


def can_user_administer_farm(discord_interaction, farm_record):
    if discord_interaction.user.id == farm_record["owner_user_id"]:
        return True
    if getattr(discord_interaction.user.guild_permissions, "manage_guild", False):
        return True
    return False


def resolve_farm_from_command(guild_id, channel_id, user_id, requested_farm_name):
    if guild_id is None:
        return None
    if requested_farm_name:
        return find_farm_by_name(DATABASE_FILE_PATH, guild_id, requested_farm_name)

    guild_farms = list_farms_in_guild(DATABASE_FILE_PATH, guild_id)
    if len(guild_farms) == 1:
        return guild_farms[0]

    channel_farms = [farm for farm in guild_farms if farm["channel_id"] == channel_id]
    if len(channel_farms) == 1:
        return channel_farms[0]

    owned_farms = [farm for farm in guild_farms if farm["owner_user_id"] == user_id]
    if len(owned_farms) == 1:
        return owned_farms[0]

    return None


async def fetch_text_channel(channel_id):
    cached_channel = bot_client.get_channel(channel_id)
    if cached_channel is not None:
        return cached_channel
    try:
        return await bot_client.fetch_channel(channel_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


async def refresh_farm_dashboard_message(farm_record):
    dashboard_channel_id = farm_record["dashboard_channel_id"]
    dashboard_message_id = farm_record["dashboard_message_id"]
    if not dashboard_channel_id or not dashboard_message_id:
        return

    dashboard_channel = await fetch_text_channel(dashboard_channel_id)
    if dashboard_channel is None:
        return

    recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_record["farm_id"])
    updated_embed = build_farm_dashboard_embed(farm_record, recent_entries)
    updated_buttons = build_farm_dashboard_buttons(farm_record)

    try:
        dashboard_message = await dashboard_channel.fetch_message(dashboard_message_id)
        await dashboard_message.edit(embed=updated_embed, view=updated_buttons)
    except discord.NotFound:
        update_farm_fields(
            DATABASE_FILE_PATH,
            farm_record["farm_id"],
            {"dashboard_channel_id": None, "dashboard_message_id": None},
        )
    except (discord.Forbidden, discord.HTTPException):
        pass


def compute_farm_cycle_and_average_payout(farm_record):
    cycle_seconds = calculate_grow_cycle_seconds(
        fan_count=farm_record["fan_count"],
        water_pump_count=farm_record["water_pump_count"],
        uv_lamp_count=farm_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=farm_record["custom_duration_minutes"],
    )
    profit_estimates = calculate_farm_profit_estimates(
        uncommon_bush_count=farm_record["uncommon_bush_count"],
        epic_bush_count=farm_record["epic_bush_count"],
        legendary_bush_count=farm_record["legendary_bush_count"],
        notoriety_bonus_percent=farm_record["notoriety_bonus_percent"],
        cycle_duration_seconds=cycle_seconds,
    )
    return cycle_seconds, profit_estimates["average_harvest_dollars"]


async def autocomplete_farm_name(discord_interaction, current_text):
    if discord_interaction.guild_id is None:
        return []
    guild_farms = list_farms_in_guild(DATABASE_FILE_PATH, discord_interaction.guild_id)
    lowered_filter = current_text.lower()
    matching_choices = []
    for farm_record in guild_farms:
        if lowered_filter in farm_record["farm_name"].lower():
            matching_choices.append(
                app_commands.Choice(name=farm_record["farm_name"], value=farm_record["farm_name"])
            )
    return matching_choices[:25]


async def handle_sync_modal_submission(discord_interaction, farm_id, remaining_minutes):
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or an admin) can edit it.",
            ephemeral=True,
        )
        return

    current_unix_time = int(time.time())
    remaining_seconds = max(1, int(round(remaining_minutes * 60)))
    next_ready_unix = current_unix_time + remaining_seconds
    skip_five_minute_warning = 1 if remaining_seconds <= FIVE_MINUTE_WARNING_SECONDS else 0

    updated_farm = update_farm_fields(
        DATABASE_FILE_PATH,
        farm_id,
        {
            "is_timer_running": 1,
            "timer_started_at_unix": current_unix_time,
            "timer_ready_at_unix": next_ready_unix,
            "five_minute_warning_sent": skip_five_minute_warning,
            "ready_alert_sent": 0,
        },
    )
    await discord_interaction.response.send_message(
        f"⏱️ Synced **{updated_farm['farm_name']}** — ready <t:{next_ready_unix}:R> (at <t:{next_ready_unix}:t>).",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(updated_farm)


async def handle_custom_minutes_modal_submission(discord_interaction, farm_id, custom_minutes):
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or an admin) can edit it.",
            ephemeral=True,
        )
        return

    updated_farm = update_farm_fields(
        DATABASE_FILE_PATH,
        farm_id,
        {"custom_duration_minutes": custom_minutes},
    )
    if custom_minutes is None:
        confirmation_text = f"↩️ Cleared custom duration for **{updated_farm['farm_name']}** — back to booster presets."
    else:
        cycle_seconds, _ = compute_farm_cycle_and_average_payout(updated_farm)
        confirmation_text = (
            f"✏️ Custom cycle for **{updated_farm['farm_name']}** set to "
            f"`{format_duration_text(cycle_seconds)}` (applies on next Start or Harvest)."
        )

    await discord_interaction.response.send_message(confirmation_text, ephemeral=True)
    await refresh_farm_dashboard_message(updated_farm)


async def handle_profit_modal_submission(
    discord_interaction,
    farm_id,
    uncommon_count,
    epic_count,
    legendary_count,
    notoriety_bonus,
):
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or an admin) can edit it.",
            ephemeral=True,
        )
        return

    updated_farm = update_farm_fields(
        DATABASE_FILE_PATH,
        farm_id,
        {
            "uncommon_bush_count": uncommon_count,
            "epic_bush_count": epic_count,
            "legendary_bush_count": legendary_count,
            "notoriety_bonus_percent": notoriety_bonus,
        },
    )
    _, average_payout = compute_farm_cycle_and_average_payout(updated_farm)
    await discord_interaction.response.send_message(
        f"💰 Updated profit setup for **{updated_farm['farm_name']}** (avg **${average_payout:,}** per harvest).",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(updated_farm)


@slash_command_tree.command(name="farm-create", description="Create a new ROB RUN weed farm timer and post its dashboard.")
@app_commands.describe(
    farm_name="Short unique name for this farm (e.g., Crew Base, Doru Room)",
    farm_mode="Personal (only you control & get pinged) or Crew (squad shares controls)",
    ping_role="Optional @role to ping on alerts for a shared Crew farm",
)
async def slash_farm_create(
    discord_interaction: discord.Interaction,
    farm_name: str,
    farm_mode: Literal["personal", "crew"] = "personal",
    ping_role: Optional[discord.Role] = None,
):
    if discord_interaction.guild_id is None or discord_interaction.channel_id is None:
        await discord_interaction.response.send_message("Run this command inside a server text channel.", ephemeral=True)
        return

    cleaned_name = farm_name.strip()
    if not cleaned_name or len(cleaned_name) > 40:
        await discord_interaction.response.send_message("Farm name must be between 1 and 40 characters.", ephemeral=True)
        return

    ping_role_id = ping_role.id if (farm_mode == "crew" and ping_role is not None) else None

    try:
        created_farm = create_weed_farm(
            database_file_path=DATABASE_FILE_PATH,
            guild_id=discord_interaction.guild_id,
            channel_id=discord_interaction.channel_id,
            farm_name=cleaned_name,
            farm_mode=farm_mode,
            owner_user_id=discord_interaction.user.id,
            ping_role_id=ping_role_id,
        )
    except sqlite3.IntegrityError:
        await discord_interaction.response.send_message(
            f"A farm named **{cleaned_name}** already exists in this server. Pick another name or use `/farm-dashboard`.",
            ephemeral=True,
        )
        return

    dashboard_embed = build_farm_dashboard_embed(created_farm, [])
    dashboard_buttons = build_farm_dashboard_buttons(created_farm)
    await discord_interaction.response.send_message(embed=dashboard_embed, view=dashboard_buttons)
    sent_message = await discord_interaction.original_response()

    update_farm_fields(
        DATABASE_FILE_PATH,
        created_farm["farm_id"],
        {
            "dashboard_channel_id": sent_message.channel.id,
            "dashboard_message_id": sent_message.id,
        },
    )


@slash_command_tree.command(name="farm-dashboard", description="Post (or move) the live button dashboard for a farm in this channel.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_dashboard(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message(
            "Farm not found. Specify `farm_name` or create one first with `/farm-create`.",
            ephemeral=True,
        )
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or an admin) can move its live dashboard.",
            ephemeral=True,
        )
        return

    recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_record["farm_id"])
    dashboard_embed = build_farm_dashboard_embed(farm_record, recent_entries)
    dashboard_buttons = build_farm_dashboard_buttons(farm_record)
    await discord_interaction.response.send_message(embed=dashboard_embed, view=dashboard_buttons)
    sent_message = await discord_interaction.original_response()

    update_farm_fields(
        DATABASE_FILE_PATH,
        farm_record["farm_id"],
        {
            "channel_id": sent_message.channel.id,
            "dashboard_channel_id": sent_message.channel.id,
            "dashboard_message_id": sent_message.id,
        },
    )


@slash_command_tree.command(name="farm-start", description="Start (or restart) a farm countdown without logging a harvest.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_start(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message("Farm not found. Pass `farm_name` or run `/farm-create`.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message("Only this personal farm's owner (or an admin) can control it.", ephemeral=True)
        return

    cycle_seconds, _ = compute_farm_cycle_and_average_payout(farm_record)
    current_unix_time = int(time.time())
    next_ready_unix = current_unix_time + cycle_seconds
    skip_five_minute_warning = 1 if cycle_seconds <= FIVE_MINUTE_WARNING_SECONDS else 0

    updated_farm = update_farm_fields(
        DATABASE_FILE_PATH,
        farm_record["farm_id"],
        {
            "is_timer_running": 1,
            "timer_started_at_unix": current_unix_time,
            "timer_ready_at_unix": next_ready_unix,
            "five_minute_warning_sent": skip_five_minute_warning,
            "ready_alert_sent": 0,
        },
    )
    await discord_interaction.response.send_message(
        f"▶️ Started **{updated_farm['farm_name']}** (`{format_duration_text(cycle_seconds)}`) — ready <t:{next_ready_unix}:R> (at <t:{next_ready_unix}:t>).",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(updated_farm)


@slash_command_tree.command(name="farm-harvest", description="Log a harvest and immediately restart the grow countdown.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_harvest(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message("Farm not found. Pass `farm_name` or run `/farm-create`.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message("Only this personal farm's owner (or an admin) can control it.", ephemeral=True)
        return

    cycle_seconds, average_payout = compute_farm_cycle_and_average_payout(farm_record)
    current_unix_time = int(time.time())
    next_ready_unix = current_unix_time + cycle_seconds

    updated_farm = record_farm_harvest_and_restart(
        database_file_path=DATABASE_FILE_PATH,
        farm_id=farm_record["farm_id"],
        harvested_by_user_id=discord_interaction.user.id,
        harvested_by_name=discord_interaction.user.display_name,
        current_unix_time=current_unix_time,
        next_ready_unix_time=next_ready_unix,
        estimated_payout=average_payout,
    )
    await discord_interaction.response.send_message(
        f"🌿 Logged harvest #{updated_farm['total_harvest_count']} for **{updated_farm['farm_name']}**! "
        f"Next harvest <t:{next_ready_unix}:R> (at <t:{next_ready_unix}:t>).",
    )
    await refresh_farm_dashboard_message(updated_farm)


@slash_command_tree.command(name="farm-stop", description="Stop/pause a farm's active countdown.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_stop(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message("Farm not found.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message("Only this personal farm's owner (or an admin) can control it.", ephemeral=True)
        return

    updated_farm = update_farm_fields(
        DATABASE_FILE_PATH,
        farm_record["farm_id"],
        {
            "is_timer_running": 0,
            "timer_started_at_unix": None,
            "timer_ready_at_unix": None,
            "five_minute_warning_sent": 0,
            "ready_alert_sent": 0,
        },
    )
    await discord_interaction.response.send_message(f"⏸️ Stopped timer for **{updated_farm['farm_name']}**.", ephemeral=True)
    await refresh_farm_dashboard_message(updated_farm)


@slash_command_tree.command(name="farm-sync", description="Sync an in-progress farm timer by entering exact time remaining.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
@app_commands.describe(time_remaining="Minutes remaining (e.g., 14, 14.5, or 14:30)")
async def slash_farm_sync(
    discord_interaction: discord.Interaction,
    time_remaining: str,
    farm_name: Optional[str] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message("Farm not found.", ephemeral=True)
        return

    try:
        parsed_minutes = parse_minutes_input(time_remaining)
    except ValueError:
        await discord_interaction.response.send_message("Use a positive time like `14`, `14.5`, or `14:30`.", ephemeral=True)
        return

    if parsed_minutes > 1440:
        await discord_interaction.response.send_message("Time remaining cannot exceed 1440 minutes (24 hours).", ephemeral=True)
        return

    await handle_sync_modal_submission(discord_interaction, farm_record["farm_id"], parsed_minutes)


@slash_command_tree.command(name="farm-stats", description="View all farms in this server or detailed harvest history for one farm.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_stats(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
):
    if discord_interaction.guild_id is None:
        await discord_interaction.response.send_message("Run this command inside a server text channel.", ephemeral=True)
        return
    if farm_name:
        farm_record = find_farm_by_name(DATABASE_FILE_PATH, discord_interaction.guild_id, farm_name)
        if farm_record is None:
            await discord_interaction.response.send_message("Farm not found.", ephemeral=True)
            return
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_record["farm_id"], entry_limit=10)
        stats_embed = build_farm_dashboard_embed(farm_record, recent_entries)
        await discord_interaction.response.send_message(embed=stats_embed, ephemeral=True)
        return

    guild_farms = list_farms_in_guild(DATABASE_FILE_PATH, discord_interaction.guild_id)
    if not guild_farms:
        await discord_interaction.response.send_message("No farms set up yet. Run `/farm-create` to make one!", ephemeral=True)
        return

    now_unix = int(time.time())
    summary_lines = []
    for farm_record in guild_farms:
        if farm_record["is_timer_running"] and farm_record["timer_ready_at_unix"]:
            ready_unix = farm_record["timer_ready_at_unix"]
            if now_unix >= ready_unix:
                status_text = f"🟢 READY (<t:{ready_unix}:R>)"
            else:
                status_text = f"⏳ Ready <t:{ready_unix}:R>"
        else:
            status_text = "⏸️ Stopped"
        summary_lines.append(
            f"**{farm_record['farm_name']}** ({farm_record['farm_mode']}) — {status_text} | "
            f"`{farm_record['total_harvest_count']}` harvests (~${farm_record['estimated_cumulative_earnings']:,})"
        )

    overview_description = "\n".join(summary_lines)
    if len(overview_description) > 3950:
        overview_description = overview_description[:3947] + "..."

    overview_embed = discord.Embed(
        title="🌿 ROB RUN Server Weed Farms",
        description=overview_description,
        color=discord.Color.green(),
    )
    await discord_interaction.response.send_message(embed=overview_embed, ephemeral=True)


@slash_command_tree.command(name="farm-wipe", description="Reset a farm's harvest log & stop its timer after a server wipe.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_wipe(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message("Farm not found.", ephemeral=True)
        return
    if not can_user_administer_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message("Only the farm owner or a server admin can wipe stats.", ephemeral=True)
        return

    await discord_interaction.response.send_message(
        f"Confirm wipe reset for **{farm_record['farm_name']}**? This clears its harvest log and stops the timer (your boosters & bush setup stay saved).",
        view=build_wipe_confirmation_buttons(farm_record["farm_id"]),
        ephemeral=True,
    )


@slash_command_tree.command(name="farm-delete", description="Permanently delete a farm from this server.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
async def slash_farm_delete(
    discord_interaction: discord.Interaction,
    farm_name: str,
):
    if discord_interaction.guild_id is None:
        await discord_interaction.response.send_message("Run this command inside a server text channel.", ephemeral=True)
        return
    farm_record = find_farm_by_name(DATABASE_FILE_PATH, discord_interaction.guild_id, farm_name)
    if farm_record is None:
        await discord_interaction.response.send_message("Farm not found.", ephemeral=True)
        return
    if not can_user_administer_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message("Only the farm owner or a server admin can delete this farm.", ephemeral=True)
        return

    delete_weed_farm(DATABASE_FILE_PATH, farm_record["farm_id"])
    await discord_interaction.response.send_message(f"🗑️ Deleted farm **{farm_record['farm_name']}**.", ephemeral=True)


@slash_command_tree.command(name="farm-help", description="Show all ROB RUN weed farm commands and dashboard buttons.")
async def slash_farm_help(discord_interaction: discord.Interaction):
    await discord_interaction.response.send_message(embed=build_farm_help_embed(), ephemeral=True)


@slash_command_tree.command(name="farm-errors", description="View or clear recent bot error logs (server admins only).")
@app_commands.describe(clear_logs="Set to True to clear stored error logs")
async def slash_farm_errors(
    discord_interaction: discord.Interaction,
    clear_logs: bool = False,
):
    if discord_interaction.guild_id is None:
        await discord_interaction.response.send_message("Run this command inside a server text channel.", ephemeral=True)
        return
    if not getattr(discord_interaction.user.guild_permissions, "manage_guild", False):
        await discord_interaction.response.send_message(
            "Only server admins (`Manage Server`) can view or clear bot error logs.",
            ephemeral=True,
        )
        return

    if clear_logs:
        clear_bot_error_logs(DATABASE_FILE_PATH)
        await discord_interaction.response.send_message("🧹 Cleared all stored bot error logs.", ephemeral=True)
        return

    recent_errors = list_recent_bot_error_logs(DATABASE_FILE_PATH, entry_limit=8)
    await discord_interaction.response.send_message(
        embed=build_error_logs_embed(recent_errors),
        ephemeral=True,
    )


@slash_command_tree.error
async def handle_slash_command_error(discord_interaction: discord.Interaction, error_details: app_commands.AppCommandError):
    command_name = discord_interaction.command.name if discord_interaction.command else "unknown"
    original_error = getattr(error_details, "original", error_details)
    await send_interaction_error_reply(discord_interaction, f"slash:{command_name}", original_error)


@bot_client.event
async def on_interaction(discord_interaction: discord.Interaction):
    if discord_interaction.type != discord.InteractionType.component:
        return

    interaction_data = discord_interaction.data or {}
    button_custom_id = interaction_data.get("custom_id", "")
    if not button_custom_id.startswith("robrun_") or ":" not in button_custom_id:
        return

    action_name, farm_id_text = button_custom_id.split(":", 1)
    try:
        await process_farm_button_interaction(discord_interaction, action_name, farm_id_text)
    except Exception as error_details:
        await send_interaction_error_reply(discord_interaction, f"button:{action_name}", error_details)


async def process_farm_button_interaction(discord_interaction, action_name, farm_id_text):
    try:
        farm_id = int(farm_id_text)
    except ValueError:
        return

    farm_record = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return

    if action_name in ("robrun_wipe_prompt", "robrun_wipe_confirm"):
        if not can_user_administer_farm(discord_interaction, farm_record):
            await discord_interaction.response.send_message(
                "Only the farm owner or a server admin can wipe stats.",
                ephemeral=True,
            )
            return
    elif not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or a server admin) can use its controls.",
            ephemeral=True,
        )
        return

    if action_name in ("robrun_harvest", "robrun_harvest_from_ping"):
        cycle_seconds, average_payout = compute_farm_cycle_and_average_payout(farm_record)
        current_unix_time = int(time.time())
        next_ready_unix = current_unix_time + cycle_seconds

        updated_farm = record_farm_harvest_and_restart(
            database_file_path=DATABASE_FILE_PATH,
            farm_id=farm_id,
            harvested_by_user_id=discord_interaction.user.id,
            harvested_by_name=discord_interaction.user.display_name,
            current_unix_time=current_unix_time,
            next_ready_unix_time=next_ready_unix,
            estimated_payout=average_payout,
        )

        if action_name == "robrun_harvest_from_ping":
            await discord_interaction.response.edit_message(
                content=(
                    f"✅ **{updated_farm['farm_name']}** harvested by {discord_interaction.user.mention} "
                    f"(harvest #{updated_farm['total_harvest_count']}) — next ready <t:{next_ready_unix}:R> (at <t:{next_ready_unix}:t>)."
                ),
                view=None,
            )
            await refresh_farm_dashboard_message(updated_farm)
        else:
            recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
            await discord_interaction.response.edit_message(
                embed=build_farm_dashboard_embed(updated_farm, recent_entries),
                view=build_farm_dashboard_buttons(updated_farm),
            )
        return

    if action_name == "robrun_start":
        cycle_seconds, _ = compute_farm_cycle_and_average_payout(farm_record)
        current_unix_time = int(time.time())
        next_ready_unix = current_unix_time + cycle_seconds
        skip_five_minute_warning = 1 if cycle_seconds <= FIVE_MINUTE_WARNING_SECONDS else 0

        updated_farm = update_farm_fields(
            DATABASE_FILE_PATH,
            farm_id,
            {
                "is_timer_running": 1,
                "timer_started_at_unix": current_unix_time,
                "timer_ready_at_unix": next_ready_unix,
                "five_minute_warning_sent": skip_five_minute_warning,
                "ready_alert_sent": 0,
            },
        )
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_farm_dashboard_embed(updated_farm, recent_entries),
            view=build_farm_dashboard_buttons(updated_farm),
        )
        return

    if action_name in ("robrun_stop", "robrun_stop_from_ping"):
        updated_farm = update_farm_fields(
            DATABASE_FILE_PATH,
            farm_id,
            {
                "is_timer_running": 0,
                "timer_started_at_unix": None,
                "timer_ready_at_unix": None,
                "five_minute_warning_sent": 0,
                "ready_alert_sent": 0,
            },
        )
        if action_name == "robrun_stop_from_ping":
            await discord_interaction.response.edit_message(
                content=f"⏸️ **{updated_farm['farm_name']}** timer stopped by {discord_interaction.user.mention}.",
                view=None,
            )
            await refresh_farm_dashboard_message(updated_farm)
        else:
            recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
            await discord_interaction.response.edit_message(
                embed=build_farm_dashboard_embed(updated_farm, recent_entries),
                view=build_farm_dashboard_buttons(updated_farm),
            )
        return

    if action_name == "robrun_toggle_warning":
        new_warning_value = 0 if farm_record["warning_five_minutes_enabled"] else 1
        updated_farm = update_farm_fields(
            DATABASE_FILE_PATH,
            farm_id,
            {"warning_five_minutes_enabled": new_warning_value},
        )
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_farm_dashboard_embed(updated_farm, recent_entries),
            view=build_farm_dashboard_buttons(updated_farm),
        )
        return

    if action_name == "robrun_open_sync":
        await discord_interaction.response.send_modal(
            SyncRemainingTimeModal(
                farm_id,
                farm_record["farm_name"],
                handle_sync_modal_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_open_profit":
        await discord_interaction.response.send_modal(
            ProfitSetupModal(
                farm_record,
                handle_profit_modal_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_open_boosters":
        await discord_interaction.response.send_message(
            embed=build_booster_settings_embed(farm_record),
            view=build_booster_settings_buttons(farm_record),
            ephemeral=True,
        )
        return

    if action_name in (
        "robrun_toggle_fan",
        "robrun_toggle_pump",
        "robrun_toggle_uv",
        "robrun_toggle_formula",
        "robrun_reset_boosters",
        "robrun_clear_custom_minutes",
    ):
        fields_to_update = {}
        if action_name == "robrun_toggle_fan":
            next_fan_count = (clamp_booster_count(farm_record["fan_count"]) + 1) % (MAX_BOOSTERS_PER_TYPE + 1)
            fields_to_update["fan_count"] = next_fan_count
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_toggle_pump":
            next_pump_count = (clamp_booster_count(farm_record["water_pump_count"]) + 1) % (MAX_BOOSTERS_PER_TYPE + 1)
            fields_to_update["water_pump_count"] = next_pump_count
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_toggle_uv":
            next_uv_count = (clamp_booster_count(farm_record["uv_lamp_count"]) + 1) % (MAX_BOOSTERS_PER_TYPE + 1)
            fields_to_update["uv_lamp_count"] = next_uv_count
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_reset_boosters":
            fields_to_update["fan_count"] = 0
            fields_to_update["water_pump_count"] = 0
            fields_to_update["uv_lamp_count"] = 0
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_toggle_formula":
            next_formula = (
                FORMULA_TIME_REDUCTION
                if farm_record["formula_mode"] == FORMULA_SPEED_MULTIPLIER
                else FORMULA_SPEED_MULTIPLIER
            )
            fields_to_update["formula_mode"] = next_formula
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_clear_custom_minutes":
            fields_to_update["custom_duration_minutes"] = None

        updated_farm = update_farm_fields(DATABASE_FILE_PATH, farm_id, fields_to_update)
        await discord_interaction.response.edit_message(
            embed=build_booster_settings_embed(updated_farm),
            view=build_booster_settings_buttons(updated_farm),
        )
        await refresh_farm_dashboard_message(updated_farm)
        return

    if action_name == "robrun_open_custom_minutes":
        await discord_interaction.response.send_modal(
            CustomCycleMinutesModal(
                farm_id,
                farm_record["farm_name"],
                farm_record["custom_duration_minutes"],
                handle_custom_minutes_modal_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_wipe_prompt":
        await discord_interaction.response.send_message(
            f"Confirm wipe reset for **{farm_record['farm_name']}**? This clears harvest history and stops the timer (boosters & bush setup stay saved).",
            view=build_wipe_confirmation_buttons(farm_id),
            ephemeral=True,
        )
        return

    if action_name == "robrun_wipe_confirm":
        wiped_farm = reset_farm_stats_for_wipe(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            content=f"🧹 Wipe reset complete for **{wiped_farm['farm_name']}**.",
            view=None,
        )
        await refresh_farm_dashboard_message(wiped_farm)
        return


@tasks.loop(seconds=15)
async def check_and_send_farm_timer_alerts():
    try:
        current_unix_time = int(time.time())
        running_farms = list_running_farms(DATABASE_FILE_PATH)

        for farm_record in running_farms:
            ready_unix = farm_record["timer_ready_at_unix"]
            seconds_until_ready = ready_unix - current_unix_time
            ping_mention = build_ping_target_mention(farm_record)

            if not farm_record["ready_alert_sent"] and seconds_until_ready <= 0:
                alert_channel = await fetch_text_channel(farm_record["channel_id"])
                if alert_channel is not None:
                    try:
                        await alert_channel.send(
                            content=(
                                f"🌿 {ping_mention} **{farm_record['farm_name']}** is **READY TO HARVEST!**\n"
                                "Click **Harvested (Restart Timer)** once you collect to log it and start the next cycle."
                            ),
                            view=build_ready_ping_buttons(farm_record["farm_id"]),
                        )
                    except discord.Forbidden as permission_error:
                        capture_and_store_bot_error(
                            f"alert_ready_forbidden:farm_{farm_record['farm_id']}",
                            permission_error,
                        )
                    except discord.HTTPException as send_error:
                        capture_and_store_bot_error(f"alert_ready:farm_{farm_record['farm_id']}", send_error)
                        continue

                updated_farm = update_farm_fields(
                    DATABASE_FILE_PATH,
                    farm_record["farm_id"],
                    {"ready_alert_sent": 1, "five_minute_warning_sent": 1},
                )
                await refresh_farm_dashboard_message(updated_farm)
                continue

            should_send_warning = (
                bool(farm_record["warning_five_minutes_enabled"])
                and not farm_record["five_minute_warning_sent"]
                and not farm_record["ready_alert_sent"]
                and 0 < seconds_until_ready <= FIVE_MINUTE_WARNING_SECONDS
            )
            if should_send_warning:
                alert_channel = await fetch_text_channel(farm_record["channel_id"])
                if alert_channel is not None:
                    try:
                        await alert_channel.send(
                            content=(
                                f"⏳ {ping_mention} **{farm_record['farm_name']}** is ready "
                                f"**<t:{ready_unix}:R>** (at <t:{ready_unix}:t>) — head back to base!"
                            )
                        )
                    except discord.Forbidden as permission_error:
                        capture_and_store_bot_error(
                            f"alert_5m_forbidden:farm_{farm_record['farm_id']}",
                            permission_error,
                        )
                    except discord.HTTPException as send_error:
                        capture_and_store_bot_error(f"alert_5m_warning:farm_{farm_record['farm_id']}", send_error)
                        continue

                update_farm_fields(
                    DATABASE_FILE_PATH,
                    farm_record["farm_id"],
                    {"five_minute_warning_sent": 1},
                )
    except Exception as loop_error:
        capture_and_store_bot_error("alert_loop", loop_error)


@check_and_send_farm_timer_alerts.error
async def handle_alert_loop_error(error_details):
    capture_and_store_bot_error("alert_loop", error_details)


@check_and_send_farm_timer_alerts.before_loop
async def wait_until_bot_ready_for_alerts():
    await bot_client.wait_until_ready()


@bot_client.event
async def on_ready():
    global has_synced_slash_commands
    if not has_synced_slash_commands:
        target_guild_id_text = os.getenv("DISCORD_GUILD_ID", "").strip()
        if target_guild_id_text:
            if target_guild_id_text.isdigit():
                target_guild = discord.Object(id=int(target_guild_id_text))
                slash_command_tree.copy_global_to(guild=target_guild)
                await slash_command_tree.sync(guild=target_guild)
                print(f"Synced slash commands to guild {target_guild_id_text}.")
            else:
                capture_and_store_bot_error(
                    "startup:DISCORD_GUILD_ID",
                    ValueError(f"DISCORD_GUILD_ID must be a numeric Server ID, got '{target_guild_id_text}'. Falling back to global sync."),
                )
                await slash_command_tree.sync()
                print("Synced global slash commands (DISCORD_GUILD_ID was non-numeric).")
        else:
            await slash_command_tree.sync()
            print("Synced global slash commands.")
        has_synced_slash_commands = True

    if not check_and_send_farm_timer_alerts.is_running():
        check_and_send_farm_timer_alerts.start()

    print(f"Logged in as {bot_client.user} | SQLite DB: {DATABASE_FILE_PATH}")


def start_discord_bot():
    discord_bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not discord_bot_token:
        raise RuntimeError(
            "Missing DISCORD_BOT_TOKEN environment variable. Copy .env.example to .env and add your bot token."
        )
    bot_client.run(discord_bot_token)


if __name__ == "__main__":
    start_discord_bot()
