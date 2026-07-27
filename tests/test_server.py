"""Protocol-level tests using the SDK's in-memory transport."""

from __future__ import annotations

import re

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult

from escape_room_mcp.game import GameManager
from escape_room_mcp.server import SERVER_INSTRUCTIONS, SERVER_NAME, create_server
from tests.conftest import FakeClock

EXPECTED_TOOLS = {
    "start_game",
    "look_around",
    "inspect",
    "pick_up",
    "inventory",
    "use",
    "enter_code",
    "hint",
    "status",
    "restart",
}


def _response_text(result: CallToolResult) -> str:
    content = result.content
    assert len(content) == 1
    assert content[0].type == "text"
    return content[0].text


def _session_id(text: str) -> str:
    match = re.search(r"^Session ID: (.+)$", text, re.MULTILINE)
    assert match is not None
    return match.group(1)


def test_server_metadata_is_exact_and_spoiler_free() -> None:
    server = create_server()

    assert server.name == SERVER_NAME
    assert server.instructions == SERVER_INSTRUCTIONS
    assert "0345" not in SERVER_INSTRUCTIONS
    assert "brass key" not in SERVER_INSTRUCTIONS
    assert "brass gear" not in SERVER_INSTRUCTIONS


@pytest.mark.anyio
async def test_tool_listing_has_exact_names_and_schemas() -> None:
    server = create_server()
    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        listed = await client.list_tools()

    assert {tool.name for tool in listed.tools} == EXPECTED_TOOLS
    tools = {tool.name: tool for tool in listed.tools}
    assert tools["start_game"].inputSchema["properties"]["player_name"]["default"] == "Agent"
    assert set(tools["use"].inputSchema["required"]) == {"session_id", "item", "target"}
    assert tools["enter_code"].inputSchema["properties"]["code"]["type"] == "string"
    assert tools["restart"].annotations.destructiveHint is True
    assert all(tool.annotations.openWorldHint is False for tool in listed.tools)
    assert all(tool.outputSchema is None for tool in listed.tools)
    assert all("0345" not in (tool.description or "") for tool in listed.tools)


@pytest.mark.anyio
async def test_complete_game_through_mcp_returns_only_text() -> None:
    clock = FakeClock()
    game = GameManager(clock=clock, id_factory=lambda: "protocol-session")
    server = create_server(game)

    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        started = await client.call_tool("start_game", {"player_name": "Protocol Agent"})
        assert started.isError is False
        assert started.structuredContent is None
        session_id = _session_id(_response_text(started))

        calls = [
            ("inspect", {"session_id": session_id, "target": "bookshelf"}),
            ("pick_up", {"session_id": session_id, "item": "The Hours"}),
            ("use", {"session_id": session_id, "item": "brass key", "target": "desk"}),
            ("use", {"session_id": session_id, "item": "brass gear", "target": "clock"}),
            ("enter_code", {"session_id": session_id, "code": "0345"}),
        ]
        results = [await client.call_tool(name, arguments) for name, arguments in calls]

    assert all(result.isError is False for result in results)
    assert all(result.structuredContent is None for result in results)
    assert "Score: 1025" in _response_text(results[-1])


@pytest.mark.anyio
async def test_observational_and_control_tools_through_mcp() -> None:
    game = GameManager(clock=lambda: 0.0, id_factory=lambda: "control-session")
    server = create_server(game)
    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        started = await client.call_tool("start_game", {})
        session_id = _session_id(_response_text(started))
        inventory = await client.call_tool("inventory", {"session_id": session_id})
        hint = await client.call_tool("hint", {"session_id": session_id})
        status = await client.call_tool("status", {"session_id": session_id})
        restarted = await client.call_tool("restart", {"session_id": session_id})

    assert _response_text(inventory) == "Your pockets are empty."
    assert _response_text(hint) == "Some books are more than they seem."
    assert "Tool calls: 4" in _response_text(status)
    assert _response_text(restarted).startswith("The room resets around you.")
    assert game.snapshot(session_id).total_tool_calls == 1


@pytest.mark.anyio
async def test_invalid_session_is_a_tool_error() -> None:
    server = create_server()
    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        result = await client.call_tool("look_around", {"session_id": "missing"})

    assert result.isError is True
    assert _response_text(result) == "No game exists for that session ID. Call `start_game` first."
    assert result.structuredContent is None


@pytest.mark.anyio
async def test_schema_errors_do_not_mutate_the_game() -> None:
    game = GameManager(clock=lambda: 0.0, id_factory=lambda: "schema-session")
    server = create_server(game)
    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        started = await client.call_tool("start_game", {})
        session_id = _session_id(_response_text(started))
        invalid = await client.call_tool("enter_code", {"session_id": session_id, "code": 345})

    assert invalid.isError is True
    assert "string" in _response_text(invalid).lower()
    assert game.snapshot(session_id).total_tool_calls == 1
    assert game.snapshot(session_id).action_tool_calls == 0


@pytest.mark.anyio
async def test_domain_invalid_code_is_narrative_and_metered() -> None:
    game = GameManager(clock=lambda: 0.0, id_factory=lambda: "invalid-code-session")
    server = create_server(game)
    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        started = await client.call_tool("start_game", {})
        session_id = _session_id(_response_text(started))
        invalid = await client.call_tool("enter_code", {"session_id": session_id, "code": ""})

    assert invalid.isError is False
    assert _response_text(invalid) == "The keypad emits a short buzz. It accepts exactly four digits."
    assert game.snapshot(session_id).total_tool_calls == 2
    assert game.snapshot(session_id).action_tool_calls == 1


@pytest.mark.anyio
async def test_blank_player_name_uses_the_default() -> None:
    server = create_server(GameManager(clock=lambda: 0.0, id_factory=lambda: "blank-player-session"))
    async with create_connected_server_and_client_session(server, raise_exceptions=True) as client:
        started = await client.call_tool("start_game", {"player_name": ""})

    assert started.isError is False
    assert "Player: Agent" in _response_text(started)


def test_main_runs_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    from escape_room_mcp import server as server_module

    transports: list[str] = []
    monkeypatch.setattr(server_module.mcp, "run", lambda *, transport: transports.append(transport))
    server_module.main()
    assert transports == ["stdio"]
