"""Shared deterministic fixtures for the escape-room tests."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from escape_room_mcp.game import GameManager


@dataclass
class FakeClock:
    """A manually advanced monotonic clock."""

    value: float = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def game(fake_clock: FakeClock) -> GameManager:
    session_ids = iter(f"session-{index}" for index in range(1, 100))
    return GameManager(clock=fake_clock, id_factory=lambda: next(session_ids))


@pytest.fixture
def session_id(game: GameManager) -> str:
    game.start_game()
    return "session-1"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
