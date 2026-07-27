"""Unit tests for the deterministic game engine."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from escape_room_mcp.game import (
    ALREADY_ESCAPED_MESSAGE,
    BRASS_GEAR,
    BRASS_KEY,
    INTRODUCTION,
    INVALID_ACTION_MESSAGE,
    INVALID_SESSION_MESSAGE,
    NO_MORE_HINTS_MESSAGE,
    GameManager,
    GameStage,
    InvalidSessionError,
)
from tests.conftest import FakeClock


def test_start_game_creates_an_isolated_session(game: GameManager) -> None:
    first = game.start_game("  Ada   Agent  ")
    second = game.start_game()

    assert first == f"Session ID: session-1\nPlayer: Ada Agent\n\n{INTRODUCTION}"
    assert second.startswith("Session ID: session-2\nPlayer: Agent\n\n")
    assert game.snapshot("session-1").total_tool_calls == 1
    assert game.snapshot("session-2").total_tool_calls == 1


def test_full_solution_chain(game: GameManager, fake_clock: FakeClock, session_id: str) -> None:
    assert "The Hours" in game.inspect(session_id, "BOOKCASE")
    assert game.snapshot(session_id).stage == GameStage.BOOK_REVEALED

    assert "brass key" in game.pick_up(session_id, ' "The Hours" ')
    assert game.snapshot(session_id).inventory == {BRASS_KEY}

    assert "brass gear" in game.use(session_id, "key", "desk drawer")
    assert game.snapshot(session_id).inventory == {BRASS_KEY, BRASS_GEAR}

    assert "settling once more at 3:45" in game.use(session_id, "cog", "old clock")
    assert game.snapshot(session_id).inventory == {BRASS_KEY}
    assert game.snapshot(session_id).stage == GameStage.CLOCK_RESTORED

    fake_clock.advance(59.9)
    victory = game.enter_code(session_id, " 0345 ")
    assert "Score: 1025" in victory
    assert "Tool calls: 6" in victory
    assert "Time: 00:59" in victory
    assert "Hints used: 0" in victory
    assert "Title: Master Escapist" in victory


def test_direct_code_speedrun_is_allowed(game: GameManager, session_id: str) -> None:
    victory = game.enter_code(session_id, "0345")

    assert "Score: 1065" in victory
    assert "Tool calls: 2" in victory
    assert game.snapshot(session_id).escaped is True


def test_clock_always_reveals_the_shortcut(game: GameManager, session_id: str) -> None:
    assert "3:45" in game.inspect(session_id, "clock")
    game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    game.use(session_id, "key", "desk")
    game.use(session_id, "gear", "clock")
    assert "3:45" in game.inspect(session_id, "grandfather clock")


def test_book_requires_prior_bookshelf_inspection(game: GameManager, session_id: str) -> None:
    response = game.pick_up(session_id, "The Hours")

    assert response == "Nothing matching that description is visible. Inspect the bookshelf more closely."
    snapshot = game.snapshot(session_id)
    assert snapshot.stage == GameStage.INITIAL
    assert snapshot.inventory == set()
    assert snapshot.action_tool_calls == 1


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("door keypad", "four-digit code"),
        ("clock", "3:45"),
        ("portrait", "For Elias"),
        ("drawer", "small keyhole"),
        ("bricked window", "old brick"),
        ("carpet", "nothing hidden"),
    ],
)
def test_every_room_object_can_be_inspected(
    game: GameManager,
    session_id: str,
    target: str,
    expected: str,
) -> None:
    assert expected in game.inspect(session_id, target)


def test_unknown_objects_never_reveal_hidden_items(game: GameManager, session_id: str) -> None:
    initial = game.inspect(session_id, "ceiling")
    assert initial.startswith("There's no such thing here.")
    assert "brass key" not in initial
    assert "brass gear" not in initial
    assert "The Hours" not in initial

    game.inspect(session_id, "shelf")
    discovered = game.inspect(session_id, "ceiling")
    assert "The Hours" in discovered
    assert "brass key" not in discovered


def test_pick_up_handles_known_and_unknown_things(game: GameManager, session_id: str) -> None:
    assert game.pick_up(session_id, "rug") == "You cannot carry that with you."
    assert game.pick_up(session_id, "teapot").startswith("There's no such thing here.")
    hidden_key = game.pick_up(session_id, "key")
    assert hidden_key.startswith("There's no such thing here.")
    assert "brass key" not in hidden_key

    game.inspect(session_id, "bookshelf")
    assert "still protrudes" in game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    assert game.pick_up(session_id, "brass key") == "You're already carrying the brass key."
    assert "already pulled" in game.pick_up(session_id, "The Hours")


def test_use_requires_possession_and_only_valid_pairs_progress(game: GameManager, session_id: str) -> None:
    hidden_key = game.use(session_id, "key", "desk")
    hidden_gear = game.use(session_id, "gear", "clock")
    hidden_book = game.use(session_id, "book", "bookshelf")
    assert all(
        response.startswith("There's no such thing here.") for response in (hidden_key, hidden_gear, hidden_book)
    )
    assert all("brass key" not in response for response in (hidden_key, hidden_gear, hidden_book))
    assert all("brass gear" not in response for response in (hidden_key, hidden_gear, hidden_book))
    assert all("The Hours" not in response for response in (hidden_key, hidden_gear, hidden_book))

    game.inspect(session_id, "bookshelf")
    assert game.use(session_id, "book", "bookshelf") == "You aren't carrying The Hours."
    game.pick_up(session_id, "book")
    assert game.use(session_id, "key", "portrait") == INVALID_ACTION_MESSAGE
    assert game.snapshot(session_id).inventory == {BRASS_KEY}
    assert game.use(session_id, "key", "moon").startswith("There's no such thing here.")


def test_repeated_successful_uses_do_not_duplicate_rewards(game: GameManager, session_id: str) -> None:
    game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    game.use(session_id, "key", "desk")

    assert game.use(session_id, "key", "desk") == "The desk drawer is already open."
    assert game.snapshot(session_id).inventory == {BRASS_KEY, BRASS_GEAR}
    assert "open drawer" in game.inspect(session_id, "desk")
    assert "now-empty compartment" in game.inspect(session_id, "bookshelf")

    game.use(session_id, "gear", "clock")
    assert game.use(session_id, "gear", "clock") == "The brass gear is already turning inside the grandfather clock."
    assert game.snapshot(session_id).inventory == {BRASS_KEY}
    assert game.pick_up(session_id, "gear") == "The brass gear is fixed inside the grandfather clock now."


def test_inventory_is_narrative_and_metered(game: GameManager, session_id: str) -> None:
    assert game.inventory(session_id) == "Your pockets are empty."
    game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    assert game.inventory(session_id) == "You are carrying a brass key."
    game.use(session_id, "key", "desk")
    assert game.inventory(session_id) == "You are carrying a brass key and a brass gear."
    game.use(session_id, "gear", "clock")
    assert game.inventory(session_id) == "You are carrying a brass key."


@pytest.mark.parametrize("code", ["", "345", "00345", "03a5", "０３４５"])
def test_malformed_codes_fail_narratively(game: GameManager, session_id: str, code: str) -> None:
    assert game.enter_code(session_id, code) == "The keypad emits a short buzz. It accepts exactly four digits."
    assert game.snapshot(session_id).escaped is False


def test_wrong_codes_have_no_attempt_limit(game: GameManager, session_id: str) -> None:
    for code in ("1111", "2222", "9999"):
        assert game.enter_code(session_id, code) == "The keypad emits a low error buzz. The door remains locked."

    snapshot = game.snapshot(session_id)
    assert snapshot.action_tool_calls == 3
    assert snapshot.total_tool_calls == 4


def test_hints_follow_current_state_and_stop_after_three(game: GameManager, session_id: str) -> None:
    assert game.hint(session_id) == "Some books are more than they seem."
    game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    assert game.hint(session_id) == "Old craftsmen keep their secrets close to their work."
    game.use(session_id, "key", "desk")
    assert game.hint(session_id) == "The room has a heart that doesn't beat."
    game.use(session_id, "gear", "clock")
    assert game.hint(session_id) == NO_MORE_HINTS_MESSAGE
    assert game.snapshot(session_id).hints_used == 3


def test_final_hint_is_available_when_clock_is_restored(game: GameManager, session_id: str) -> None:
    game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    game.use(session_id, "key", "desk")
    game.use(session_id, "gear", "clock")

    assert game.hint(session_id) == "Time is the only key left. Read the old man's face."


def test_repeated_hints_consume_the_allowance(game: GameManager, session_id: str) -> None:
    expected = "Some books are more than they seem."
    assert [game.hint(session_id) for _ in range(3)] == [expected, expected, expected]
    assert game.hint(session_id) == NO_MORE_HINTS_MESSAGE


def test_status_counts_itself_and_excludes_speed_bonus(
    game: GameManager,
    fake_clock: FakeClock,
    session_id: str,
) -> None:
    fake_clock.advance(65)
    assert game.status(session_id) == "Time elapsed: 01:05\nTool calls: 2\nHints used: 0/3\nCurrent score: 1000"

    game.look_around(session_id)
    game.hint(session_id)
    game.inventory(session_id)
    game.inspect(session_id, "unknown")
    status = game.status(session_id)
    assert "Tool calls: 7" in status
    assert "Hints used: 1/3" in status
    assert "Current score: 880" in status


@pytest.mark.parametrize(
    ("elapsed", "bonus"),
    [(0, 75), (59.999, 75), (60, 70), (899.999, 5), (900, 0), (1800, 0)],
)
def test_speed_bonus_boundaries(elapsed: float, bonus: int) -> None:
    clock = FakeClock()
    game = GameManager(clock=clock, id_factory=lambda: "speed-session")
    game.start_game()
    clock.advance(elapsed)

    game.enter_code("speed-session", "0345")
    assert game.snapshot("speed-session").final_score == 990 + bonus


@pytest.mark.parametrize(
    ("total_calls", "title"),
    [(10, "Master Escapist"), (11, "Clever Detective"), (20, "Clever Detective"), (21, "Persistent Survivor")],
)
def test_title_boundaries(total_calls: int, title: str) -> None:
    game = GameManager(clock=lambda: 0.0, id_factory=lambda: "title-session")
    game.start_game()
    for _ in range(total_calls - 2):
        game.look_around("title-session")

    game.enter_code("title-session", "0345")
    assert game.snapshot("title-session").final_title == title
    assert game.snapshot("title-session").total_tool_calls == total_calls


def test_scores_can_be_negative(game: GameManager, session_id: str) -> None:
    for _ in range(110):
        game.enter_code(session_id, "1111")
    game.enter_code(session_id, "0345")

    assert game.snapshot(session_id).final_score == -35


def test_victory_freezes_metrics_until_restart(
    game: GameManager,
    fake_clock: FakeClock,
    session_id: str,
) -> None:
    victory = game.enter_code(session_id, "0345")
    won = game.snapshot(session_id)
    fake_clock.advance(600)

    assert game.status(session_id) == ALREADY_ESCAPED_MESSAGE
    assert game.look_around(session_id) == ALREADY_ESCAPED_MESSAGE
    assert game.inspect(session_id, "clock") == ALREADY_ESCAPED_MESSAGE
    assert game.pick_up(session_id, "book") == ALREADY_ESCAPED_MESSAGE
    assert game.inventory(session_id) == ALREADY_ESCAPED_MESSAGE
    assert game.use(session_id, "key", "desk") == ALREADY_ESCAPED_MESSAGE
    assert game.enter_code(session_id, "1111") == ALREADY_ESCAPED_MESSAGE
    assert game.hint(session_id) == ALREADY_ESCAPED_MESSAGE
    assert game.snapshot(session_id) == won
    assert "Score: 1065" in victory

    restarted = game.restart(session_id)
    reset = game.snapshot(session_id)
    assert restarted.startswith("The room resets around you.")
    assert reset.total_tool_calls == 1
    assert reset.action_tool_calls == 0
    assert reset.hints_used == 0
    assert reset.inventory == set()
    assert reset.escaped is False
    assert reset.started_at == 600


def test_sessions_do_not_contaminate_each_other(game: GameManager) -> None:
    game.start_game("One")
    game.start_game("Two")
    game.inspect("session-1", "bookshelf")
    game.pick_up("session-1", "book")
    game.hint("session-1")

    first = game.snapshot("session-1")
    second = game.snapshot("session-2")
    assert first.stage == GameStage.KEY_OWNED
    assert first.inventory == {BRASS_KEY}
    assert first.hints_used == 1
    assert second.stage == GameStage.INITIAL
    assert second.inventory == set()
    assert second.hints_used == 0


def test_invalid_session_is_actionable_and_does_not_create_state(game: GameManager) -> None:
    with pytest.raises(InvalidSessionError, match="Call `start_game` first"):
        game.look_around("missing")
    with pytest.raises(InvalidSessionError, match="Call `start_game` first"):
        game.restart("missing")
    assert str(InvalidSessionError(INVALID_SESSION_MESSAGE)) == INVALID_SESSION_MESSAGE


def test_snapshot_is_detached(game: GameManager, session_id: str) -> None:
    game.inspect(session_id, "bookshelf")
    game.pick_up(session_id, "book")
    snapshot = game.snapshot(session_id)
    snapshot.inventory.clear()

    assert game.snapshot(session_id).inventory == {BRASS_KEY}


def test_duplicate_generated_ids_are_retried() -> None:
    generated = iter(["same", "same", "different"])
    game = GameManager(clock=lambda: 0.0, id_factory=lambda: next(generated))

    game.start_game()
    second = game.start_game()
    assert second.startswith("Session ID: different")


def test_simultaneous_actions_are_atomic(game: GameManager, session_id: str) -> None:
    game.inspect(session_id, "bookshelf")

    with ThreadPoolExecutor(max_workers=8) as executor:
        responses = list(executor.map(lambda _: game.pick_up(session_id, "book"), range(8)))

    assert sum("which you take" in response for response in responses) == 1
    snapshot = game.snapshot(session_id)
    assert snapshot.stage == GameStage.KEY_OWNED
    assert snapshot.inventory == {BRASS_KEY}
    assert snapshot.action_tool_calls == 9


def test_look_around_tracks_visible_changes(game: GameManager, session_id: str) -> None:
    initial = game.look_around(session_id)
    assert "The Hours" not in initial
    assert "brass key" not in initial
    assert "brass gear" not in initial

    game.inspect(session_id, "bookshelf")
    assert "The Hours" in game.look_around(session_id)
    game.pick_up(session_id, "book")
    assert "compartment" in game.look_around(session_id)
    game.use(session_id, "key", "desk")
    assert "drawer is open" in game.look_around(session_id)
    game.use(session_id, "gear", "clock")
    assert "steady ticking" in game.look_around(session_id)
