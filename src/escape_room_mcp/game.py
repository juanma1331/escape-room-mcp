"""Deterministic game engine for The Clockmaker's Study."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import IntEnum
from threading import RLock

INTRODUCTION = (
    "You wake up in the study of an old clockmaker. The heavy door behind you is locked with a 4-digit keypad. "
    "The only window is bricked up. Somewhere in this room is the way out. You can feel the silence - not a "
    "single clock in this room is ticking."
)
INVALID_SESSION_MESSAGE = "No game exists for that session ID. Call `start_game` first."
ALREADY_ESCAPED_MESSAGE = "You've already escaped! Call `restart` to play again."
INVALID_ACTION_MESSAGE = "You try it. Nothing happens."
NO_MORE_HINTS_MESSAGE = "No more hints. The clockmaker believes in you."

BRASS_KEY = "brass key"
BRASS_GEAR = "brass gear"
THE_HOURS = "the hours"
CORRECT_CODE = "0345"

ACTION_TOOLS = frozenset({"inspect", "pick_up", "inventory", "use", "enter_code"})


class GameStage(IntEnum):
    """Ordered milestones in the intended solution path."""

    INITIAL = 0
    BOOK_REVEALED = 1
    KEY_OWNED = 2
    GEAR_OWNED = 3
    CLOCK_RESTORED = 4


class InvalidSessionError(ValueError):
    """Raised when a tool references a session that does not exist."""


@dataclass(slots=True)
class GameSession:
    """All mutable state for one isolated game."""

    session_id: str
    player_name: str
    started_at: float
    stage: GameStage = GameStage.INITIAL
    inventory: set[str] = field(default_factory=set)
    hints_used: int = 0
    total_tool_calls: int = 1
    action_tool_calls: int = 0
    escaped: bool = False
    escaped_at: float | None = None
    final_score: int | None = None
    final_title: str | None = None


_TARGET_ALIASES = {
    "door": "door",
    "locked door": "door",
    "heavy door": "door",
    "keypad": "door",
    "door keypad": "door",
    "grandfather clock": "grandfather clock",
    "clock": "grandfather clock",
    "old clock": "grandfather clock",
    "old man": "grandfather clock",
    "bookshelf": "bookshelf",
    "bookcase": "bookshelf",
    "shelf": "bookshelf",
    "portrait": "portrait",
    "painting": "portrait",
    "picture": "portrait",
    "desk": "desk",
    "drawer": "desk",
    "desk drawer": "desk",
    "window": "window",
    "bricked window": "window",
    "rug": "rug",
    "carpet": "rug",
}

_ITEM_ALIASES = {
    "the hours": THE_HOURS,
    "hours": THE_HOURS,
    "book": THE_HOURS,
    "protruding book": THE_HOURS,
    "brass key": BRASS_KEY,
    "key": BRASS_KEY,
    "brass gear": BRASS_GEAR,
    "gear": BRASS_GEAR,
    "cog": BRASS_GEAR,
}


class GameManager:
    """Own and mutate independent in-memory game sessions."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._clock = clock
        self._id_factory = id_factory or (lambda: uuid.uuid4().hex)
        self._sessions: dict[str, GameSession] = {}
        self._lock = RLock()

    def start_game(self, player_name: str = "Agent") -> str:
        """Create a new isolated game and return its introduction."""
        with self._lock:
            session_id = self._new_session_id()
            clean_name = " ".join(player_name.split()) or "Agent"
            session = GameSession(
                session_id=session_id,
                player_name=clean_name,
                started_at=self._clock(),
            )
            self._sessions[session_id] = session
            return self._start_message(session)

    def restart(self, session_id: str) -> str:
        """Reset one game while retaining its session ID and player name."""
        with self._lock:
            current = self._require_session(session_id)
            restarted = GameSession(
                session_id=current.session_id,
                player_name=current.player_name,
                started_at=self._clock(),
            )
            self._sessions[session_id] = restarted
            return f"The room resets around you.\n\n{self._start_message(restarted)}"

    def look_around(self, session_id: str) -> str:
        """Describe the visible room in its current state."""
        with self._lock:
            session = self._begin_call(session_id, "look_around")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE

            description = (
                "The study is cramped but orderly. A heavy door with a keypad blocks the exit. A silent "
                "grandfather clock stands beside a packed bookshelf. Across the room are a clockmaker's portrait, "
                "a sturdy desk, a bricked-up window, and a worn rug."
            )
            if session.stage == GameStage.BOOK_REVEALED:
                description += " One book on the shelf, The Hours, protrudes farther than the others."
            elif session.stage >= GameStage.KEY_OWNED:
                description += " A narrow compartment in the bookshelf stands open behind The Hours."
            if session.stage >= GameStage.GEAR_OWNED:
                description += " The desk drawer is open."
            if session.stage >= GameStage.CLOCK_RESTORED:
                description += " A steady ticking now comes from the grandfather clock."
            return description

    def inspect(self, session_id: str, target: str) -> str:
        """Inspect one visible feature of the room."""
        with self._lock:
            session = self._begin_call(session_id, "inspect")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE

            canonical = self._resolve_target(target)
            if canonical is None:
                return self._unknown_thing(session)

            if canonical == "door":
                return "The heavy door is firmly locked. Beside it, a keypad waits for a four-digit code."
            if canonical == "grandfather clock":
                if session.stage >= GameStage.CLOCK_RESTORED:
                    return "The grandfather clock ticks steadily. Its hands have settled at 3:45."
                return (
                    "The grandfather clock is completely still. Its hands point to 3:45, and an empty spindle "
                    "shows where a gear is missing."
                )
            if canonical == "bookshelf":
                if session.stage == GameStage.INITIAL:
                    session.stage = GameStage.BOOK_REVEALED
                    return (
                        "Most of the books sit flush with the shelf, but one volume is slightly pulled out: The Hours."
                    )
                if session.stage == GameStage.BOOK_REVEALED:
                    return "The Hours still protrudes from the shelf as if it were meant to be pulled."
                return "The Hours is pulled forward, exposing a narrow, now-empty compartment behind it."
            if canonical == "portrait":
                return (
                    "The portrait shows the clockmaker watching his study with a tired expression. Taped behind "
                    'the frame is a small note: "For Elias, with all my love. - M."'
                )
            if canonical == "desk":
                if session.stage < GameStage.GEAR_OWNED:
                    return "The desk is scarred by years of work. Its only drawer is locked with a small keyhole."
                return (
                    'The open drawer is empty except for a note: "The silence hides the truth. Give the old man '
                    'back his heart."'
                )
            if canonical == "window":
                return "The window has been sealed completely with old brick. There is no way through it."
            return "You lift the worn rug. Dust outlines the floorboards beneath it, but there is nothing hidden."

    def pick_up(self, session_id: str, item: str) -> str:
        """Try to take or pull an item in the room."""
        with self._lock:
            session = self._begin_call(session_id, "pick_up")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE

            canonical = self._resolve_item(item)
            if canonical is None:
                if self._resolve_target(item) is not None:
                    return "You cannot carry that with you."
                return self._unknown_thing(session)

            if canonical == THE_HOURS:
                if session.stage == GameStage.INITIAL:
                    return "Nothing matching that description is visible. Inspect the bookshelf more closely."
                if session.stage == GameStage.BOOK_REVEALED:
                    session.stage = GameStage.KEY_OWNED
                    session.inventory.add(BRASS_KEY)
                    return (
                        "You pull The Hours. A hidden latch clicks, and a narrow compartment opens behind the book. "
                        "Inside is a brass key, which you take."
                    )
                return "The Hours is already pulled forward, and its hidden compartment is open."

            if canonical in session.inventory:
                return f"You're already carrying the {canonical}."
            if canonical == BRASS_GEAR and session.stage >= GameStage.CLOCK_RESTORED:
                return "The brass gear is fixed inside the grandfather clock now."
            return self._unknown_thing(session)

    def inventory(self, session_id: str) -> str:
        """Narrate what the player currently carries."""
        with self._lock:
            session = self._begin_call(session_id, "inventory")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE
            if not session.inventory:
                return "Your pockets are empty."
            if session.inventory == {BRASS_KEY}:
                return "You are carrying a brass key."
            return "You are carrying a brass key and a brass gear."

    def use(self, session_id: str, item: str, target: str) -> str:
        """Use one carried item on a room feature."""
        with self._lock:
            session = self._begin_call(session_id, "use")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE

            canonical_item = self._resolve_item(item)
            canonical_target = self._resolve_target(target)
            if canonical_item is None or canonical_target is None:
                return self._unknown_thing(session)
            if not self._item_is_discovered(session, canonical_item):
                return self._unknown_thing(session)

            if canonical_item == BRASS_KEY and canonical_target == "desk" and session.stage >= GameStage.GEAR_OWNED:
                return "The desk drawer is already open."
            if (
                canonical_item == BRASS_GEAR
                and canonical_target == "grandfather clock"
                and session.stage >= GameStage.CLOCK_RESTORED
            ):
                return "The brass gear is already turning inside the grandfather clock."
            if canonical_item not in session.inventory:
                display_name = "The Hours" if canonical_item == THE_HOURS else f"the {canonical_item}"
                return f"You aren't carrying {display_name}."

            if canonical_item == BRASS_KEY and canonical_target == "desk":
                session.stage = GameStage.GEAR_OWNED
                session.inventory.add(BRASS_GEAR)
                return (
                    "The brass key turns smoothly. The drawer opens, revealing a brass gear and a note: "
                    '"The silence hides the truth. Give the old man back his heart." You take the gear.'
                )
            if canonical_item == BRASS_GEAR and canonical_target == "grandfather clock":
                session.stage = GameStage.CLOCK_RESTORED
                session.inventory.remove(BRASS_GEAR)
                return (
                    "You fit the brass gear onto the empty spindle. The clock shudders to life, and its hands spin "
                    "around the face before settling once more at 3:45. A steady ticking fills the study."
                )
            return INVALID_ACTION_MESSAGE

    def enter_code(self, session_id: str, code: str) -> str:
        """Try a four-digit code on the door keypad."""
        with self._lock:
            session = self._begin_call(session_id, "enter_code")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE

            normalized = code.strip()
            if len(normalized) != 4 or not normalized.isascii() or not normalized.isdigit():
                return "The keypad emits a short buzz. It accepts exactly four digits."
            if normalized != CORRECT_CODE:
                return "The keypad emits a low error buzz. The door remains locked."
            return self._finish_game(session)

    def hint(self, session_id: str) -> str:
        """Give one state-aware hint, up to three per game."""
        with self._lock:
            session = self._begin_call(session_id, "hint")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE
            if session.hints_used >= 3:
                return NO_MORE_HINTS_MESSAGE

            if session.stage <= GameStage.BOOK_REVEALED:
                hint = "Some books are more than they seem."
            elif session.stage == GameStage.KEY_OWNED:
                hint = "Old craftsmen keep their secrets close to their work."
            elif session.stage == GameStage.GEAR_OWNED:
                hint = "The room has a heart that doesn't beat."
            else:
                hint = "Time is the only key left. Read the old man's face."
            session.hints_used += 1
            return hint

    def status(self, session_id: str) -> str:
        """Return current time, calls, hints, and score."""
        with self._lock:
            session = self._begin_call(session_id, "status")
            if session.escaped:
                return ALREADY_ESCAPED_MESSAGE
            elapsed = self._clock() - session.started_at
            return (
                f"Time elapsed: {self._format_duration(elapsed)}\n"
                f"Tool calls: {session.total_tool_calls}\n"
                f"Hints used: {session.hints_used}/3\n"
                f"Current score: {self._running_score(session)}"
            )

    def snapshot(self, session_id: str) -> GameSession:
        """Return a detached copy of a session for deterministic tests."""
        with self._lock:
            session = self._require_session(session_id)
            return replace(session, inventory=set(session.inventory))

    def _new_session_id(self) -> str:
        session_id = self._id_factory()
        while session_id in self._sessions:
            session_id = self._id_factory()
        return session_id

    def _require_session(self, session_id: str) -> GameSession:
        try:
            return self._sessions[session_id]
        except KeyError as error:
            raise InvalidSessionError(INVALID_SESSION_MESSAGE) from error

    def _begin_call(self, session_id: str, tool_name: str) -> GameSession:
        session = self._require_session(session_id)
        if session.escaped:
            return session
        session.total_tool_calls += 1
        if tool_name in ACTION_TOOLS:
            session.action_tool_calls += 1
        return session

    @staticmethod
    def _normalize_name(value: str) -> str:
        normalized = " ".join(value.strip().casefold().split())
        if len(normalized) >= 2 and normalized[0] == normalized[-1] and normalized[0] in {'"', "'"}:
            normalized = " ".join(normalized[1:-1].strip().split())
        return normalized

    @classmethod
    def _resolve_target(cls, target: str) -> str | None:
        return _TARGET_ALIASES.get(cls._normalize_name(target))

    @classmethod
    def _resolve_item(cls, item: str) -> str | None:
        return _ITEM_ALIASES.get(cls._normalize_name(item))

    @staticmethod
    def _item_is_discovered(session: GameSession, item: str) -> bool:
        if item == THE_HOURS:
            return session.stage >= GameStage.BOOK_REVEALED
        if item == BRASS_KEY:
            return session.stage >= GameStage.KEY_OWNED
        return session.stage >= GameStage.GEAR_OWNED

    @staticmethod
    def _start_message(session: GameSession) -> str:
        return f"Session ID: {session.session_id}\nPlayer: {session.player_name}\n\n{INTRODUCTION}"

    @staticmethod
    def _unknown_thing(session: GameSession) -> str:
        visible = "the door, grandfather clock, bookshelf, portrait, desk, window, and rug"
        if session.stage == GameStage.BOOK_REVEALED:
            visible += ", plus the protruding copy of The Hours"
        return f"There's no such thing here. You can see {visible}."

    @staticmethod
    def _running_score(session: GameSession) -> int:
        return 1000 - (10 * session.action_tool_calls) - (100 * session.hints_used)

    def _finish_game(self, session: GameSession) -> str:
        session.escaped = True
        session.escaped_at = self._clock()
        elapsed = max(0.0, session.escaped_at - session.started_at)
        speed_bonus = 5 * max(0, 15 - int(elapsed // 60))
        session.final_score = self._running_score(session) + speed_bonus
        session.final_title = self._title_for_calls(session.total_tool_calls)
        return (
            "The keypad clicks. The heavy door swings open. You've escaped The Clockmaker's Study!\n\n"
            f"Score: {session.final_score}\n"
            f"Tool calls: {session.total_tool_calls}\n"
            f"Time: {self._format_duration(elapsed)}\n"
            f"Hints used: {session.hints_used}\n"
            f"Title: {session.final_title}"
        )

    @staticmethod
    def _title_for_calls(tool_calls: int) -> str:
        if tool_calls <= 10:
            return "Master Escapist"
        if tool_calls <= 20:
            return "Clever Detective"
        return "Persistent Survivor"

    @staticmethod
    def _format_duration(elapsed_seconds: float) -> str:
        minutes, seconds = divmod(max(0, int(elapsed_seconds)), 60)
        return f"{minutes:02d}:{seconds:02d}"
