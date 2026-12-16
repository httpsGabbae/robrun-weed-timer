import asyncio
import os
import sqlite3
import subprocess
import sys
import time
import traceback
from typing import Literal, Optional

from aiohttp import web
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from build_farm_dashboard_and_buttons import (
    CustomTableCycleMinutesModal,
    RoomNotorietyModal,
    SyncTableRemainingTimeModal,
    TableBushesSetupModal,
    build_error_logs_embed,
    build_farm_dashboard_buttons,
    build_farm_dashboard_embed,
    build_farm_help_embed,
    build_ping_target_mention,
    build_room_ready_ping_buttons,
    build_table_control_buttons,
    build_table_control_embed,
    build_test_alarm_buttons,
    build_wipe_confirmation_buttons,
    parse_minutes_input,
)
from serve_web_sync_api_for_railway import build_web_sync_aiohttp_app
from calculate_grow_cycle_and_profit_estimates import (
    FORMULA_SPEED_MULTIPLIER,
    FORMULA_TIME_REDUCTION,
    HARVEST_WARNING_SECONDS,
    MAX_BOOSTERS_PER_TYPE,
    calculate_farm_profit_estimates,
    calculate_grow_cycle_seconds,
    clamp_booster_count,
    format_duration_text,
)
from manage_farm_timer_sqlite_database import (
    MAX_TABLES_PER_FARM,
    add_grow_table_to_farm,
    clear_bot_error_logs,
    create_weed_farm,
    delete_grow_table,
    delete_weed_farm,
    find_farm_by_id,
    find_farm_by_name,
    find_table_by_id,
    find_table_by_number,
    initialize_farm_database,
    list_farms_in_guild,
    list_recent_bot_error_logs,
    list_recent_harvest_entries,
    list_running_tables_with_farms,
    list_tables_for_farm,
    record_bot_error_log,
    record_table_harvest_and_restart,
    reset_farm_stats_for_wipe,
    resolve_database_file_path,
    update_farm_fields,
    update_table_fields,
)


load_dotenv()

DATABASE_FILE_PATH = resolve_database_file_path()
initialize_farm_database(DATABASE_FILE_PATH)

DISCORD_INTENTS = discord.Intents.default()
DISCORD_INTENTS.members = os.getenv("ROBRUN_DISABLE_MEMBERS_INTENT") != "1"
bot_client = discord.Client(intents=DISCORD_INTENTS)
slash_command_tree = app_commands.CommandTree(bot_client)
has_synced_slash_commands = False
is_syncing_slash_commands = False
web_sync_runner = None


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


def compute_table_cycle_and_average_payout(farm_record, table_record):
    cycle_seconds = calculate_grow_cycle_seconds(
        fan_count=table_record["fan_count"],
        water_pump_count=table_record["water_pump_count"],
        uv_lamp_count=table_record["uv_lamp_count"],
        formula_mode=farm_record["formula_mode"],
        custom_duration_minutes=table_record["custom_duration_minutes"],
    )
    profit_estimates = calculate_farm_profit_estimates(
        uncommon_bush_count=table_record["uncommon_bush_count"],
        epic_bush_count=table_record["epic_bush_count"],
        legendary_bush_count=table_record["legendary_bush_count"],
        notoriety_bonus_percent=farm_record["notoriety_bonus_percent"],
        cycle_duration_seconds=cycle_seconds,
    )
    return cycle_seconds, profit_estimates["average_harvest_dollars"]


async def fetch_text_channel(channel_id):
    cached_channel = bot_client.get_channel(channel_id)
    if cached_channel is not None:
        return cached_channel
    try:
        return await bot_client.fetch_channel(channel_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


async def refresh_farm_dashboard_message(farm_id):
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
    if farm_record is None:
        return

    dashboard_channel_id = farm_record["dashboard_channel_id"]
    dashboard_message_id = farm_record["dashboard_message_id"]
    if not dashboard_channel_id or not dashboard_message_id:
        return

    dashboard_channel = await fetch_text_channel(dashboard_channel_id)
    if dashboard_channel is None:
        return

    table_records = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
    recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
    updated_embed = build_farm_dashboard_embed(farm_record, table_records, recent_entries)
    updated_buttons = build_farm_dashboard_buttons(farm_record, table_records)

    try:
        dashboard_message = await dashboard_channel.fetch_message(dashboard_message_id)
        await dashboard_message.edit(embed=updated_embed, view=updated_buttons)
    except discord.NotFound:
        update_farm_fields(
            DATABASE_FILE_PATH,
            farm_id,
            {"dashboard_channel_id": None, "dashboard_message_id": None},
        )
    except (discord.Forbidden, discord.HTTPException):
        pass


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


async def handle_table_sync_modal_submission(discord_interaction, table_id, remaining_minutes):
    table_record = find_table_by_id(DATABASE_FILE_PATH, table_id)
    if table_record is None:
        await discord_interaction.response.send_message("That table no longer exists.", ephemeral=True)
        return
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, table_record["farm_id"])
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
    skip_harvest_warning = 1 if remaining_seconds <= HARVEST_WARNING_SECONDS else 0

    updated_table = update_table_fields(
        DATABASE_FILE_PATH,
        table_id,
        {
            "is_timer_running": 1,
            "timer_started_at_unix": current_unix_time,
            "timer_ready_at_unix": next_ready_unix,
            "five_minute_warning_sent": skip_harvest_warning,
            "ready_alert_sent": 0,
        },
    )
    await discord_interaction.response.send_message(
        f"⏱️ Synced **{farm_record['farm_name']} — Table {updated_table['table_number']}** — "
        f"ready <t:{next_ready_unix}:R> (at <t:{next_ready_unix}:t>).",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(farm_record["farm_id"])


async def handle_table_custom_minutes_submission(discord_interaction, table_id, custom_minutes):
    table_record = find_table_by_id(DATABASE_FILE_PATH, table_id)
    if table_record is None:
        await discord_interaction.response.send_message("That table no longer exists.", ephemeral=True)
        return
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, table_record["farm_id"])
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or an admin) can edit it.",
            ephemeral=True,
        )
        return

    updated_table = update_table_fields(
        DATABASE_FILE_PATH,
        table_id,
        {"custom_duration_minutes": custom_minutes},
    )
    if custom_minutes is None:
        confirmation_text = (
            f"↩️ Cleared custom timer for **{farm_record['farm_name']} — Table {updated_table['table_number']}** "
            "(back to booster presets)."
        )
    else:
        cycle_seconds, _ = compute_table_cycle_and_average_payout(farm_record, updated_table)
        confirmation_text = (
            f"✏️ Custom cycle for **{farm_record['farm_name']} — Table {updated_table['table_number']}** set to "
            f"`{format_duration_text(cycle_seconds)}` (applies on next Start or Harvest)."
        )

    await discord_interaction.response.send_message(confirmation_text, ephemeral=True)
    await refresh_farm_dashboard_message(farm_record["farm_id"])


async def handle_table_bushes_submission(
    discord_interaction,
    table_id,
    uncommon_count,
    epic_count,
    legendary_count,
):
    table_record = find_table_by_id(DATABASE_FILE_PATH, table_id)
    if table_record is None:
        await discord_interaction.response.send_message("That table no longer exists.", ephemeral=True)
        return
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, table_record["farm_id"])
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return
    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or an admin) can edit it.",
            ephemeral=True,
        )
        return

    updated_table = update_table_fields(
        DATABASE_FILE_PATH,
        table_id,
        {
            "uncommon_bush_count": uncommon_count,
            "epic_bush_count": epic_count,
            "legendary_bush_count": legendary_count,
        },
    )
    _, average_payout = compute_table_cycle_and_average_payout(farm_record, updated_table)
    await discord_interaction.response.send_message(
        f"💰 Updated **Table {updated_table['table_number']}** bushes "
        f"({uncommon_count} Green, {epic_count} Purple, {legendary_count} Gold — avg **${average_payout:,}** per harvest).",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(farm_record["farm_id"])


async def handle_room_notoriety_submission(discord_interaction, farm_id, notoriety_bonus):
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
        {"notoriety_bonus_percent": notoriety_bonus},
    )
    await discord_interaction.response.send_message(
        f"⭐ Updated Notoriety Bonus for **{updated_farm['farm_name']}** to `+{notoriety_bonus:g}%`.",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(farm_id)


@slash_command_tree.command(name="farm-create", description="Create a new ROB RUN Grow Room with 1–6 tables and post its dashboard.")
@app_commands.describe(
    farm_name="Short unique name for this Grow Room (e.g., Alex Farm, Crew Base)",
    assigned_person="Specific @person who owns this room & gets pinged (personal mode: them + admins only)",
    farm_mode="Personal (assigned person + admins control) or Crew (whole squad shares controls)",
    table_count="How many Grow Tables to start with (1 to 6, you can add/remove anytime)",
    ping_role="Optional @role to ping on alerts instead of one person (Crew mode)",
)
async def slash_farm_create(
    discord_interaction: discord.Interaction,
    farm_name: str,
    assigned_person: Optional[discord.Member] = None,
    farm_mode: Literal["personal", "crew"] = "personal",
    table_count: app_commands.Range[int, 1, 6] = 1,
    ping_role: Optional[discord.Role] = None,
):
    if discord_interaction.guild_id is None or discord_interaction.channel_id is None:
        await discord_interaction.response.send_message("Run this command inside a server text channel.", ephemeral=True)
        return

    cleaned_name = farm_name.strip()
    if not cleaned_name or len(cleaned_name) > 40:
        await discord_interaction.response.send_message("Farm name must be between 1 and 40 characters.", ephemeral=True)
        return

    if assigned_person is not None and assigned_person.bot:
        await discord_interaction.response.send_message("Cannot assign a bot account to a Grow Room.", ephemeral=True)
        return

    if assigned_person is not None and ping_role is not None:
        await discord_interaction.response.send_message(
            "Pick either `assigned_person` (personal pings) OR `ping_role` (crew pings), not both.",
            ephemeral=True,
        )
        return

    effective_owner_id = assigned_person.id if assigned_person is not None else discord_interaction.user.id
    if assigned_person is not None:
        effective_mode = "personal"
        ping_role_id = None
    elif ping_role is not None:
        effective_mode = "crew"
        ping_role_id = ping_role.id
    else:
        effective_mode = farm_mode
        ping_role_id = None

    try:
        created_farm = create_weed_farm(
            database_file_path=DATABASE_FILE_PATH,
            guild_id=discord_interaction.guild_id,
            channel_id=discord_interaction.channel_id,
            farm_name=cleaned_name,
            farm_mode=effective_mode,
            owner_user_id=effective_owner_id,
            ping_role_id=ping_role_id,
            initial_table_count=table_count,
        )
    except sqlite3.IntegrityError:
        await discord_interaction.response.send_message(
            f"A farm named **{cleaned_name}** already exists in this server. Pick another name or use `/farm-dashboard`.",
            ephemeral=True,
        )
        return

    table_records = list_tables_for_farm(DATABASE_FILE_PATH, created_farm["farm_id"])
    dashboard_embed = build_farm_dashboard_embed(created_farm, table_records, [])
    dashboard_buttons = build_farm_dashboard_buttons(created_farm, table_records)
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


@slash_command_tree.command(
    name="farm-assign",
    description="Assign a specific @person and/or dedicated #channel to receive alerts for a farm.",
)
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
@app_commands.describe(
    farm_name="Which farm to update (optional if run in that farm's channel)",
    assigned_person="Assign this @person as the room owner & ping target (them + server admins control buttons)",
    alert_channel="Move this farm's alert pings to a specific text channel (e.g., #alex-farm)",
    ping_role="Or switch alerts to a shared Crew @role instead of one person",
)
async def slash_farm_assign(
    discord_interaction: discord.Interaction,
    farm_name: Optional[str] = None,
    assigned_person: Optional[discord.Member] = None,
    alert_channel: Optional[discord.TextChannel] = None,
    ping_role: Optional[discord.Role] = None,
):
    farm_record = resolve_farm_from_command(
        discord_interaction.guild_id,
        discord_interaction.channel_id,
        discord_interaction.user.id,
        farm_name,
    )
    if farm_record is None:
        await discord_interaction.response.send_message(
            "Farm not found. Specify `farm_name` or run this inside that farm's channel.",
            ephemeral=True,
        )
        return

    if not can_user_administer_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only the farm owner or a server admin can assign a person or channel.",
            ephemeral=True,
        )
        return

    if assigned_person is None and alert_channel is None and ping_role is None:
        await discord_interaction.response.send_message(
            "Pick at least one option: `assigned_person`, `alert_channel`, or `ping_role`.",
            ephemeral=True,
        )
        return

    if assigned_person is not None and assigned_person.bot:
        await discord_interaction.response.send_message("Cannot assign a bot account to a Grow Room.", ephemeral=True)
        return

    if assigned_person is not None and ping_role is not None:
        await discord_interaction.response.send_message(
            "Pick either `assigned_person` OR `ping_role`, not both at once.",
            ephemeral=True,
        )
        return

    updated_fields = {}
    if assigned_person is not None:
        updated_fields["owner_user_id"] = assigned_person.id
        updated_fields["farm_mode"] = "personal"
        updated_fields["ping_role_id"] = None
    elif ping_role is not None:
        updated_fields["ping_role_id"] = ping_role.id
        updated_fields["farm_mode"] = "crew"

    if alert_channel is not None:
        bot_member = discord_interaction.guild.me if discord_interaction.guild else None
        if bot_member is not None:
            channel_permissions = alert_channel.permissions_for(bot_member)
            if not (channel_permissions.view_channel and channel_permissions.send_messages):
                await discord_interaction.response.send_message(
                    f"I don't have permission to send messages in {alert_channel.mention}.",
                    ephemeral=True,
                )
                return
        updated_fields["channel_id"] = alert_channel.id

    updated_farm = update_farm_fields(DATABASE_FILE_PATH, farm_record["farm_id"], updated_fields)
    access_note = (
        "Assigned person + server admins can control its Discord buttons."
        if updated_farm["farm_mode"] == "personal"
        else "Shared Crew mode — anyone in the server can control its Discord buttons."
    )
    await discord_interaction.response.send_message(
        f"✅ Updated **{updated_farm['farm_name']}** notifications:\n"
        f"• **Ping Target:** {build_ping_target_mention(updated_farm)}\n"
        f"• **Alert Channel:** <#{updated_farm['channel_id']}>\n"
        f"• **Access:** {access_note}",
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(updated_farm["farm_id"])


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

    table_records = list_tables_for_farm(DATABASE_FILE_PATH, farm_record["farm_id"])
    recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_record["farm_id"])
    dashboard_embed = build_farm_dashboard_embed(farm_record, table_records, recent_entries)
    dashboard_buttons = build_farm_dashboard_buttons(farm_record, table_records)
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


@slash_command_tree.command(name="farm-start", description="Start one table or all tables without logging a harvest.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
@app_commands.describe(table_number="Optional table number (1–6); leave blank to start all tables")
async def slash_farm_start(
    discord_interaction: discord.Interaction,
    table_number: Optional[app_commands.Range[int, 1, 6]] = None,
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

    current_unix_time = int(time.time())
    if table_number is not None:
        target_table = find_table_by_number(DATABASE_FILE_PATH, farm_record["farm_id"], table_number)
        if target_table is None:
            await discord_interaction.response.send_message(f"Table {table_number} does not exist on **{farm_record['farm_name']}**.", ephemeral=True)
            return
        tables_to_start = [target_table]
    else:
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_record["farm_id"])
        stopped_tables = [table for table in all_tables if not table["is_timer_running"]]
        tables_to_start = stopped_tables if stopped_tables else all_tables

    started_summaries = []
    for table_record in tables_to_start:
        cycle_seconds, _ = compute_table_cycle_and_average_payout(farm_record, table_record)
        next_ready_unix = current_unix_time + cycle_seconds
        skip_harvest_warning = 1 if cycle_seconds <= HARVEST_WARNING_SECONDS else 0
        update_table_fields(
            DATABASE_FILE_PATH,
            table_record["table_id"],
            {
                "is_timer_running": 1,
                "timer_started_at_unix": current_unix_time,
                "timer_ready_at_unix": next_ready_unix,
                "five_minute_warning_sent": skip_harvest_warning,
                "ready_alert_sent": 0,
            },
        )
        started_summaries.append(
            f"Table {table_record['table_number']} (`{format_duration_text(cycle_seconds)}`, ready <t:{next_ready_unix}:R>)"
        )

    await discord_interaction.response.send_message(
        f"▶️ Started **{farm_record['farm_name']}**: " + ", ".join(started_summaries),
        ephemeral=True,
    )
    await refresh_farm_dashboard_message(farm_record["farm_id"])


@slash_command_tree.command(name="farm-harvest", description="Log a harvest and restart one table or sync-restart all tables together.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
@app_commands.describe(table_number="Optional table number (1–6); leave blank to harvest & sync-restart all tables together")
async def slash_farm_harvest(
    discord_interaction: discord.Interaction,
    table_number: Optional[app_commands.Range[int, 1, 6]] = None,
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

    current_unix_time = int(time.time())
    if table_number is not None:
        target_table = find_table_by_number(DATABASE_FILE_PATH, farm_record["farm_id"], table_number)
        if target_table is None:
            await discord_interaction.response.send_message(f"Table {table_number} does not exist on **{farm_record['farm_name']}**.", ephemeral=True)
            return
        tables_to_harvest = [target_table]
    else:
        tables_to_harvest = list_tables_for_farm(DATABASE_FILE_PATH, farm_record["farm_id"])

    latest_ready_unix = current_unix_time
    for table_record in tables_to_harvest:
        cycle_seconds, average_payout = compute_table_cycle_and_average_payout(farm_record, table_record)
        next_ready_unix = current_unix_time + cycle_seconds
        latest_ready_unix = max(latest_ready_unix, next_ready_unix)
        record_table_harvest_and_restart(
            database_file_path=DATABASE_FILE_PATH,
            farm_id=farm_record["farm_id"],
            table_id=table_record["table_id"],
            table_number=table_record["table_number"],
            harvested_by_user_id=discord_interaction.user.id,
            harvested_by_name=discord_interaction.user.display_name,
            current_unix_time=current_unix_time,
            next_ready_unix_time=next_ready_unix,
            estimated_payout=average_payout,
        )

    if len(tables_to_harvest) == 1:
        summary_label = f"Table {tables_to_harvest[0]['table_number']}"
    else:
        summary_label = f"all {len(tables_to_harvest)} tables (synced)"

    await discord_interaction.response.send_message(
        f"🌿 Logged harvest for **{farm_record['farm_name']}** — {summary_label}! "
        f"Next full-room ping <t:{latest_ready_unix}:R> (at <t:{latest_ready_unix}:t>).",
    )
    await refresh_farm_dashboard_message(farm_record["farm_id"])


@slash_command_tree.command(name="farm-stop", description="Stop/pause one table or all tables.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
@app_commands.describe(table_number="Optional table number (1–6); leave blank to stop all tables")
async def slash_farm_stop(
    discord_interaction: discord.Interaction,
    table_number: Optional[app_commands.Range[int, 1, 6]] = None,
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

    if table_number is not None:
        target_table = find_table_by_number(DATABASE_FILE_PATH, farm_record["farm_id"], table_number)
        if target_table is None:
            await discord_interaction.response.send_message(f"Table {table_number} does not exist.", ephemeral=True)
            return
        tables_to_stop = [target_table]
        label_text = f"**{farm_record['farm_name']} — Table {table_number}**"
    else:
        tables_to_stop = list_tables_for_farm(DATABASE_FILE_PATH, farm_record["farm_id"])
        label_text = f"all tables on **{farm_record['farm_name']}**"

    for table_record in tables_to_stop:
        update_table_fields(
            DATABASE_FILE_PATH,
            table_record["table_id"],
            {
                "is_timer_running": 0,
                "timer_started_at_unix": None,
                "timer_ready_at_unix": None,
                "five_minute_warning_sent": 0,
                "ready_alert_sent": 0,
            },
        )

    await discord_interaction.response.send_message(f"⏸️ Stopped {label_text}.", ephemeral=True)
    await refresh_farm_dashboard_message(farm_record["farm_id"])


@slash_command_tree.command(name="farm-sync", description="Sync an in-progress table timer by entering exact time remaining.")
@app_commands.autocomplete(farm_name=autocomplete_farm_name)
@app_commands.describe(
    time_remaining="Minutes remaining (e.g., 14, 14.5, or 14:30)",
    table_number="Which table to sync (1–6, defaults to Table 1)",
)
async def slash_farm_sync(
    discord_interaction: discord.Interaction,
    time_remaining: str,
    table_number: app_commands.Range[int, 1, 6] = 1,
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

    target_table = find_table_by_number(DATABASE_FILE_PATH, farm_record["farm_id"], table_number)
    if target_table is None:
        await discord_interaction.response.send_message(f"Table {table_number} does not exist on **{farm_record['farm_name']}**.", ephemeral=True)
        return

    try:
        parsed_minutes = parse_minutes_input(time_remaining)
    except ValueError:
        await discord_interaction.response.send_message("Use a positive time like `14`, `14.5`, or `14:30`.", ephemeral=True)
        return

    if parsed_minutes > 1440:
        await discord_interaction.response.send_message("Time remaining cannot exceed 1440 minutes (24 hours).", ephemeral=True)
        return

    await handle_table_sync_modal_submission(discord_interaction, target_table["table_id"], parsed_minutes)


@slash_command_tree.command(name="farm-stats", description="View all farms in this server or detailed table status for one farm.")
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
        table_records = list_tables_for_farm(DATABASE_FILE_PATH, farm_record["farm_id"])
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_record["farm_id"], entry_limit=10)
        stats_embed = build_farm_dashboard_embed(farm_record, table_records, recent_entries)
        await discord_interaction.response.send_message(embed=stats_embed, ephemeral=True)
        return

    guild_farms = list_farms_in_guild(DATABASE_FILE_PATH, discord_interaction.guild_id)
    if not guild_farms:
        await discord_interaction.response.send_message("No farms set up yet. Run `/farm-create` to make one!", ephemeral=True)
        return

    now_unix = int(time.time())
    summary_lines = []
    for farm_record in guild_farms:
        farm_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_record["farm_id"])
        ready_tables = [
            table for table in farm_tables
            if table["is_timer_running"] and table["timer_ready_at_unix"] and now_unix >= table["timer_ready_at_unix"]
        ]
        growing_tables = [
            table for table in farm_tables
            if table["is_timer_running"] and table["timer_ready_at_unix"] and now_unix < table["timer_ready_at_unix"]
        ]
        if ready_tables:
            status_text = f"🟢 {len(ready_tables)}/{len(farm_tables)} READY"
        elif growing_tables:
            soonest_ready = min(table["timer_ready_at_unix"] for table in growing_tables)
            status_text = f"⏳ Next ready <t:{soonest_ready}:R> ({len(growing_tables)}/{len(farm_tables)} growing)"
        else:
            status_text = f"⏸️ Stopped ({len(farm_tables)} tables)"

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


@slash_command_tree.command(name="farm-wipe", description="Reset a farm's harvest log & stop all tables after a server wipe.")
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
        f"Confirm wipe reset for **{farm_record['farm_name']}**? This clears harvest history and stops all tables (your tables, boosters, and bushes stay saved).",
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


async def deliver_delayed_test_alarm(channel_id, delay_seconds, ping_mention, triggered_by_mention):
    try:
        await asyncio.sleep(delay_seconds)
        target_channel = await fetch_text_channel(channel_id)
        if target_channel is None:
            capture_and_store_bot_error(
                "test_alarm",
                RuntimeError(f"Could not access channel {channel_id} for test alarm."),
            )
            return

        await target_channel.send(
            content=(
                f"🧪 **[TEST ALARM]** 🌿 {ping_mention} Harvest notification test succeeded!\n"
                f"Triggered by {triggered_by_mention} ({delay_seconds}s test delay — no real farm timers or stats were changed)."
            ),
            allowed_mentions=discord.AllowedMentions(users=True, roles=True),
            view=build_test_alarm_buttons(),
        )
    except Exception as test_error:
        capture_and_store_bot_error("test_alarm", test_error)


@slash_command_tree.command(name="test-alarm", description="Test Discord harvest notifications in this channel after a short delay.")
@app_commands.describe(
    delay_seconds="Seconds to wait before firing the test ping (5 to 60, default 10)",
    ping_role="Optional @role to test pinging (defaults to pinging you)",
)
async def slash_test_alarm(
    discord_interaction: discord.Interaction,
    delay_seconds: app_commands.Range[int, 5, 60] = 10,
    ping_role: Optional[discord.Role] = None,
):
    if discord_interaction.guild_id is None or discord_interaction.channel_id is None:
        await discord_interaction.response.send_message("Run this command inside a server text channel.", ephemeral=True)
        return

    ping_mention = ping_role.mention if ping_role is not None else discord_interaction.user.mention
    fire_at_unix = int(time.time()) + delay_seconds

    await discord_interaction.response.send_message(
        f"🧪 Test alarm armed! A real ping for {ping_mention} will fire in this channel **<t:{fire_at_unix}:R>** (`{delay_seconds}s`).",
        ephemeral=True,
    )
    asyncio.create_task(
        deliver_delayed_test_alarm(
            channel_id=discord_interaction.channel_id,
            delay_seconds=delay_seconds,
            ping_mention=ping_mention,
            triggered_by_mention=discord_interaction.user.mention,
        )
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
    component_custom_id = interaction_data.get("custom_id", "")
    if not component_custom_id.startswith("robrun_") or ":" not in component_custom_id:
        return

    action_name, target_id_text = component_custom_id.split(":", 1)
    try:
        if action_name == "robrun_dismiss_test_alarm":
            await discord_interaction.response.edit_message(
                content=f"✅ Test alarm confirmed by {discord_interaction.user.mention}.",
                view=None,
            )
            return
        if action_name.startswith("robrun_table_"):
            await process_table_button_interaction(discord_interaction, action_name, target_id_text)
        else:
            await process_room_component_interaction(discord_interaction, action_name, target_id_text, interaction_data)
    except Exception as error_details:
        await send_interaction_error_reply(discord_interaction, f"component:{action_name}", error_details)


async def process_room_component_interaction(discord_interaction, action_name, farm_id_text, interaction_data):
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

    if action_name == "robrun_select_table":
        selected_values = interaction_data.get("values", [])
        if not selected_values:
            return
        selected_table_id = int(selected_values[0])
        selected_table = find_table_by_id(DATABASE_FILE_PATH, selected_table_id)
        if selected_table is None or selected_table["farm_id"] != farm_id:
            await discord_interaction.response.send_message("That table no longer exists.", ephemeral=True)
            return
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.send_message(
            embed=build_table_control_embed(farm_record, selected_table),
            view=build_table_control_buttons(selected_table, len(all_tables)),
            ephemeral=True,
        )
        return

    if action_name in ("robrun_harvest_all", "robrun_harvest_all_from_ping"):
        current_unix_time = int(time.time())
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        latest_ready_unix = current_unix_time
        for table_record in all_tables:
            cycle_seconds, average_payout = compute_table_cycle_and_average_payout(farm_record, table_record)
            next_ready_unix = current_unix_time + cycle_seconds
            latest_ready_unix = max(latest_ready_unix, next_ready_unix)
            record_table_harvest_and_restart(
                database_file_path=DATABASE_FILE_PATH,
                farm_id=farm_id,
                table_id=table_record["table_id"],
                table_number=table_record["table_number"],
                harvested_by_user_id=discord_interaction.user.id,
                harvested_by_name=discord_interaction.user.display_name,
                current_unix_time=current_unix_time,
                next_ready_unix_time=next_ready_unix,
                estimated_payout=average_payout,
            )

        if action_name == "robrun_harvest_all_from_ping":
            await discord_interaction.response.edit_message(
                content=(
                    f"✅ **{farm_record['farm_name']}** — all {len(all_tables)} tables harvested & synced by "
                    f"{discord_interaction.user.mention}. Next ping <t:{latest_ready_unix}:R> (at <t:{latest_ready_unix}:t>)."
                ),
                view=None,
            )
            await refresh_farm_dashboard_message(farm_id)
        else:
            updated_farm = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
            updated_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
            recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
            await discord_interaction.response.edit_message(
                embed=build_farm_dashboard_embed(updated_farm, updated_tables, recent_entries),
                view=build_farm_dashboard_buttons(updated_farm, updated_tables),
            )
        return

    if action_name == "robrun_start_all":
        current_unix_time = int(time.time())
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        stopped_tables = [table for table in all_tables if not table["is_timer_running"]]
        tables_to_start = stopped_tables if stopped_tables else all_tables
        for table_record in tables_to_start:
            cycle_seconds, _ = compute_table_cycle_and_average_payout(farm_record, table_record)
            next_ready_unix = current_unix_time + cycle_seconds
            skip_harvest_warning = 1 if cycle_seconds <= HARVEST_WARNING_SECONDS else 0
            update_table_fields(
                DATABASE_FILE_PATH,
                table_record["table_id"],
                {
                    "is_timer_running": 1,
                    "timer_started_at_unix": current_unix_time,
                    "timer_ready_at_unix": next_ready_unix,
                    "five_minute_warning_sent": skip_harvest_warning,
                    "ready_alert_sent": 0,
                },
            )
        updated_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_farm_dashboard_embed(farm_record, updated_tables, recent_entries),
            view=build_farm_dashboard_buttons(farm_record, updated_tables),
        )
        return

    if action_name in ("robrun_stop_all", "robrun_stop_all_from_ping"):
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        for table_record in all_tables:
            update_table_fields(
                DATABASE_FILE_PATH,
                table_record["table_id"],
                {
                    "is_timer_running": 0,
                    "timer_started_at_unix": None,
                    "timer_ready_at_unix": None,
                    "five_minute_warning_sent": 0,
                    "ready_alert_sent": 0,
                },
            )
        if action_name == "robrun_stop_all_from_ping":
            await discord_interaction.response.edit_message(
                content=f"⏸️ Stopped all tables on **{farm_record['farm_name']}** (by {discord_interaction.user.mention}).",
                view=None,
            )
            await refresh_farm_dashboard_message(farm_id)
        else:
            updated_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
            recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
            await discord_interaction.response.edit_message(
                embed=build_farm_dashboard_embed(farm_record, updated_tables, recent_entries),
                view=build_farm_dashboard_buttons(farm_record, updated_tables),
            )
        return

    if action_name == "robrun_add_table":
        added_table = add_grow_table_to_farm(DATABASE_FILE_PATH, farm_id)
        if added_table is None:
            await discord_interaction.response.send_message(
                f"Maximum of {MAX_TABLES_PER_FARM} Grow Tables reached for this room.",
                ephemeral=True,
            )
            return
        updated_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_farm_dashboard_embed(farm_record, updated_tables, recent_entries),
            view=build_farm_dashboard_buttons(farm_record, updated_tables),
        )
        return

    if action_name == "robrun_toggle_formula":
        next_formula = (
            FORMULA_TIME_REDUCTION
            if farm_record["formula_mode"] == FORMULA_SPEED_MULTIPLIER
            else FORMULA_SPEED_MULTIPLIER
        )
        updated_farm = update_farm_fields(DATABASE_FILE_PATH, farm_id, {"formula_mode": next_formula})
        table_records = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_farm_dashboard_embed(updated_farm, table_records, recent_entries),
            view=build_farm_dashboard_buttons(updated_farm, table_records),
        )
        return

    if action_name == "robrun_toggle_warning":
        new_warning_value = 0 if farm_record["warning_five_minutes_enabled"] else 1
        updated_farm = update_farm_fields(
            DATABASE_FILE_PATH,
            farm_id,
            {"warning_five_minutes_enabled": new_warning_value},
        )
        table_records = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        recent_entries = list_recent_harvest_entries(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_farm_dashboard_embed(updated_farm, table_records, recent_entries),
            view=build_farm_dashboard_buttons(updated_farm, table_records),
        )
        return

    if action_name == "robrun_open_notoriety":
        await discord_interaction.response.send_modal(
            RoomNotorietyModal(
                farm_record,
                handle_room_notoriety_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_wipe_prompt":
        await discord_interaction.response.send_message(
            f"Confirm wipe reset for **{farm_record['farm_name']}**? This clears harvest history and stops all tables (your tables, boosters, and bushes stay saved).",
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
        await refresh_farm_dashboard_message(farm_id)
        return


async def process_table_button_interaction(discord_interaction, action_name, table_id_text):
    try:
        table_id = int(table_id_text)
    except ValueError:
        return

    table_record = find_table_by_id(DATABASE_FILE_PATH, table_id)
    if table_record is None:
        await discord_interaction.response.send_message("That table no longer exists.", ephemeral=True)
        return

    farm_record = find_farm_by_id(DATABASE_FILE_PATH, table_record["farm_id"])
    if farm_record is None:
        await discord_interaction.response.send_message("That farm no longer exists.", ephemeral=True)
        return

    if not can_user_control_farm(discord_interaction, farm_record):
        await discord_interaction.response.send_message(
            "Only this personal farm's owner (or a server admin) can control its tables.",
            ephemeral=True,
        )
        return

    farm_id = farm_record["farm_id"]

    if action_name in ("robrun_table_harvest", "robrun_table_harvest_from_ping"):
        cycle_seconds, average_payout = compute_table_cycle_and_average_payout(farm_record, table_record)
        current_unix_time = int(time.time())
        next_ready_unix = current_unix_time + cycle_seconds

        updated_table = record_table_harvest_and_restart(
            database_file_path=DATABASE_FILE_PATH,
            farm_id=farm_id,
            table_id=table_id,
            table_number=table_record["table_number"],
            harvested_by_user_id=discord_interaction.user.id,
            harvested_by_name=discord_interaction.user.display_name,
            current_unix_time=current_unix_time,
            next_ready_unix_time=next_ready_unix,
            estimated_payout=average_payout,
        )

        if action_name == "robrun_table_harvest_from_ping":
            await discord_interaction.response.edit_message(
                content=(
                    f"✅ **{farm_record['farm_name']} — Table {updated_table['table_number']}** "
                    f"harvested by {discord_interaction.user.mention} — next ready <t:{next_ready_unix}:R> (at <t:{next_ready_unix}:t>)."
                ),
                view=None,
            )
        else:
            all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
            await discord_interaction.response.edit_message(
                embed=build_table_control_embed(farm_record, updated_table),
                view=build_table_control_buttons(updated_table, len(all_tables)),
            )
        await refresh_farm_dashboard_message(farm_id)
        return

    if action_name == "robrun_table_start":
        cycle_seconds, _ = compute_table_cycle_and_average_payout(farm_record, table_record)
        current_unix_time = int(time.time())
        next_ready_unix = current_unix_time + cycle_seconds
        skip_harvest_warning = 1 if cycle_seconds <= HARVEST_WARNING_SECONDS else 0

        updated_table = update_table_fields(
            DATABASE_FILE_PATH,
            table_id,
            {
                "is_timer_running": 1,
                "timer_started_at_unix": current_unix_time,
                "timer_ready_at_unix": next_ready_unix,
                "five_minute_warning_sent": skip_harvest_warning,
                "ready_alert_sent": 0,
            },
        )
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_table_control_embed(farm_record, updated_table),
            view=build_table_control_buttons(updated_table, len(all_tables)),
        )
        await refresh_farm_dashboard_message(farm_id)
        return

    if action_name in ("robrun_table_stop", "robrun_table_stop_from_ping"):
        updated_table = update_table_fields(
            DATABASE_FILE_PATH,
            table_id,
            {
                "is_timer_running": 0,
                "timer_started_at_unix": None,
                "timer_ready_at_unix": None,
                "five_minute_warning_sent": 0,
                "ready_alert_sent": 0,
            },
        )
        if action_name == "robrun_table_stop_from_ping":
            await discord_interaction.response.edit_message(
                content=(
                    f"⏸️ **{farm_record['farm_name']} — Table {updated_table['table_number']}** "
                    f"stopped by {discord_interaction.user.mention}."
                ),
                view=None,
            )
        else:
            all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
            await discord_interaction.response.edit_message(
                embed=build_table_control_embed(farm_record, updated_table),
                view=build_table_control_buttons(updated_table, len(all_tables)),
            )
        await refresh_farm_dashboard_message(farm_id)
        return

    if action_name in (
        "robrun_table_cycle_fan",
        "robrun_table_cycle_pump",
        "robrun_table_cycle_uv",
        "robrun_table_reset_boosters",
        "robrun_table_clear_custom",
    ):
        fields_to_update = {}
        if action_name == "robrun_table_cycle_fan":
            fields_to_update["fan_count"] = (clamp_booster_count(table_record["fan_count"]) + 1) % (MAX_BOOSTERS_PER_TYPE + 1)
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_table_cycle_pump":
            fields_to_update["water_pump_count"] = (clamp_booster_count(table_record["water_pump_count"]) + 1) % (MAX_BOOSTERS_PER_TYPE + 1)
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_table_cycle_uv":
            fields_to_update["uv_lamp_count"] = (clamp_booster_count(table_record["uv_lamp_count"]) + 1) % (MAX_BOOSTERS_PER_TYPE + 1)
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_table_reset_boosters":
            fields_to_update["fan_count"] = 0
            fields_to_update["water_pump_count"] = 0
            fields_to_update["uv_lamp_count"] = 0
            fields_to_update["custom_duration_minutes"] = None
        elif action_name == "robrun_table_clear_custom":
            fields_to_update["custom_duration_minutes"] = None

        updated_table = update_table_fields(DATABASE_FILE_PATH, table_id, fields_to_update)
        all_tables = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
        await discord_interaction.response.edit_message(
            embed=build_table_control_embed(farm_record, updated_table),
            view=build_table_control_buttons(updated_table, len(all_tables)),
        )
        await refresh_farm_dashboard_message(farm_id)
        return

    if action_name == "robrun_table_open_sync":
        await discord_interaction.response.send_modal(
            SyncTableRemainingTimeModal(
                table_id,
                table_record["table_number"],
                farm_record["farm_name"],
                handle_table_sync_modal_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_table_open_bushes":
        await discord_interaction.response.send_modal(
            TableBushesSetupModal(
                table_record,
                farm_record["farm_name"],
                handle_table_bushes_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_table_open_custom":
        await discord_interaction.response.send_modal(
            CustomTableCycleMinutesModal(
                table_id,
                table_record["table_number"],
                farm_record["farm_name"],
                table_record["custom_duration_minutes"],
                handle_table_custom_minutes_submission,
                on_error_handler=send_interaction_error_reply,
            )
        )
        return

    if action_name == "robrun_table_delete":
        was_deleted = delete_grow_table(DATABASE_FILE_PATH, farm_id, table_id)
        if not was_deleted:
            await discord_interaction.response.send_message(
                "A Grow Room must keep at least 1 table.",
                ephemeral=True,
            )
            return
        await discord_interaction.response.edit_message(
            content=f"🗑️ Removed **Table {table_record['table_number']}** from **{farm_record['farm_name']}**.",
            embed=None,
            view=None,
        )
        await refresh_farm_dashboard_message(farm_id)
        return


@tasks.loop(seconds=15)
async def check_and_send_farm_timer_alerts():
    try:
        current_unix_time = int(time.time())
        running_tables = list_running_tables_with_farms(DATABASE_FILE_PATH)

        # Group running tables by farm so each Grow Room sends ONE consolidated ping when the last table finishes
        running_tables_by_farm = {}
        for table_entry in running_tables:
            farm_id = table_entry["farm_id"]
            if farm_id not in running_tables_by_farm:
                running_tables_by_farm[farm_id] = []
            running_tables_by_farm[farm_id].append(table_entry)

        farms_needing_dashboard_refresh = set()

        for farm_id, farm_running_tables in running_tables_by_farm.items():
            farm_meta = farm_running_tables[0]
            last_ready_unix = max(entry["timer_ready_at_unix"] for entry in farm_running_tables)
            seconds_until_last_ready = last_ready_unix - current_unix_time
            table_count = len(farm_running_tables)

            ping_mention = build_ping_target_mention(farm_meta)
            ping_prefix = f"{ping_mention} " if ping_mention.startswith("<@") else ""
            room_scope_label = (
                f"Table {farm_running_tables[0]['table_number']}"
                if table_count == 1
                else f"All {table_count} tables"
            )

            has_unnotified_ready = any(not entry["ready_alert_sent"] for entry in farm_running_tables)
            if has_unnotified_ready and seconds_until_last_ready <= 0:
                alert_channel = await fetch_text_channel(farm_meta["channel_id"])
                if alert_channel is None:
                    capture_and_store_bot_error(
                        f"alert_ready_channel_missing:farm_{farm_id}",
                        RuntimeError(
                            f"Could not access Discord channel {farm_meta['channel_id']} for farm '{farm_meta['farm_name']}'."
                        ),
                    )
                    continue

                try:
                    await alert_channel.send(
                        content=(
                            f"🌿 {ping_prefix}**{farm_meta['farm_name']}** — **FINAL HARVEST:** {room_scope_label} "
                            f"{'is' if table_count == 1 else 'are'} **READY TO HARVEST NOW!**\n"
                            "Click **Harvested All (Sync & Restart)** once collected to sync every table for the next cycle."
                        ),
                        allowed_mentions=discord.AllowedMentions(users=True, roles=True),
                        view=build_room_ready_ping_buttons(farm_id),
                    )
                    print(
                        f"[ALERT] Sent final harvest ping for farm #{farm_id} ({farm_meta['farm_name']}) "
                        f"to channel {farm_meta['channel_id']}."
                    )
                except discord.Forbidden as permission_error:
                    capture_and_store_bot_error(f"alert_ready_forbidden:farm_{farm_id}", permission_error)
                except discord.HTTPException as send_error:
                    capture_and_store_bot_error(f"alert_ready:farm_{farm_id}", send_error)
                    continue

                for entry in farm_running_tables:
                    update_table_fields(
                        DATABASE_FILE_PATH,
                        entry["table_id"],
                        {"ready_alert_sent": 1, "five_minute_warning_sent": 1},
                    )
                farms_needing_dashboard_refresh.add(farm_id)
                continue

            has_unnotified_warning = any(
                not entry["five_minute_warning_sent"] and not entry["ready_alert_sent"]
                for entry in farm_running_tables
            )
            should_send_warning = (
                bool(farm_meta["warning_five_minutes_enabled"])
                and has_unnotified_warning
                and 0 < seconds_until_last_ready <= HARVEST_WARNING_SECONDS
            )
            if should_send_warning:
                alert_channel = await fetch_text_channel(farm_meta["channel_id"])
                if alert_channel is None:
                    capture_and_store_bot_error(
                        f"alert_1m_channel_missing:farm_{farm_id}",
                        RuntimeError(
                            f"Could not access Discord channel {farm_meta['channel_id']} for farm '{farm_meta['farm_name']}'."
                        ),
                    )
                    continue

                try:
                    await alert_channel.send(
                        content=(
                            f"⏳ {ping_prefix}**{farm_meta['farm_name']}** — **1-Minute Warning to Harvest:** "
                            f"{room_scope_label} ready **<t:{last_ready_unix}:R>** (at <t:{last_ready_unix}:t>) — get ready to harvest!"
                        ),
                        allowed_mentions=discord.AllowedMentions(users=True, roles=True),
                    )
                    print(
                        f"[ALERT] Sent 1-minute harvest warning for farm #{farm_id} ({farm_meta['farm_name']}) "
                        f"to channel {farm_meta['channel_id']}."
                    )
                except discord.Forbidden as permission_error:
                    capture_and_store_bot_error(f"alert_1m_forbidden:farm_{farm_id}", permission_error)
                except discord.HTTPException as send_error:
                    capture_and_store_bot_error(f"alert_1m_warning:farm_{farm_id}", send_error)
                    continue

                for entry in farm_running_tables:
                    update_table_fields(
                        DATABASE_FILE_PATH,
                        entry["table_id"],
                        {"five_minute_warning_sent": 1},
                    )

        for farm_id in farms_needing_dashboard_refresh:
            await refresh_farm_dashboard_message(farm_id)
    except Exception as loop_error:
        capture_and_store_bot_error("alert_loop", loop_error)


@check_and_send_farm_timer_alerts.error
async def handle_alert_loop_error(error_details):
    capture_and_store_bot_error("alert_loop", error_details)


@check_and_send_farm_timer_alerts.before_loop
async def wait_until_bot_ready_for_alerts():
    await bot_client.wait_until_ready()


def collect_discord_channels_and_roles_for_web():
    channels_list = []
    roles_list = []
    members_list = []

    for guild in bot_client.guilds:
        bot_member = guild.me
        for text_channel in guild.text_channels:
            if bot_member is not None:
                permissions = text_channel.permissions_for(bot_member)
                if not (permissions.view_channel and permissions.send_messages):
                    continue
            channels_list.append(
                {
                    "guildId": str(guild.id),
                    "guildName": guild.name,
                    "channelId": str(text_channel.id),
                    "channelName": text_channel.name,
                }
            )
        for role in guild.roles:
            if role.is_default() or role.managed:
                continue
            roles_list.append(
                {
                    "guildId": str(guild.id),
                    "roleId": str(role.id),
                    "roleName": role.name,
                }
            )
        if bot_client.intents.members:
            human_members = [member for member in guild.members if not member.bot]
            human_members.sort(key=lambda member: member.display_name.lower())
            for member in human_members:
                members_list.append(
                    {
                        "guildId": str(guild.id),
                        "userId": str(member.id),
                        "displayName": member.display_name,
                        "username": member.name,
                    }
                )

    return {
        "channels": channels_list,
        "roles": roles_list,
        "members": members_list,
        "membersIntentEnabled": bool(bot_client.intents.members),
    }


async def post_initial_discord_dashboard_for_web_farm(farm_id):
    farm_record = find_farm_by_id(DATABASE_FILE_PATH, farm_id)
    if farm_record is None:
        return
    target_channel = await fetch_text_channel(farm_record["channel_id"])
    if target_channel is None:
        return

    table_records = list_tables_for_farm(DATABASE_FILE_PATH, farm_id)
    dashboard_embed = build_farm_dashboard_embed(farm_record, table_records, [])
    dashboard_buttons = build_farm_dashboard_buttons(farm_record, table_records)
    try:
        sent_message = await target_channel.send(embed=dashboard_embed, view=dashboard_buttons)
        update_farm_fields(
            DATABASE_FILE_PATH,
            farm_id,
            {
                "dashboard_channel_id": sent_message.channel.id,
                "dashboard_message_id": sent_message.id,
            },
        )
    except (discord.Forbidden, discord.HTTPException) as send_error:
        capture_and_store_bot_error(f"web_create_dashboard:farm_{farm_id}", send_error)


async def trigger_web_test_alarm_in_discord(farm_record, actor_name):
    alert_channel = await fetch_text_channel(farm_record["channel_id"])
    if alert_channel is None:
        raise RuntimeError(f"Could not access Discord channel {farm_record['channel_id']} for test alarm.")
    ping_mention = build_ping_target_mention(farm_record)
    has_ping_target = ping_mention.startswith("<@")
    ping_prefix = f"{ping_mention} " if has_ping_target else ""
    await alert_channel.send(
        content=(
            f"🧪 **[WEB TEST ALARM]** 🌿 {ping_prefix}**{farm_record['farm_name']}** "
            f"live Railway website sync is connected! (Triggered from website by {actor_name})"
        ),
        allowed_mentions=discord.AllowedMentions(users=True, roles=True),
        view=build_test_alarm_buttons(),
    )
    return {
        "channelId": str(alert_channel.id),
        "channelName": getattr(alert_channel, "name", str(alert_channel.id)),
        "pingMention": ping_mention,
        "hasPingTarget": has_ping_target,
    }


async def ensure_web_sync_server_running():
    global web_sync_runner
    if web_sync_runner is not None:
        return

    listen_port = int(os.getenv("PORT", "8080"))
    web_app = build_web_sync_aiohttp_app(
        database_file_path=DATABASE_FILE_PATH,
        on_farm_updated_callback=refresh_farm_dashboard_message,
        on_test_alarm_callback=trigger_web_test_alarm_in_discord,
        list_discord_targets_callback=collect_discord_channels_and_roles_for_web,
        on_farm_created_callback=post_initial_discord_dashboard_for_web_farm,
    )
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", listen_port)
    await site.start()
    web_sync_runner = runner
    passcode_ready = bool(os.getenv("WEB_SYNC_PASSCODE", "").strip())
    print(f"Web sync API listening on 0.0.0.0:{listen_port} | Passcode configured: {passcode_ready}")


async def sync_slash_commands_on_startup(
    command_tree,
    connected_guilds,
    configured_guild_id_text,
    error_reporter=None,
):
    saved_global_commands = list(command_tree.get_commands())
    if not saved_global_commands:
        return False

    cleaned_guild_id_text = (configured_guild_id_text or "").strip()

    if cleaned_guild_id_text and cleaned_guild_id_text.isascii() and cleaned_guild_id_text.isdigit():
        target_guild_id = int(cleaned_guild_id_text)
        if target_guild_id > 0:
            target_guild = discord.Object(id=target_guild_id)

            command_tree.clear_commands(guild=target_guild)
            command_tree.copy_global_to(guild=target_guild)
            try:
                await command_tree.sync(guild=target_guild)
            except (discord.Forbidden, discord.HTTPException) as guild_sync_error:
                if error_reporter is not None:
                    error_reporter(f"startup:sync_guild_commands:{target_guild_id}", guild_sync_error)
                return False

            # Clear stale global commands so Discord does not show both global and guild copies.
            did_clear_global_commands = True
            command_tree.clear_commands(guild=None)
            try:
                await command_tree.sync()
            except (discord.Forbidden, discord.HTTPException) as global_clear_error:
                did_clear_global_commands = False
                if error_reporter is not None:
                    error_reporter("startup:clear_global_commands", global_clear_error)
            finally:
                for global_command in saved_global_commands:
                    command_tree.add_command(global_command, override=True)

            if did_clear_global_commands:
                print(f"Synced slash commands to guild {target_guild_id} and cleared stale global commands.")
            else:
                print(f"Synced slash commands to guild {target_guild_id} (failed to clear stale global commands).")
            return did_clear_global_commands

    if cleaned_guild_id_text and error_reporter is not None:
        error_reporter(
            "startup:DISCORD_GUILD_ID",
            ValueError(
                f"DISCORD_GUILD_ID must be a numeric Server ID, got '{cleaned_guild_id_text}'. "
                "Falling back to global sync."
            ),
        )

    try:
        await command_tree.sync()
    except (discord.Forbidden, discord.HTTPException) as global_sync_error:
        if error_reporter is not None:
            error_reporter("startup:sync_global_commands", global_sync_error)
        return False

    # Clear stale guild-scoped commands from connected servers so switching to global mode avoids duplicates.
    all_guilds_cleared = True
    for connected_guild in connected_guilds:
        command_tree.clear_commands(guild=connected_guild)
        try:
            await command_tree.sync(guild=connected_guild)
        except (discord.Forbidden, discord.HTTPException) as guild_clear_error:
            all_guilds_cleared = False
            if error_reporter is not None:
                error_reporter(f"startup:clear_guild_commands:{connected_guild.id}", guild_clear_error)

    if cleaned_guild_id_text:
        print("Synced global slash commands and cleared stale guild commands (DISCORD_GUILD_ID was non-numeric).")
    else:
        print("Synced global slash commands and cleared stale guild commands.")
    return all_guilds_cleared


@bot_client.event
async def on_ready():
    global has_synced_slash_commands, is_syncing_slash_commands
    await ensure_web_sync_server_running()

    if not has_synced_slash_commands and not is_syncing_slash_commands:
        is_syncing_slash_commands = True
        try:
            has_synced_slash_commands = await sync_slash_commands_on_startup(
                command_tree=slash_command_tree,
                connected_guilds=bot_client.guilds,
                configured_guild_id_text=os.getenv("DISCORD_GUILD_ID", ""),
                error_reporter=capture_and_store_bot_error,
            )
        finally:
            is_syncing_slash_commands = False

    if bot_client.intents.members:
        for connected_guild in bot_client.guilds:
            if not connected_guild.chunked:
                try:
                    await connected_guild.chunk(cache=True)
                except Exception as chunk_error:
                    capture_and_store_bot_error(f"guild_chunk:{connected_guild.id}", chunk_error)

    if not check_and_send_farm_timer_alerts.is_running():
        check_and_send_farm_timer_alerts.start()

    print(f"Logged in as {bot_client.user} | SQLite DB: {DATABASE_FILE_PATH}")


def start_discord_bot():
    discord_bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not discord_bot_token:
        raise RuntimeError(
            "Missing DISCORD_BOT_TOKEN environment variable. Copy .env.example to .env and add your bot token."
        )
    try:
        bot_client.run(discord_bot_token)
    except discord.errors.PrivilegedIntentsRequired:
        # Restart cleanly without Server Members Intent if not toggled on yet in Discord Developer Portal
        if os.getenv("ROBRUN_DISABLE_MEMBERS_INTENT") == "1":
            raise
        print(
            "[WARN] Server Members Intent is disabled in Discord Developer Portal — "
            "restarting without member dropdown list. Toggle SERVER MEMBERS INTENT on in Bot settings to populate member pickers on the website."
        )
        os.environ["ROBRUN_DISABLE_MEMBERS_INTENT"] = "1"
        if os.name == "nt":
            raise SystemExit(subprocess.call([sys.executable] + sys.argv))
        os.execv(sys.executable, [sys.executable] + sys.argv)


if __name__ == "__main__":
    start_discord_bot()
