"""MCP protocol adapter for The Clockmaker's Study."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from escape_room_mcp.game import GameManager, InvalidSessionError

SERVER_NAME = "escape-room-mcp"
SERVER_INSTRUCTIONS = (
    "You are the player in an escape room. Begin by calling `start_game`. Explore with `look_around` and "
    "`inspect`, interact with what you discover, and find a way to open the locked door."
)

SessionId = Annotated[
    str,
    Field(
        strict=True,
        description="Session ID returned by start_game.",
    ),
]
RoomName = Annotated[
    str,
    Field(
        strict=True,
        description="Name or reasonable synonym for a visible room object.",
    ),
]
ItemName = Annotated[
    str,
    Field(
        strict=True,
        description="Name or reasonable synonym for an item in the room or inventory.",
    ),
]
KeypadCode = Annotated[
    str,
    Field(
        strict=True,
        description="Code to try on the door keypad, supplied as a string so leading zeroes are preserved.",
    ),
]
PlayerName = Annotated[
    str,
    Field(
        strict=True,
        min_length=1,
        max_length=80,
        description="Name to use for the player in this session.",
    ),
]

_STANDARD_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)
_RESTART_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)


def _text_result(text: str, *, is_error: bool = False) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=is_error)


def _game_call(operation: Callable[[], str]) -> CallToolResult:
    try:
        return _text_result(operation())
    except InvalidSessionError as error:
        return _text_result(str(error), is_error=True)


def create_server(game: GameManager | None = None) -> FastMCP:
    """Build a server around an injectable game manager."""
    manager = game or GameManager()
    server = FastMCP(name=SERVER_NAME, instructions=SERVER_INSTRUCTIONS)

    @server.tool(
        name="start_game",
        title="Start Escape Room",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def start_game(player_name: PlayerName = "Agent") -> CallToolResult:
        """Start a fresh escape-room session and receive its session ID and introduction."""
        return _text_result(manager.start_game(player_name))

    @server.tool(
        name="look_around",
        title="Look Around",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def look_around(session_id: SessionId) -> CallToolResult:
        """Survey the room and its currently visible features."""
        return _game_call(lambda: manager.look_around(session_id))

    @server.tool(
        name="inspect",
        title="Inspect Room Object",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def inspect(session_id: SessionId, target: RoomName) -> CallToolResult:
        """Examine one visible room object in greater detail."""
        return _game_call(lambda: manager.inspect(session_id, target))

    @server.tool(
        name="pick_up",
        title="Pick Up Item",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def pick_up(session_id: SessionId, item: ItemName) -> CallToolResult:
        """Try to take or pull an item you have discovered in the room."""
        return _game_call(lambda: manager.pick_up(session_id, item))

    @server.tool(
        name="inventory",
        title="Check Inventory",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def inventory(session_id: SessionId) -> CallToolResult:
        """Review the items you are currently carrying."""
        return _game_call(lambda: manager.inventory(session_id))

    @server.tool(
        name="use",
        title="Use Item",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def use(session_id: SessionId, item: ItemName, target: RoomName) -> CallToolResult:
        """Use an item from your inventory on a room object."""
        return _game_call(lambda: manager.use(session_id, item, target))

    @server.tool(
        name="enter_code",
        title="Enter Door Code",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def enter_code(session_id: SessionId, code: KeypadCode) -> CallToolResult:
        """Enter a candidate four-digit code on the locked door's keypad."""
        return _game_call(lambda: manager.enter_code(session_id, code))

    @server.tool(
        name="hint",
        title="Request Hint",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def hint(session_id: SessionId) -> CallToolResult:
        """Request a state-aware hint; at most three hints are available per game."""
        return _game_call(lambda: manager.hint(session_id))

    @server.tool(
        name="status",
        title="Check Game Status",
        annotations=_STANDARD_ANNOTATIONS,
        structured_output=False,
    )
    def status(session_id: SessionId) -> CallToolResult:
        """Check elapsed time, tool calls, hints used, and current score."""
        return _game_call(lambda: manager.status(session_id))

    @server.tool(
        name="restart",
        title="Restart Escape Room",
        annotations=_RESTART_ANNOTATIONS,
        structured_output=False,
    )
    def restart(session_id: SessionId) -> CallToolResult:
        """Discard progress and restart this session from the beginning."""
        return _game_call(lambda: manager.restart(session_id))

    return server


game_manager = GameManager()
mcp = create_server(game_manager)


def main() -> None:
    """Run the production server using the local stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
