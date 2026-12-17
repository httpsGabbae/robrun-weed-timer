from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from define_roulette_variants_and_payout_rules import (
    classify_roulette_number,
    get_valid_numbers_for_variant,
)
from define_sqlite_database_models_and_connection import (
    BetRecord,
    GameProfile,
    SessionRecord,
    SpinRecord,
)


def query_filtered_spins(
    database_session: Session,
    session_id: int | None = None,
    last_n: int | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> list[SpinRecord]:
    query = select(SpinRecord)

    if session_id is not None:
        query = query.where(SpinRecord.session_id == session_id)
    if start_date is not None:
        query = query.where(SpinRecord.detected_at >= start_date)
    if end_date is not None:
        query = query.where(SpinRecord.detected_at <= end_date)

    if last_n is not None and last_n > 0:
        recent_query = query.order_by(SpinRecord.detected_at.desc(), SpinRecord.id.desc()).limit(last_n)
        recent_spins = list(database_session.execute(recent_query).scalars().all())
        recent_spins.reverse()
        return recent_spins

    ordered_query = query.order_by(SpinRecord.detected_at.asc(), SpinRecord.id.asc())
    return list(database_session.execute(ordered_query).scalars().all())


def resolve_variant_for_query(
    database_session: Session,
    session_id: int | None = None,
    requested_variant: str | None = None,
) -> tuple[str, list[str] | None]:
    if requested_variant:
        return requested_variant.strip().lower(), None

    if session_id is not None:
        session_row = database_session.get(SessionRecord, session_id)
        if session_row and session_row.game_profile_id:
            profile = database_session.get(GameProfile, session_row.game_profile_id)
            if profile:
                custom_numbers = (profile.recognition_settings or {}).get("custom_numbers")
                return profile.roulette_variant, custom_numbers

    return "european", None


def calculate_number_frequency_table(
    spins: list[SpinRecord],
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> dict[str, Any]:
    valid_numbers = get_valid_numbers_for_variant(roulette_variant, custom_numbers)
    total_spins = len(spins)
    counts = Counter(spin.winning_number for spin in spins)
    last_seen_index_by_number: dict[str, int] = {}
    for spin_index, spin in enumerate(spins):
        last_seen_index_by_number[spin.winning_number] = spin_index

    all_numbers_ordered = list(valid_numbers)
    for observed_number in counts:
        if observed_number not in all_numbers_ordered:
            all_numbers_ordered.append(observed_number)

    slot_count = max(len(valid_numbers), 1)
    theoretical_pct = round(100.0 / slot_count, 4)

    entries: list[dict[str, Any]] = []
    for number_text in all_numbers_ordered:
        observed_count = counts.get(number_text, 0)
        observed_pct = round((observed_count / total_spins) * 100.0, 2) if total_spins > 0 else 0.0
        deviation_pct = round(observed_pct - theoretical_pct, 2) if total_spins > 0 else 0.0
        last_seen_index = last_seen_index_by_number.get(number_text)
        spins_since_last_seen = (
            (total_spins - 1) - last_seen_index if last_seen_index is not None else None
        )
        never_seen = last_seen_index is None
        try:
            classification = classify_roulette_number(
                number_text,
                roulette_variant=roulette_variant,
                custom_numbers=custom_numbers,
            )
            color = classification["color"]
        except ValueError:
            color = "green" if number_text in {"0", "00"} else "black"

        entries.append(
            {
                "number": number_text,
                "color": color,
                "count": observed_count,
                "observed_pct": observed_pct,
                "theoretical_pct": round(theoretical_pct, 2),
                "deviation_pct": deviation_pct,
                "spins_since_last_seen": spins_since_last_seen,
                "never_seen": never_seen,
            }
        )

    def _number_sort_key(number_text: str) -> tuple[int, str]:
        if number_text == "0":
            return (0, "0")
        if number_text == "00":
            return (1, "00")
        if number_text.isdigit():
            return (int(number_text) + 2, number_text)
        return (1000, number_text)

    if total_spins > 0:
        hot_numbers = sorted(
            [item for item in entries if item["count"] > 0],
            key=lambda item: (
                -int(item["count"]),
                int(item["spins_since_last_seen"]) if item["spins_since_last_seen"] is not None else total_spins,
                _number_sort_key(item["number"]),
            ),
        )[:5]
        cold_numbers = sorted(
            entries,
            key=lambda item: (
                int(item["count"]),
                -(int(item["spins_since_last_seen"]) if item["spins_since_last_seen"] is not None else total_spins + 1),
                _number_sort_key(item["number"]),
            ),
        )[:5]
        most_overdue_numbers = sorted(
            entries,
            key=lambda item: (
                0 if item["never_seen"] else 1,
                -(int(item["spins_since_last_seen"]) if item["spins_since_last_seen"] is not None else total_spins + 1),
                int(item["count"]),
                _number_sort_key(item["number"]),
            ),
        )[:5]
    else:
        hot_numbers = []
        cold_numbers = []
        most_overdue_numbers = []

    return {
        "total_spins": total_spins,
        "variant": roulette_variant,
        "theoretical_number_pct": round(theoretical_pct, 2),
        "frequencies": entries,
        "hot_numbers": hot_numbers,
        "cold_numbers": cold_numbers,
        "most_overdue_numbers": most_overdue_numbers,
    }


def calculate_category_distributions(
    spins: list[SpinRecord],
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> dict[str, Any]:
    total_spins = len(spins)

    color_counts = {"red": 0, "black": 0, "green": 0}
    parity_counts = {"odd": 0, "even": 0, "zero": 0}
    range_counts = {"low": 0, "high": 0, "zero": 0}
    dozen_counts = {"1st": 0, "2nd": 0, "3rd": 0, "zero": 0}
    column_counts = {"1st": 0, "2nd": 0, "3rd": 0, "zero": 0}

    for spin in spins:
        try:
            info = classify_roulette_number(
                spin.winning_number,
                roulette_variant=roulette_variant,
                custom_numbers=custom_numbers,
            )
        except ValueError:
            info = classify_roulette_number(
                spin.winning_number,
                roulette_variant="american" if spin.winning_number == "00" else "european",
            )

        color_counts[info["color"]] = color_counts.get(info["color"], 0) + 1

        if info["is_zero"]:
            parity_counts["zero"] += 1
            range_counts["zero"] += 1
            dozen_counts["zero"] += 1
            column_counts["zero"] += 1
        else:
            if info["parity"]:
                parity_counts[info["parity"]] += 1
            if info["range_group"]:
                range_counts[info["range_group"]] += 1
            if info["dozen"]:
                dozen_counts[info["dozen"]] += 1
            if info["column"]:
                column_counts[info["column"]] += 1

    def to_percentage_block(count_map: dict[str, int]) -> dict[str, dict[str, float | int]]:
        result: dict[str, dict[str, float | int]] = {}
        for key, count in count_map.items():
            pct = round((count / total_spins) * 100.0, 2) if total_spins > 0 else 0.0
            result[key] = {"count": count, "percentage": pct}
        return result

    return {
        "total_spins": total_spins,
        "colors": to_percentage_block(color_counts),
        "parity": to_percentage_block(parity_counts),
        "range_groups": to_percentage_block(range_counts),
        "dozens": to_percentage_block(dozen_counts),
        "columns": to_percentage_block(column_counts),
    }


def _compute_boolean_streak(flags: list[bool]) -> dict[str, int]:
    longest_streak = 0
    running_streak = 0
    for matched in flags:
        if matched:
            running_streak += 1
            if running_streak > longest_streak:
                longest_streak = running_streak
        else:
            running_streak = 0

    current_streak = 0
    for matched in reversed(flags):
        if matched:
            current_streak += 1
        else:
            break

    return {
        "current_streak": current_streak,
        "longest_streak": longest_streak,
    }


def calculate_streak_analysis(
    spins: list[SpinRecord],
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> dict[str, Any]:
    classifications: list[dict[str, Any]] = []
    for spin in spins:
        try:
            info = classify_roulette_number(
                spin.winning_number,
                roulette_variant=roulette_variant,
                custom_numbers=custom_numbers,
            )
        except ValueError:
            info = classify_roulette_number(
                spin.winning_number,
                roulette_variant="american" if spin.winning_number == "00" else "european",
            )
        classifications.append(info)

    streaks = {
        "red": _compute_boolean_streak([item["color"] == "red" for item in classifications]),
        "black": _compute_boolean_streak([item["color"] == "black" for item in classifications]),
        "green": _compute_boolean_streak([item["color"] == "green" for item in classifications]),
        "odd": _compute_boolean_streak([item["parity"] == "odd" for item in classifications]),
        "even": _compute_boolean_streak([item["parity"] == "even" for item in classifications]),
        "high": _compute_boolean_streak([item["range_group"] == "high" for item in classifications]),
        "low": _compute_boolean_streak([item["range_group"] == "low" for item in classifications]),
    }

    longest_repeat_count = 0
    longest_repeat_number: str | None = None
    running_repeat_count = 0
    previous_number: str | None = None

    for item in classifications:
        current_number = item["number"]
        if current_number == previous_number:
            running_repeat_count += 1
        else:
            running_repeat_count = 1
            previous_number = current_number

        if running_repeat_count > longest_repeat_count:
            longest_repeat_count = running_repeat_count
            longest_repeat_number = current_number

    current_repeat_count = 0
    current_repeat_number: str | None = None
    if classifications:
        current_repeat_number = classifications[-1]["number"]
        for item in reversed(classifications):
            if item["number"] == current_repeat_number:
                current_repeat_count += 1
            else:
                break

    active_color_streak = {"color": None, "length": 0}
    if classifications:
        last_color = classifications[-1]["color"]
        active_color_streak = {
            "color": last_color,
            "length": streaks[last_color]["current_streak"],
        }

    return {
        "total_spins": len(spins),
        "streaks": streaks,
        "active_color_streak": active_color_streak,
        "repeated_number": {
            "current_number": current_repeat_number,
            "current_streak": current_repeat_count,
            "longest_number": longest_repeat_number,
            "longest_streak": longest_repeat_count,
        },
    }


def calculate_analytics_overview(
    database_session: Session,
    session_id: int | None = None,
    last_n: int | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    requested_variant: str | None = None,
) -> dict[str, Any]:
    variant, custom_numbers = resolve_variant_for_query(
        database_session,
        session_id=session_id,
        requested_variant=requested_variant,
    )
    spins = query_filtered_spins(
        database_session,
        session_id=session_id,
        last_n=last_n,
        start_date=start_date,
        end_date=end_date,
    )

    distributions = calculate_category_distributions(
        spins,
        roulette_variant=variant,
        custom_numbers=custom_numbers,
    )
    streak_analysis = calculate_streak_analysis(
        spins,
        roulette_variant=variant,
        custom_numbers=custom_numbers,
    )
    frequency_report = calculate_number_frequency_table(
        spins,
        roulette_variant=variant,
        custom_numbers=custom_numbers,
    )

    latest_spin_summary = None
    if spins:
        latest_spin = spins[-1]
        try:
            latest_info = classify_roulette_number(
                latest_spin.winning_number,
                roulette_variant=variant,
                custom_numbers=custom_numbers,
            )
        except ValueError:
            latest_info = classify_roulette_number(
                latest_spin.winning_number,
                roulette_variant="american" if latest_spin.winning_number == "00" else "european",
            )
        latest_spin_summary = {
            "id": latest_spin.id,
            "session_id": latest_spin.session_id,
            "sequence_number": latest_spin.sequence_number,
            "winning_number": latest_spin.winning_number,
            "winning_color": latest_spin.winning_color,
            "parity": latest_info["parity"],
            "range_group": latest_info["range_group"],
            "dozen": latest_info["dozen"],
            "column": latest_info["column"],
            "verification_status": latest_spin.verification_status,
            "detected_at": latest_spin.detected_at.isoformat(),
        }

    most_frequent = sorted(
        [entry for entry in frequency_report["frequencies"] if entry["count"] > 0],
        key=lambda item: (-item["count"], item["number"]),
    )[:5]

    return {
        "total_spins": len(spins),
        "variant": variant,
        "latest_spin": latest_spin_summary,
        "red_percentage": distributions["colors"]["red"]["percentage"],
        "black_percentage": distributions["colors"]["black"]["percentage"],
        "green_percentage": distributions["colors"]["green"]["percentage"],
        "odd_percentage": distributions["parity"]["odd"]["percentage"],
        "even_percentage": distributions["parity"]["even"]["percentage"],
        "low_percentage": distributions["range_groups"]["low"]["percentage"],
        "high_percentage": distributions["range_groups"]["high"]["percentage"],
        "distributions": distributions,
        "streaks": streak_analysis,
        "top_observed_numbers": most_frequent,
        "statistical_note": (
            "Observed frequencies reflect historical recorded spins only. Each roulette spin is an "
            "independent random event and past frequency deviations do not predict future outcomes."
        ),
    }


def calculate_sessions_analytics_summary(database_session: Session) -> list[dict[str, Any]]:
    sessions = list(
        database_session.execute(
            select(SessionRecord).order_by(SessionRecord.started_at.desc(), SessionRecord.id.desc())
        ).scalars().all()
    )

    summaries: list[dict[str, Any]] = []
    for session_row in sessions:
        spins = list(
            database_session.execute(
                select(SpinRecord).where(SpinRecord.session_id == session_row.id)
            ).scalars().all()
        )
        bets = list(
            database_session.execute(
                select(BetRecord).where(BetRecord.session_id == session_row.id)
            ).scalars().all()
        )
        settled_bets = [bet for bet in bets if bet.status in {"won", "lost"}]
        total_wagered = round(sum(bet.amount for bet in settled_bets), 2)
        total_returns = round(sum(bet.payout for bet in settled_bets), 2)
        net_profit = round(sum(bet.net_profit for bet in settled_bets), 2)
        wins_count = sum(1 for bet in settled_bets if bet.status == "won")
        win_rate = round((wins_count / len(settled_bets)) * 100.0, 2) if settled_bets else 0.0

        summaries.append(
            {
                "session_id": session_row.id,
                "name": session_row.name,
                "status": session_row.status,
                "currency": session_row.currency,
                "starting_bankroll": round(session_row.starting_bankroll, 2),
                "ending_bankroll": (
                    round(session_row.ending_bankroll, 2)
                    if session_row.ending_bankroll is not None
                    else round(session_row.starting_bankroll + net_profit, 2)
                ),
                "spin_count": len(spins),
                "bet_count": len(bets),
                "settled_bet_count": len(settled_bets),
                "total_wagered": total_wagered,
                "total_returns": total_returns,
                "net_profit": net_profit,
                "win_rate": win_rate,
                "started_at": session_row.started_at.isoformat(),
                "ended_at": session_row.ended_at.isoformat() if session_row.ended_at else None,
            }
        )

    return summaries
