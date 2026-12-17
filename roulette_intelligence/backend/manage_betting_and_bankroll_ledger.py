from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from define_roulette_variants_and_payout_rules import (
    DEFAULT_PAYOUT_MULTIPLIERS,
    evaluate_bet_outcome,
    get_effective_payout_multiplier,
)
from define_sqlite_database_models_and_connection import (
    BankrollTransaction,
    BetRecord,
    GameProfile,
    SessionRecord,
    SpinRecord,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _get_session_variant_and_multipliers(
    database_session: Session,
    session_id: int,
    override_multipliers: dict[str, float] | None = None,
) -> tuple[str, list[str] | None, dict[str, float]]:
    variant = "european"
    custom_numbers: list[str] | None = None
    merged_multipliers = dict(DEFAULT_PAYOUT_MULTIPLIERS)

    session_row = database_session.get(SessionRecord, session_id)
    if session_row and session_row.game_profile_id:
        profile = database_session.get(GameProfile, session_row.game_profile_id)
        if profile:
            variant = profile.roulette_variant
            settings = profile.recognition_settings or {}
            custom_numbers = settings.get("custom_numbers") or None
            profile_multipliers = settings.get("payout_multipliers") or {}
            for key, value in profile_multipliers.items():
                if key in merged_multipliers and float(value) > 0:
                    merged_multipliers[key] = float(value)

    if override_multipliers:
        for key, value in override_multipliers.items():
            if key in merged_multipliers and float(value) > 0:
                merged_multipliers[key] = float(value)

    return variant, custom_numbers, merged_multipliers


def _ensure_single_bet_transaction(
    database_session: Session,
    bet: BetRecord,
    transaction_type: str,
    signed_amount: float,
    description: str,
) -> BankrollTransaction:
    existing_transactions = list(
        database_session.execute(
            select(BankrollTransaction)
            .where(
                BankrollTransaction.bet_id == bet.id,
                BankrollTransaction.transaction_type == transaction_type,
            )
            .order_by(BankrollTransaction.id.asc())
        ).scalars().all()
    )

    if existing_transactions:
        primary_transaction = existing_transactions[0]
        primary_transaction.amount = round(signed_amount, 2)
        primary_transaction.description = description
        primary_transaction.session_id = bet.session_id
        for duplicate_transaction in existing_transactions[1:]:
            database_session.delete(duplicate_transaction)
        database_session.flush()
        return primary_transaction

    new_transaction = BankrollTransaction(
        session_id=bet.session_id,
        bet_id=bet.id,
        transaction_type=transaction_type,
        amount=round(signed_amount, 2),
        description=description,
    )
    database_session.add(new_transaction)
    database_session.flush()
    return new_transaction


def _remove_bet_transactions_of_types(
    database_session: Session,
    bet_id: int,
    transaction_types: set[str],
) -> None:
    database_session.execute(
        delete(BankrollTransaction).where(
            BankrollTransaction.bet_id == bet_id,
            BankrollTransaction.transaction_type.in_(list(transaction_types)),
        )
    )
    database_session.flush()


def sync_session_ending_bankroll(database_session: Session, session_id: int) -> None:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        return

    bets = list(
        database_session.execute(
            select(BetRecord).where(BetRecord.session_id == session_id)
        ).scalars().all()
    )
    session_net_bet_change = sum(
        bet.net_profit for bet in bets if bet.status in {"won", "lost"}
    )
    pending_wagers = sum(bet.amount for bet in bets if bet.status == "pending")

    manual_transactions = list(
        database_session.execute(
            select(BankrollTransaction).where(
                BankrollTransaction.session_id == session_id,
                BankrollTransaction.transaction_type.in_(["deposit", "withdrawal", "adjustment"]),
            )
        ).scalars().all()
    )
    manual_delta = sum(tx.amount for tx in manual_transactions)

    session_row.ending_bankroll = round(
        session_row.starting_bankroll + session_net_bet_change - pending_wagers + manual_delta,
        2,
    )


def ensure_initial_starting_balance_if_empty(
    database_session: Session,
    session_id: int,
    starting_bankroll: float,
) -> None:
    if starting_bankroll <= 0:
        return

    existing_starting = database_session.execute(
        select(BankrollTransaction)
        .where(BankrollTransaction.transaction_type == "starting_balance")
        .limit(1)
    ).scalar_one_or_none()
    if existing_starting is None:
        database_session.add(
            BankrollTransaction(
                session_id=session_id,
                bet_id=None,
                transaction_type="starting_balance",
                amount=round(starting_bankroll, 2),
                description="Initial session starting bankroll",
            )
        )


def create_bet_and_record_wager(
    database_session: Session,
    session_id: int,
    bet_type: str,
    selection: str,
    amount: float,
    associated_spin_id: int | None = None,
    custom_multipliers: dict[str, float] | None = None,
    auto_settle_if_spin_linked: bool = True,
) -> BetRecord:
    session_row = database_session.get(SessionRecord, session_id)
    if session_row is None:
        raise ValueError(f"Session {session_id} does not exist.")

    normalized_bet_type = bet_type.strip().lower()
    get_effective_payout_multiplier(normalized_bet_type, custom_multipliers)

    if amount <= 0:
        raise ValueError("Bet amount must be greater than zero.")

    linked_spin: SpinRecord | None = None
    if associated_spin_id is not None:
        linked_spin = database_session.get(SpinRecord, associated_spin_id)
        if linked_spin is None:
            raise ValueError(f"Spin {associated_spin_id} does not exist.")

    bet = BetRecord(
        session_id=session_id,
        associated_spin_id=associated_spin_id,
        bet_type=normalized_bet_type,
        selection=selection.strip(),
        amount=round(amount, 2),
        payout=0.0,
        net_profit=0.0,
        status="pending",
    )
    database_session.add(bet)
    database_session.flush()

    _ensure_single_bet_transaction(
        database_session,
        bet=bet,
        transaction_type="bet_wager",
        signed_amount=-bet.amount,
        description=f"Wager on {bet.bet_type} ({bet.selection})",
    )

    if linked_spin is not None and auto_settle_if_spin_linked:
        settle_bet_against_number(
            database_session,
            bet=bet,
            winning_number=linked_spin.winning_number,
            spin_id=linked_spin.id,
            custom_multipliers=custom_multipliers,
            commit=False,
        )

    sync_session_ending_bankroll(database_session, session_id)
    database_session.commit()
    database_session.refresh(bet)
    return bet


def settle_bet_against_number(
    database_session: Session,
    bet: BetRecord,
    winning_number: str | None = None,
    spin_id: int | None = None,
    custom_multipliers: dict[str, float] | None = None,
    commit: bool = True,
) -> BetRecord:
    resolved_winning_number = winning_number
    if spin_id is not None:
        spin_row = database_session.get(SpinRecord, spin_id)
        if spin_row is None:
            raise ValueError(f"Spin {spin_id} does not exist.")
        bet.associated_spin_id = spin_row.id
        resolved_winning_number = spin_row.winning_number
    elif resolved_winning_number is None and bet.associated_spin_id is not None:
        spin_row = database_session.get(SpinRecord, bet.associated_spin_id)
        if spin_row is not None:
            resolved_winning_number = spin_row.winning_number

    if resolved_winning_number is None:
        raise ValueError("Provide a winning_number or link a valid spin_id to settle this bet.")

    variant, custom_numbers, multipliers = _get_session_variant_and_multipliers(
        database_session,
        session_id=bet.session_id,
        override_multipliers=custom_multipliers,
    )

    outcome = evaluate_bet_outcome(
        bet_type=bet.bet_type,
        selection=bet.selection,
        winning_number=resolved_winning_number,
        amount=bet.amount,
        custom_multipliers=multipliers,
        roulette_variant=variant,
        custom_numbers=custom_numbers,
    )

    _ensure_single_bet_transaction(
        database_session,
        bet=bet,
        transaction_type="bet_wager",
        signed_amount=-bet.amount,
        description=f"Wager on {bet.bet_type} ({bet.selection})",
    )

    _remove_bet_transactions_of_types(database_session, bet.id, {"bet_refund"})

    if outcome["is_winner"]:
        bet.status = "won"
        bet.payout = outcome["payout"]
        bet.net_profit = outcome["net_profit"]
        bet.settled_at = utc_now()
        _ensure_single_bet_transaction(
            database_session,
            bet=bet,
            transaction_type="bet_payout",
            signed_amount=bet.payout,
            description=f"Payout for winning {bet.bet_type} ({bet.selection}) on {outcome['winning_number']}",
        )
    else:
        bet.status = "lost"
        bet.payout = 0.0
        bet.net_profit = outcome["net_profit"]
        bet.settled_at = utc_now()
        _remove_bet_transactions_of_types(database_session, bet.id, {"bet_payout"})

    sync_session_ending_bankroll(database_session, bet.session_id)

    if commit:
        database_session.commit()
        database_session.refresh(bet)

    return bet


def refund_bet_and_restore_wager(database_session: Session, bet: BetRecord) -> BetRecord:
    _ensure_single_bet_transaction(
        database_session,
        bet=bet,
        transaction_type="bet_wager",
        signed_amount=-bet.amount,
        description=f"Wager on {bet.bet_type} ({bet.selection})",
    )
    _remove_bet_transactions_of_types(database_session, bet.id, {"bet_payout"})
    _ensure_single_bet_transaction(
        database_session,
        bet=bet,
        transaction_type="bet_refund",
        signed_amount=bet.amount,
        description=f"Refund for {bet.bet_type} ({bet.selection})",
    )

    bet.status = "refunded"
    bet.payout = round(bet.amount, 2)
    bet.net_profit = 0.0
    bet.settled_at = utc_now()

    sync_session_ending_bankroll(database_session, bet.session_id)
    database_session.commit()
    database_session.refresh(bet)
    return bet


def update_bet_and_reconcile_ledger(
    database_session: Session,
    bet: BetRecord,
    bet_type: str | None = None,
    selection: str | None = None,
    amount: float | None = None,
    associated_spin_id: int | None = None,
) -> BetRecord:
    if bet_type is not None:
        normalized_bet_type = bet_type.strip().lower()
        get_effective_payout_multiplier(normalized_bet_type)
        bet.bet_type = normalized_bet_type

    if selection is not None:
        bet.selection = selection.strip()

    if amount is not None:
        if amount <= 0:
            raise ValueError("Bet amount must be greater than zero.")
        bet.amount = round(amount, 2)

    if associated_spin_id is not None:
        spin_row = database_session.get(SpinRecord, associated_spin_id)
        if spin_row is None:
            raise ValueError(f"Spin {associated_spin_id} does not exist.")
        bet.associated_spin_id = spin_row.id

    _ensure_single_bet_transaction(
        database_session,
        bet=bet,
        transaction_type="bet_wager",
        signed_amount=-bet.amount,
        description=f"Wager on {bet.bet_type} ({bet.selection})",
    )

    if bet.status == "refunded":
        _ensure_single_bet_transaction(
            database_session,
            bet=bet,
            transaction_type="bet_refund",
            signed_amount=bet.amount,
            description=f"Refund for {bet.bet_type} ({bet.selection})",
        )
        bet.payout = round(bet.amount, 2)
        bet.net_profit = 0.0
    elif bet.status in {"won", "lost"} and bet.associated_spin_id is not None:
        linked_spin = database_session.get(SpinRecord, bet.associated_spin_id)
        if linked_spin is not None:
            settle_bet_against_number(
                database_session,
                bet=bet,
                winning_number=linked_spin.winning_number,
                spin_id=linked_spin.id,
                commit=False,
            )

    sync_session_ending_bankroll(database_session, bet.session_id)
    database_session.commit()
    database_session.refresh(bet)
    return bet


def delete_bet_and_reverse_transactions(database_session: Session, bet: BetRecord) -> None:
    session_id = bet.session_id
    database_session.execute(
        delete(BankrollTransaction).where(BankrollTransaction.bet_id == bet.id)
    )
    database_session.delete(bet)
    database_session.flush()
    sync_session_ending_bankroll(database_session, session_id)
    database_session.commit()


def resettle_bets_linked_to_spin(database_session: Session, spin: SpinRecord) -> int:
    linked_bets = list(
        database_session.execute(
            select(BetRecord).where(
                BetRecord.associated_spin_id == spin.id,
                BetRecord.status.in_(["won", "lost"]),
            )
        ).scalars().all()
    )
    for bet in linked_bets:
        settle_bet_against_number(
            database_session,
            bet=bet,
            winning_number=spin.winning_number,
            spin_id=spin.id,
            commit=False,
        )
    if linked_bets:
        database_session.commit()
    return len(linked_bets)


def record_manual_bankroll_transaction(
    database_session: Session,
    transaction_type: str,
    amount: float,
    description: str = "",
    session_id: int | None = None,
) -> BankrollTransaction:
    if transaction_type in {"starting_balance", "deposit"}:
        if amount < 0:
            raise ValueError(f"Amount for '{transaction_type}' cannot be negative.")
        signed_amount = round(abs(amount), 2)
    elif transaction_type == "withdrawal":
        if amount == 0:
            raise ValueError("Withdrawal amount must be non-zero.")
        signed_amount = round(-abs(amount), 2)
    elif transaction_type == "adjustment":
        signed_amount = round(amount, 2)
    else:
        raise ValueError(f"Unsupported manual transaction type: '{transaction_type}'.")

    if transaction_type == "starting_balance":
        existing_starting = database_session.execute(
            select(BankrollTransaction)
            .where(BankrollTransaction.transaction_type == "starting_balance")
            .order_by(BankrollTransaction.id.asc())
        ).scalars().first()
        if existing_starting is not None:
            existing_starting.amount = signed_amount
            existing_starting.description = description or existing_starting.description
            if session_id is not None:
                existing_starting.session_id = session_id
            database_session.commit()
            database_session.refresh(existing_starting)
            return existing_starting

    transaction = BankrollTransaction(
        session_id=session_id,
        bet_id=None,
        transaction_type=transaction_type,
        amount=signed_amount,
        description=description or transaction_type.replace("_", " ").title(),
    )
    database_session.add(transaction)
    database_session.flush()
    if session_id is not None:
        sync_session_ending_bankroll(database_session, session_id)
    database_session.commit()
    database_session.refresh(transaction)
    return transaction


def update_bankroll_settings(
    database_session: Session,
    starting_bankroll: float,
    currency: str = "USD",
    session_budget: float | None = None,
    session_id: int | None = None,
) -> dict[str, Any]:
    record_manual_bankroll_transaction(
        database_session,
        transaction_type="starting_balance",
        amount=starting_bankroll,
        description="Configured starting bankroll",
        session_id=session_id,
    )

    if session_id is not None:
        session_row = database_session.get(SessionRecord, session_id)
        if session_row is not None:
            session_row.starting_bankroll = round(starting_bankroll, 2)
            session_row.currency = currency
            session_row.session_budget = round(session_budget, 2) if session_budget is not None else None
            sync_session_ending_bankroll(database_session, session_id)
            database_session.commit()

    return calculate_bankroll_and_betting_summary(database_session, session_id=session_id)


def calculate_bankroll_and_betting_summary(
    database_session: Session,
    session_id: int | None = None,
) -> dict[str, Any]:
    all_transactions = list(
        database_session.execute(
            select(BankrollTransaction).order_by(
                BankrollTransaction.created_at.asc(),
                BankrollTransaction.id.asc(),
            )
        ).scalars().all()
    )

    current_bankroll = round(sum(tx.amount for tx in all_transactions), 2)

    starting_balance_tx = next(
        (tx for tx in all_transactions if tx.transaction_type == "starting_balance"),
        None,
    )
    configured_starting_bankroll = round(starting_balance_tx.amount, 2) if starting_balance_tx else 0.0

    bet_query = select(BetRecord).order_by(BetRecord.created_at.asc(), BetRecord.id.asc())
    if session_id is not None:
        bet_query = bet_query.where(BetRecord.session_id == session_id)
    bets = list(database_session.execute(bet_query).scalars().all())

    settled_bets = [bet for bet in bets if bet.status in {"won", "lost"}]
    won_bets = [bet for bet in settled_bets if bet.status == "won"]
    lost_bets = [bet for bet in settled_bets if bet.status == "lost"]
    pending_bets = [bet for bet in bets if bet.status == "pending"]
    refunded_bets = [bet for bet in bets if bet.status == "refunded"]

    total_wagered = round(sum(bet.amount for bet in settled_bets), 2)
    total_returns = round(sum(bet.payout for bet in settled_bets), 2)
    net_profit_loss = round(sum(bet.net_profit for bet in settled_bets), 2)

    settled_count = len(settled_bets)
    win_rate = round((len(won_bets) / settled_count) * 100.0, 2) if settled_count > 0 else 0.0
    loss_rate = round((len(lost_bets) / settled_count) * 100.0, 2) if settled_count > 0 else 0.0
    roi_percent = round((net_profit_loss / total_wagered) * 100.0, 2) if total_wagered > 0 else 0.0

    largest_win = round(max((bet.net_profit for bet in won_bets), default=0.0), 2)
    largest_loss = round(min((bet.net_profit for bet in lost_bets), default=0.0), 2)

    session_bankroll_change = net_profit_loss
    currency = "USD"
    session_budget: float | None = None
    if session_id is not None:
        session_row = database_session.get(SessionRecord, session_id)
        if session_row is not None:
            currency = session_row.currency
            session_budget = session_row.session_budget
            session_manual_delta = sum(
                tx.amount
                for tx in all_transactions
                if tx.session_id == session_id
                and tx.transaction_type in {"deposit", "withdrawal", "adjustment"}
            )
            pending_stake = sum(bet.amount for bet in pending_bets)
            session_bankroll_change = round(net_profit_loss - pending_stake + session_manual_delta, 2)
    else:
        latest_session = database_session.execute(
            select(SessionRecord).order_by(SessionRecord.started_at.desc(), SessionRecord.id.desc()).limit(1)
        ).scalar_one_or_none()
        if latest_session is not None:
            currency = latest_session.currency
            session_budget = latest_session.session_budget

    filtered_transactions = (
        [tx for tx in all_transactions if tx.session_id == session_id]
        if session_id is not None
        else all_transactions
    )

    running_balance = 0.0
    bankroll_progression: list[dict[str, Any]] = []
    for index, tx in enumerate(all_transactions, start=1):
        running_balance = round(running_balance + tx.amount, 2)
        if session_id is None or tx.session_id == session_id or tx.transaction_type == "starting_balance":
            bankroll_progression.append(
                {
                    "step": index,
                    "transaction_id": tx.id,
                    "transaction_type": tx.transaction_type,
                    "amount": round(tx.amount, 2),
                    "balance": running_balance,
                    "timestamp": tx.created_at.isoformat(),
                }
            )

    all_sessions = list(
        database_session.execute(
            select(SessionRecord).order_by(SessionRecord.started_at.asc(), SessionRecord.id.asc())
        ).scalars().all()
    )
    all_bets_for_sessions = list(database_session.execute(select(BetRecord)).scalars().all())
    bets_by_session: dict[int, list[BetRecord]] = defaultdict(list)
    for bet in all_bets_for_sessions:
        bets_by_session[bet.session_id].append(bet)

    session_pnl: list[dict[str, Any]] = []
    for session_row in all_sessions:
        session_settled = [
            bet for bet in bets_by_session.get(session_row.id, []) if bet.status in {"won", "lost"}
        ]
        session_pnl.append(
            {
                "session_id": session_row.id,
                "session_name": session_row.name,
                "net_profit": round(sum(bet.net_profit for bet in session_settled), 2),
                "total_wagered": round(sum(bet.amount for bet in session_settled), 2),
                "bet_count": len(session_settled),
            }
        )

    category_stats_map: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"bet_type": "", "count": 0, "wins": 0, "losses": 0, "wagered": 0.0, "net_profit": 0.0}
    )
    for bet in settled_bets:
        entry = category_stats_map[bet.bet_type]
        entry["bet_type"] = bet.bet_type
        entry["count"] += 1
        entry["wins"] += 1 if bet.status == "won" else 0
        entry["losses"] += 1 if bet.status == "lost" else 0
        entry["wagered"] = round(entry["wagered"] + bet.amount, 2)
        entry["net_profit"] = round(entry["net_profit"] + bet.net_profit, 2)

    category_performance: list[dict[str, Any]] = []
    for entry in sorted(category_stats_map.values(), key=lambda item: item["bet_type"]):
        entry["win_rate"] = round((entry["wins"] / entry["count"]) * 100.0, 2) if entry["count"] > 0 else 0.0
        entry["roi_percent"] = (
            round((entry["net_profit"] / entry["wagered"]) * 100.0, 2) if entry["wagered"] > 0 else 0.0
        )
        category_performance.append(entry)

    win_loss_distribution = [
        {"status": "won", "count": len(won_bets)},
        {"status": "lost", "count": len(lost_bets)},
        {"status": "pending", "count": len(pending_bets)},
        {"status": "refunded", "count": len(refunded_bets)},
    ]

    transactions_payload = [
        {
            "id": tx.id,
            "session_id": tx.session_id,
            "bet_id": tx.bet_id,
            "transaction_type": tx.transaction_type,
            "amount": round(tx.amount, 2),
            "description": tx.description,
            "created_at": tx.created_at.isoformat(),
        }
        for tx in reversed(filtered_transactions)
    ]

    return {
        "currency": currency,
        "starting_bankroll": configured_starting_bankroll,
        "session_budget": session_budget,
        "current_bankroll": current_bankroll,
        "session_bankroll_change": round(session_bankroll_change, 2),
        "total_bets": len(bets),
        "settled_bets": settled_count,
        "pending_bets": len(pending_bets),
        "total_wagered": total_wagered,
        "total_returns": total_returns,
        "net_profit_loss": net_profit_loss,
        "win_rate": win_rate,
        "loss_rate": loss_rate,
        "roi_percent": roi_percent,
        "largest_win": largest_win,
        "largest_loss": largest_loss,
        "bankroll_progression": bankroll_progression,
        "session_pnl": session_pnl,
        "category_performance": category_performance,
        "win_loss_distribution": win_loss_distribution,
        "transactions": transactions_payload,
    }
