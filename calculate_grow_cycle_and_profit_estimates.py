BASE_GROW_DURATION_SECONDS = 3600

FAN_BOOST_PERCENT = 12
WATER_PUMP_BOOST_PERCENT = 14
UV_LAMP_BOOST_PERCENT = 24
MAX_BOOSTERS_PER_TYPE = 3

UNCOMMON_BAG_VALUE_DOLLARS = 4000
EPIC_BAG_VALUE_DOLLARS = 6000
LEGENDARY_BAG_VALUE_DOLLARS = 8000

MINIMUM_BAGS_PER_BUSH = 2
AVERAGE_BAGS_PER_BUSH = 3
MAXIMUM_BAGS_PER_BUSH = 4

FIVE_MINUTE_WARNING_SECONDS = 300
MINIMUM_ALLOWED_CYCLE_SECONDS = 60

FORMULA_TIME_REDUCTION = "time_reduction"
FORMULA_SPEED_MULTIPLIER = "speed_multiplier"


def clamp_booster_count(raw_count):
    return max(0, min(MAX_BOOSTERS_PER_TYPE, int(raw_count or 0)))


def calculate_total_booster_percent(fan_count, water_pump_count, uv_lamp_count):
    safe_fan_count = clamp_booster_count(fan_count)
    safe_pump_count = clamp_booster_count(water_pump_count)
    safe_uv_count = clamp_booster_count(uv_lamp_count)

    return (
        (safe_fan_count * FAN_BOOST_PERCENT)
        + (safe_pump_count * WATER_PUMP_BOOST_PERCENT)
        + (safe_uv_count * UV_LAMP_BOOST_PERCENT)
    )


def calculate_grow_cycle_seconds(
    fan_count,
    water_pump_count,
    uv_lamp_count,
    formula_mode,
    custom_duration_minutes,
):
    if custom_duration_minutes is not None and custom_duration_minutes > 0:
        custom_seconds = int(round(custom_duration_minutes * 60))
        return max(custom_seconds, MINIMUM_ALLOWED_CYCLE_SECONDS)

    total_booster_percent = calculate_total_booster_percent(
        fan_count=fan_count,
        water_pump_count=water_pump_count,
        uv_lamp_count=uv_lamp_count,
    )

    if formula_mode == FORMULA_SPEED_MULTIPLIER:
        speed_multiplier = 1.0 + (total_booster_percent / 100.0)
        calculated_seconds = int(round(BASE_GROW_DURATION_SECONDS / speed_multiplier))
    else:
        remaining_time_fraction = 1.0 - (total_booster_percent / 100.0)
        calculated_seconds = int(round(BASE_GROW_DURATION_SECONDS * remaining_time_fraction))

    return max(calculated_seconds, MINIMUM_ALLOWED_CYCLE_SECONDS)


def format_duration_text(total_seconds):
    safe_total_seconds = max(0, int(total_seconds))
    hours = safe_total_seconds // 3600
    remaining_after_hours = safe_total_seconds % 3600
    minutes = remaining_after_hours // 60
    seconds = remaining_after_hours % 60

    if hours > 0 and seconds > 0:
        return f"{hours}h {minutes}m {seconds}s"
    if hours > 0:
        return f"{hours}h {minutes}m"
    if seconds > 0:
        return f"{minutes}m {seconds:02d}s"
    return f"{minutes}m"


def describe_active_boosters(
    fan_count,
    water_pump_count,
    uv_lamp_count,
    formula_mode,
    custom_duration_minutes,
):
    if custom_duration_minutes is not None and custom_duration_minutes > 0:
        custom_seconds = int(round(custom_duration_minutes * 60))
        return f"Custom timer ({format_duration_text(custom_seconds)})"

    safe_fan_count = clamp_booster_count(fan_count)
    safe_pump_count = clamp_booster_count(water_pump_count)
    safe_uv_count = clamp_booster_count(uv_lamp_count)

    active_booster_names = []
    if safe_fan_count > 0:
        active_booster_names.append(f"{safe_fan_count}/{MAX_BOOSTERS_PER_TYPE} Fans (+{safe_fan_count * FAN_BOOST_PERCENT}%)")
    if safe_pump_count > 0:
        active_booster_names.append(
            f"{safe_pump_count}/{MAX_BOOSTERS_PER_TYPE} Pumps (+{safe_pump_count * WATER_PUMP_BOOST_PERCENT}%)"
        )
    if safe_uv_count > 0:
        active_booster_names.append(f"{safe_uv_count}/{MAX_BOOSTERS_PER_TYPE} UV Lamps (+{safe_uv_count * UV_LAMP_BOOST_PERCENT}%)")

    if not active_booster_names:
        booster_summary = "No boosters (0/3 each)"
    else:
        total_percent = calculate_total_booster_percent(safe_fan_count, safe_pump_count, safe_uv_count)
        booster_summary = f"{', '.join(active_booster_names)} = +{total_percent}%"

    if formula_mode == FORMULA_SPEED_MULTIPLIER:
        formula_label = "Speed formula"
    else:
        formula_label = "Time-reduction formula"

    return f"{booster_summary} | {formula_label}"


def calculate_farm_profit_estimates(
    uncommon_bush_count,
    epic_bush_count,
    legendary_bush_count,
    notoriety_bonus_percent,
    cycle_duration_seconds,
):
    safe_uncommon_count = max(0, int(uncommon_bush_count))
    safe_epic_count = max(0, int(epic_bush_count))
    safe_legendary_count = max(0, int(legendary_bush_count))
    safe_notoriety_bonus = max(0.0, float(notoriety_bonus_percent))
    safe_cycle_seconds = max(MINIMUM_ALLOWED_CYCLE_SECONDS, int(cycle_duration_seconds))

    total_bush_count = safe_uncommon_count + safe_epic_count + safe_legendary_count
    price_multiplier = 1.0 + (safe_notoriety_bonus / 100.0)

    one_bag_per_bush_value = (
        (safe_uncommon_count * UNCOMMON_BAG_VALUE_DOLLARS)
        + (safe_epic_count * EPIC_BAG_VALUE_DOLLARS)
        + (safe_legendary_count * LEGENDARY_BAG_VALUE_DOLLARS)
    ) * price_multiplier

    minimum_harvest_dollars = int(round(one_bag_per_bush_value * MINIMUM_BAGS_PER_BUSH))
    average_harvest_dollars = int(round(one_bag_per_bush_value * AVERAGE_BAGS_PER_BUSH))
    maximum_harvest_dollars = int(round(one_bag_per_bush_value * MAXIMUM_BAGS_PER_BUSH))

    cycles_per_hour = 3600.0 / safe_cycle_seconds
    average_hourly_dollars = int(round(average_harvest_dollars * cycles_per_hour))

    return {
        "total_bush_count": total_bush_count,
        "minimum_harvest_dollars": minimum_harvest_dollars,
        "average_harvest_dollars": average_harvest_dollars,
        "maximum_harvest_dollars": maximum_harvest_dollars,
        "average_hourly_dollars": average_hourly_dollars,
    }
