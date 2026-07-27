"""End-to-end smoke test for the packaged stdio entry point."""

from __future__ import annotations

import os
import re
import sysconfig
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@pytest.mark.anyio
async def test_packaged_server_over_stdio() -> None:
    executable_name = "escape-room-mcp.exe" if os.name == "nt" else "escape-room-mcp"
    executable = Path(sysconfig.get_path("scripts")) / executable_name
    assert executable.is_file()
    parameters = StdioServerParameters(
        command=str(executable),
        args=[],
    )

    async with (
        stdio_client(parameters) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as client,
    ):
        initialized = await client.initialize()
        listed = await client.list_tools()
        started = await client.call_tool("start_game", {})
        text = started.content[0].text
        match = re.search(r"^Session ID: (.+)$", text, re.MULTILINE)
        assert match is not None
        won = await client.call_tool("enter_code", {"session_id": match.group(1), "code": "0345"})

    assert initialized.serverInfo.name == "escape-room-mcp"
    assert len(listed.tools) == 10
    assert won.isError is False
    assert "Master Escapist" in won.content[0].text
