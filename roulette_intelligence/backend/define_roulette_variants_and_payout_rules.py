import re
from typing import Any


EUROPEAN_RED_NUMBERS = {
    "1", "3", "5", "7", "9", "12", "14", "16", "18",
    "19", "21", "23", "25", "27", "30", "32", "34", "36",
}

EUROPEAN_BLACK_NUMBERS = {
    "2", "4", "6", "8", "10", "11", "13", "15", "17",
    "20", "22", "24", "26", "28", "29", "31", "33", "35",
}

GREEN_NUMBERS = {"0", "00"}

EUROPEAN_VALID_NUMBERS = ["0"] + [str(number) for number in range(1, 37)]
AMERICAN_VALID_NUMBERS = ["0", "00"] + [str(number) for number in range(1, 37)]

DEFAULT_PAYOUT_MULTIPLIERS: dict[str, float] = {
    "straight_up": 35.0,
    "split": 17.0,
    "street": 11.0,
    "corner": 8.0,
    "six_line": 5.0,
    "red": 1.0,
    "black": 1.0,
    "odd": 1.0,
    "even": 1.0,
    "low": 1.0,
    "high": 1.0,
    "dozen": 2.0,
    "column": 2.0,
}

SUPPORTED_BET_TYPES = set(DEFAULT_PAYOUT_MULTIPLIERS.keys())

INSIDE_BET_EXPECTED_COUNTS: dict[str, int] = {
    "straight_up": 1,
    "split": 2,
    "street": 3,
    "corner": 4,
    "six_line": 6,
}


def normalize_roulette_number(raw_number: Any) -> str:
    if raw_number is None:
        raise ValueError("Roulette number cannot be empty.")

    cleaned_text = str(raw_number).strip()
    if not cleaned_text:
        raise ValueError("Roulette number cannot be blank.")

    if cleaned_text == "00":
        return "00"

    if cleaned_text.isdigit():
        return str(int(cleaned_text))

    raise ValueError(f"Invalid roulette number format: '{raw_number}'.")


def get_valid_numbers_for_variant(
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> list[str]:
    normalized_variant = (roulette_variant or "european").strip().lower()

    if normalized_variant == "european":
        return list(EUROPEAN_VALID_NUMBERS)

    if normalized_variant == "american":
        return list(AMERICAN_VALID_NUMBERS)

    if normalized_variant == "custom":
        if custom_numbers:
            normalized_custom_list: list[str] = []
            for raw_item in custom_numbers:
                normalized_item = normalize_roulette_number(raw_item)
                if normalized_item not in normalized_custom_list:
                    normalized_custom_list.append(normalized_item)
            if normalized_custom_list:
                return normalized_custom_list
        return list(EUROPEAN_VALID_NUMBERS)

    raise ValueError(f"Unsupported roulette variant: '{roulette_variant}'.")


def validate_number_for_variant(
    raw_number: Any,
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> str:
    canonical_number = normalize_roulette_number(raw_number)
    valid_numbers = get_valid_numbers_for_variant(roulette_variant, custom_numbers)
    if canonical_number not in valid_numbers:
        raise ValueError(
            f"Number '{canonical_number}' is not valid for '{roulette_variant}' roulette."
        )
    return canonical_number


def classify_roulette_number(
    raw_number: Any,
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> dict[str, Any]:
    canonical_number = validate_number_for_variant(
        raw_number,
        roulette_variant=roulette_variant,
        custom_numbers=custom_numbers,
    )

    if canonical_number in GREEN_NUMBERS:
        return {
            "number": canonical_number,
            "color": "green",
            "parity": None,
            "range_group": None,
            "dozen": None,
            "column": None,
            "is_zero": True,
        }

    numeric_value = int(canonical_number)

    if canonical_number in EUROPEAN_RED_NUMBERS:
        winning_color = "red"
    elif canonical_number in EUROPEAN_BLACK_NUMBERS:
        winning_color = "black"
    else:
        winning_color = "red" if numeric_value % 2 == 1 else "black"

    parity = "odd" if numeric_value % 2 == 1 else "even"

    if 1 <= numeric_value <= 18:
        range_group = "low"
    elif 19 <= numeric_value <= 36:
        range_group = "high"
    else:
        range_group = None

    if 1 <= numeric_value <= 12:
        dozen = "1st"
    elif 13 <= numeric_value <= 24:
        dozen = "2nd"
    elif 25 <= numeric_value <= 36:
        dozen = "3rd"
    else:
        dozen = None

    if 1 <= numeric_value <= 36:
        column_remainder = numeric_value % 3
        if column_remainder == 1:
            column = "1st"
        elif column_remainder == 2:
            column = "2nd"
        else:
            column = "3rd"
    else:
        column = None

    return {
        "number": canonical_number,
        "color": winning_color,
        "parity": parity,
        "range_group": range_group,
        "dozen": dozen,
        "column": column,
        "is_zero": False,
    }


def parse_number_selection_list(selection_text: str) -> list[str]:
    tokens = [token for token in re.split(r"[\s,/|;\-]+", selection_text.strip()) if token]
    if not tokens:
        raise ValueError("Number selection cannot be empty.")

    normalized_numbers: list[str] = []
    for token in tokens:
        canonical_number = normalize_roulette_number(token)
        if canonical_number not in normalized_numbers:
            normalized_numbers.append(canonical_number)
    return normalized_numbers


def normalize_dozen_selection(selection_text: str) -> str:
    cleaned = selection_text.strip().lower()
    if cleaned in {"1", "1st", "first", "1-12", "1st_dozen", "first_dozen", "1st 12"}:
        return "1st"
    if cleaned in {"2", "2nd", "second", "13-24", "2nd_dozen", "second_dozen", "2nd 12"}:
        return "2nd"
    if cleaned in {"3", "3rd", "third", "25-36", "3rd_dozen", "third_dozen", "3rd 12"}:
        return "3rd"
    raise ValueError(f"Unrecognized dozen selection: '{selection_text}'. Use 1st, 2nd, or 3rd.")


def normalize_column_selection(selection_text: str) -> str:
    cleaned = selection_text.strip().lower()
    if cleaned in {"1", "1st", "first", "col1", "column1", "1st_column", "bottom", "row1"}:
        return "1st"
    if cleaned in {"2", "2nd", "second", "col2", "column2", "2nd_column", "middle", "row2"}:
        return "2nd"
    if cleaned in {"3", "3rd", "third", "col3", "column3", "3rd_column", "top", "row3"}:
        return "3rd"
    raise ValueError(f"Unrecognized column selection: '{selection_text}'. Use 1st, 2nd, or 3rd.")


def get_effective_payout_multiplier(
    bet_type: str,
    custom_multipliers: dict[str, float] | None = None,
) -> float:
    normalized_bet_type = bet_type.strip().lower()
    if normalized_bet_type not in DEFAULT_PAYOUT_MULTIPLIERS:
        raise ValueError(f"Unsupported bet type: '{bet_type}'.")

    if custom_multipliers and normalized_bet_type in custom_multipliers:
        override_value = float(custom_multipliers[normalized_bet_type])
        if override_value <= 0:
            raise ValueError(f"Payout multiplier for '{normalized_bet_type}' must be positive.")
        return override_value

    return DEFAULT_PAYOUT_MULTIPLIERS[normalized_bet_type]


def evaluate_bet_outcome(
    bet_type: str,
    selection: str,
    winning_number: str,
    amount: float,
    custom_multipliers: dict[str, float] | None = None,
    roulette_variant: str = "european",
    custom_numbers: list[str] | None = None,
) -> dict[str, Any]:
    if amount <= 0:
        raise ValueError("Bet amount must be greater than zero.")

    normalized_bet_type = bet_type.strip().lower()
    multiplier = get_effective_payout_multiplier(normalized_bet_type, custom_multipliers)
    classification = classify_roulette_number(
        winning_number,
        roulette_variant=roulette_variant,
        custom_numbers=custom_numbers,
    )
    canonical_winner = classification["number"]

    is_winner = False

    if normalized_bet_type in INSIDE_BET_EXPECTED_COUNTS:
        selected_numbers = parse_number_selection_list(selection)
        is_winner = canonical_winner in selected_numbers
    elif normalized_bet_type == "red":
        is_winner = classification["color"] == "red"
    elif normalized_bet_type == "black":
        is_winner = classification["color"] == "black"
    elif normalized_bet_type == "odd":
        is_winner = classification["parity"] == "odd"
    elif normalized_bet_type == "even":
        is_winner = classification["parity"] == "even"
    elif normalized_bet_type == "low":
        is_winner = classification["range_group"] == "low"
    elif normalized_bet_type == "high":
        is_winner = classification["range_group"] == "high"
    elif normalized_bet_type == "dozen":
        expected_dozen = normalize_dozen_selection(selection)
        is_winner = classification["dozen"] == expected_dozen
    elif normalized_bet_type == "column":
        expected_column = normalize_column_selection(selection)
        is_winner = classification["column"] == expected_column
    else:
        raise ValueError(f"Unsupported bet type: '{bet_type}'.")

    if is_winner:
        winnings_only = round(amount * multiplier, 2)
        total_payout = round(amount + winnings_only, 2)
        net_profit = winnings_only
    else:
        total_payout = 0.0
        net_profit = round(-amount, 2)

    return {
        "is_winner": is_winner,
        "multiplier": multiplier,
        "payout": total_payout,
        "net_profit": net_profit,
        "winning_number": canonical_winner,
        "winning_color": classification["color"],
    }
