import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

BACKEND_DIRECTORY = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIRECTORY))

from define_roulette_variants_and_payout_rules import (
    DEFAULT_PAYOUT_MULTIPLIERS,
    classify_roulette_number,
    evaluate_bet_outcome,
    get_valid_numbers_for_variant,
    normalize_roulette_number,
)
from define_sqlite_database_models_and_connection import (
    BankrollTransaction,
    Base,
    GameProfile,
    SessionRecord,
    SpinRecord,
    create_database_engine,
)
from manage_betting_and_bankroll_ledger import (
    calculate_bankroll_and_betting_summary,
    create_bet_and_record_wager,
    delete_bet_and_reverse_transactions,
    ensure_initial_starting_balance_if_empty,
    record_manual_bankroll_transaction,
    refund_bet_and_restore_wager,
    resettle_bets_linked_to_spin,
    settle_bet_against_number,
    update_bankroll_settings,
    update_bet_and_reconcile_ledger,
)


@pytest.fixture()
def isolated_database_session(tmp_path):
    database_path = tmp_path / "betting_test.sqlite3"
    engine = create_database_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(bind=engine)
    session_maker = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = session_maker()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def create_profile_and_session(database_session, variant="european", starting_bankroll=1000.0):
    profile = GameProfile(
        name=f"Test Profile {variant}",
        game_identifier=f"test_{variant}",
        roulette_variant=variant,
    )
    database_session.add(profile)
    database_session.flush()

    session_record = SessionRecord(
        name=f"Test Session {variant}",
        game_profile_id=profile.id,
        starting_bankroll=starting_bankroll,
        ending_bankroll=starting_bankroll,
        currency="USD",
        session_budget=250.0,
        status="active",
    )
    database_session.add(session_record)
    database_session.flush()

    ensure_initial_starting_balance_if_empty(
        database_session,
        session_id=session_record.id,
        starting_bankroll=starting_bankroll,
    )
    database_session.commit()
    return profile, session_record


@pytest.mark.parametrize(
    "bet_type,selection,winning_number,losing_number,expected_multiplier",
    [
        ("straight_up", "17", "17", "18", 35.0),
        ("split", "17,20", "20", "21", 17.0),
        ("street", "7,8,9", "8", "10", 11.0),
        ("corner", "1,2,4,5", "5", "6", 8.0),
        ("six_line", "1,2,3,4,5,6", "6", "7", 5.0),
        ("red", "red", "1", "2", 1.0),
        ("black", "black", "2", "1", 1.0),
        ("odd", "odd", "19", "20", 1.0),
        ("even", "even", "20", "19", 1.0),
        ("low", "1-18", "18", "19", 1.0),
        ("high", "19-36", "19", "18", 1.0),
        ("dozen", "2nd", "13", "12", 2.0),
        ("column", "3rd", "36", "35", 2.0),
    ],
)
def test_all_thirteen_bet_categories_win_and_loss_math(
    bet_type,
    selection,
    winning_number,
    losing_number,
    expected_multiplier,
):
    stake_amount = 10.0

    win_result = evaluate_bet_outcome(
        bet_type=bet_type,
        selection=selection,
        winning_number=winning_number,
        amount=stake_amount,
    )
    assert win_result["is_winner"] is True
    assert win_result["multiplier"] == expected_multiplier
    assert win_result["net_profit"] == round(stake_amount * expected_multiplier, 2)
    assert win_result["payout"] == round(stake_amount + stake_amount * expected_multiplier, 2)

    loss_result = evaluate_bet_outcome(
        bet_type=bet_type,
        selection=selection,
        winning_number=losing_number,
        amount=stake_amount,
    )
    assert loss_result["is_winner"] is False
    assert loss_result["payout"] == 0.0
    assert loss_result["net_profit"] == -stake_amount


def test_default_payout_multipliers_cover_all_thirteen_categories():
    assert len(DEFAULT_PAYOUT_MULTIPLIERS) == 13


def test_custom_payout_multiplier_override():
    outcome = evaluate_bet_outcome(
        bet_type="straight_up",
        selection="7",
        winning_number="7",
        amount=20.0,
        custom_multipliers={"straight_up": 30.0},
    )
    assert outcome["is_winner"] is True
    assert outcome["multiplier"] == 30.0
    assert outcome["net_profit"] == 600.0
    assert outcome["payout"] == 620.0


def test_zero_and_american_double_zero_classification_and_outcomes():
    assert normalize_roulette_number("0") == "0"
    assert normalize_roulette_number("00") == "00"
    assert normalize_roulette_number("00") != normalize_roulette_number("0")
    assert len(get_valid_numbers_for_variant("european")) == 37
    assert len(get_valid_numbers_for_variant("american")) == 38
    assert "00" not in get_valid_numbers_for_variant("european")
    assert "00" in get_valid_numbers_for_variant("american")

    zero_class = classify_roulette_number("0", roulette_variant="european")
    assert zero_class["color"] == "green"
    assert zero_class["parity"] is None
    assert zero_class["range_group"] is None
    assert zero_class["dozen"] is None
    assert zero_class["column"] is None

    double_zero_class = classify_roulette_number("00", roulette_variant="american")
    assert double_zero_class["number"] == "00"
    assert double_zero_class["color"] == "green"
    assert double_zero_class["parity"] is None
    assert double_zero_class["range_group"] is None
    assert double_zero_class["dozen"] is None
    assert double_zero_class["column"] is None

    outside_bets = [
        ("red", "red"),
        ("black", "black"),
        ("odd", "odd"),
        ("even", "even"),
        ("low", "low"),
        ("high", "high"),
        ("dozen", "1st"),
        ("column", "1st"),
    ]
    for bet_type, selection in outside_bets:
        zero_outcome = evaluate_bet_outcome(bet_type, selection, "0", 25.0, roulette_variant="european")
        assert zero_outcome["is_winner"] is False
        assert zero_outcome["payout"] == 0.0
        assert zero_outcome["net_profit"] == -25.0

        double_zero_outcome = evaluate_bet_outcome(bet_type, selection, "00", 25.0, roulette_variant="american")
        assert double_zero_outcome["is_winner"] is False
        assert double_zero_outcome["payout"] == 0.0
        assert double_zero_outcome["net_profit"] == -25.0

    straight_zero_on_double_zero = evaluate_bet_outcome(
        "straight_up", "0", "00", 10.0, roulette_variant="american"
    )
    assert straight_zero_on_double_zero["is_winner"] is False

    straight_double_zero_win = evaluate_bet_outcome(
        "straight_up", "00", "00", 10.0, roulette_variant="american"
    )
    assert straight_double_zero_win["is_winner"] is True
    assert straight_double_zero_win["net_profit"] == 350.0
    assert straight_double_zero_win["payout"] == 360.0

    split_zero_double_zero = evaluate_bet_outcome(
        "split", "0,00", "00", 10.0, roulette_variant="american"
    )
    assert split_zero_double_zero["is_winner"] is True
    assert split_zero_double_zero["net_profit"] == 170.0


def test_multiple_bets_settled_on_single_spin_and_zero_double_counting(isolated_database_session):
    _, session_record = create_profile_and_session(isolated_database_session, starting_bankroll=1000.0)

    spin = SpinRecord(
        session_id=session_record.id,
        sequence_number=1,
        winning_number="17",
        winning_color="black",
        verification_status="user_confirmed",
    )
    isolated_database_session.add(spin)
    isolated_database_session.commit()

    straight_bet = create_bet_and_record_wager(
        isolated_database_session,
        session_id=session_record.id,
        bet_type="straight_up",
        selection="17",
        amount=10.0,
        associated_spin_id=spin.id,
    )
    black_bet = create_bet_and_record_wager(
        isolated_database_session,
        session_id=session_record.id,
        bet_type="black",
        selection="black",
        amount=50.0,
        associated_spin_id=spin.id,
    )
    red_bet = create_bet_and_record_wager(
        isolated_database_session,
        session_id=session_record.id,
        bet_type="red",
        selection="red",
        amount=40.0,
        associated_spin_id=spin.id,
    )

    assert straight_bet.status == "won"
    assert straight_bet.net_profit == 350.0
    assert black_bet.status == "won"
    assert black_bet.net_profit == 50.0
    assert red_bet.status == "lost"
    assert red_bet.net_profit == -40.0

    immediate_summary = calculate_bankroll_and_betting_summary(isolated_database_session, session_id=session_record.id)
    assert immediate_summary["current_bankroll"] == 1360.0

    # Re-settling the same bets must never duplicate ledger entries or double-count bankroll
    settle_bet_against_number(isolated_database_session, straight_bet, spin_id=spin.id)
    settle_bet_against_number(isolated_database_session, black_bet, spin_id=spin.id)
    settle_bet_against_number(isolated_database_session, red_bet, spin_id=spin.id)

    summary = calculate_bankroll_and_betting_summary(isolated_database_session, session_id=session_record.id)
    assert summary["starting_bankroll"] == 1000.0
    assert summary["total_wagered"] == 100.0
    assert summary["total_returns"] == 460.0
    assert summary["net_profit_loss"] == 360.0
    assert summary["current_bankroll"] == 1360.0
    assert summary["session_bankroll_change"] == 360.0
    assert summary["largest_win"] == 350.0
    assert summary["largest_loss"] == -40.0
    assert summary["win_rate"] == 66.67
    assert summary["loss_rate"] == 33.33
    assert summary["roi_percent"] == 360.0

    straight_transactions = list(
        isolated_database_session.execute(
            select(BankrollTransaction).where(BankrollTransaction.bet_id == straight_bet.id)
        ).scalars().all()
    )
    assert len(straight_transactions) == 2
    assert {tx.transaction_type for tx in straight_transactions} == {"bet_wager", "bet_payout"}


def test_manual_bankroll_transactions_refunds_corrections_and_deletions(isolated_database_session):
    _, session_record = create_profile_and_session(isolated_database_session, starting_bankroll=500.0)

    record_manual_bankroll_transaction(
        isolated_database_session,
        transaction_type="deposit",
        amount=200.0,
        description="Top up",
        session_id=session_record.id,
    )
    record_manual_bankroll_transaction(
        isolated_database_session,
        transaction_type="withdrawal",
        amount=100.0,
        description="Cash out",
        session_id=session_record.id,
    )
    record_manual_bankroll_transaction(
        isolated_database_session,
        transaction_type="adjustment",
        amount=-25.0,
        description="Table fee",
        session_id=session_record.id,
    )

    summary_after_manual = calculate_bankroll_and_betting_summary(
        isolated_database_session, session_id=session_record.id
    )
    assert summary_after_manual["current_bankroll"] == 575.0
    assert summary_after_manual["session_bankroll_change"] == 75.0

    # Place pending bet, then refund it -> balance returns to 575.0
    pending_bet = create_bet_and_record_wager(
        isolated_database_session,
        session_id=session_record.id,
        bet_type="dozen",
        selection="1st",
        amount=50.0,
    )
    assert calculate_bankroll_and_betting_summary(isolated_database_session)["current_bankroll"] == 525.0

    refunded_bet = refund_bet_and_restore_wager(isolated_database_session, pending_bet)
    assert refunded_bet.status == "refunded"
    assert refunded_bet.payout == 50.0
    assert refunded_bet.net_profit == 0.0
    assert calculate_bankroll_and_betting_summary(isolated_database_session)["current_bankroll"] == 575.0

    # Place bet linked to a spin, then correct the spin from losing (2 black) to winning (1 red)
    spin = SpinRecord(
        session_id=session_record.id,
        sequence_number=1,
        winning_number="2",
        winning_color="black",
        verification_status="auto_verified",
    )
    isolated_database_session.add(spin)
    isolated_database_session.commit()

    red_bet = create_bet_and_record_wager(
        isolated_database_session,
        session_id=session_record.id,
        bet_type="red",
        selection="red",
        amount=75.0,
        associated_spin_id=spin.id,
    )
    assert red_bet.status == "lost"
    assert calculate_bankroll_and_betting_summary(isolated_database_session)["current_bankroll"] == 500.0

    spin.winning_number = "1"
    spin.winning_color = "red"
    isolated_database_session.commit()
    resettled_count = resettle_bets_linked_to_spin(isolated_database_session, spin)
    assert resettled_count == 1
    isolated_database_session.refresh(red_bet)
    assert red_bet.status == "won"
    assert red_bet.net_profit == 75.0
    assert calculate_bankroll_and_betting_summary(isolated_database_session)["current_bankroll"] == 650.0

    # Edit bet stake from 75 -> 100 and verify automatic ledger reconciliation
    updated_bet = update_bet_and_reconcile_ledger(isolated_database_session, red_bet, amount=100.0)
    assert updated_bet.status == "won"
    assert updated_bet.net_profit == 100.0
    assert calculate_bankroll_and_betting_summary(isolated_database_session)["current_bankroll"] == 675.0

    # Delete bet and verify complete reversal back to 575.0
    delete_bet_and_reverse_transactions(isolated_database_session, updated_bet)
    assert calculate_bankroll_and_betting_summary(isolated_database_session)["current_bankroll"] == 575.0

    # Update starting bankroll settings cleanly
    updated_summary = update_bankroll_settings(
        isolated_database_session,
        starting_bankroll=1000.0,
        currency="EUR",
        session_budget=400.0,
        session_id=session_record.id,
    )
    assert updated_summary["starting_bankroll"] == 1000.0
    assert updated_summary["currency"] == "EUR"
    assert updated_summary["session_budget"] == 400.0
    assert updated_summary["current_bankroll"] == 1075.0
