from __future__ import annotations

import asyncio
import json
from pathlib import Path

from anchorhold import mcp_server

ROOT = Path(__file__).parents[1]
PLUGIN_FILES = [
    ".claude-plugin/marketplace.json",
    "plugin/.claude-plugin/plugin.json",
    "plugin/.mcp.json",
    "plugin/hooks/hooks.json",
]


def test_plugin_files():
    # given
    registered = {t.name: t.inputSchema for t in asyncio.run(mcp_server.mcp.list_tools())}

    # when
    marketplace, manifest, servers, hooks = (json.loads((ROOT / p).read_text(encoding="utf-8")) for p in PLUGIN_FILES)

    # then
    assert marketplace["name"] == "anchorhold"
    assert [p["name"] for p in marketplace["plugins"]] == ["anchorhold"]
    assert manifest["name"] == "anchorhold"
    assert "version" not in manifest
    assert servers["mcpServers"]["anchorhold"]["command"] == "anchorhold-mcp"
    entries = [h for groups in hooks["hooks"].values() for group in groups for h in group["hooks"]]
    assert entries
    for entry in entries:
        assert entry["server"] == "plugin:anchorhold:anchorhold"
        schema = registered[entry["tool"]]
        assert set(schema.get("required", [])) <= set(entry["input"]) <= set(schema["properties"])
    agent_groups = hooks["hooks"]["PreToolUse"]
    assert [group["matcher"] for group in agent_groups] == ["Agent"]
    assert [entry["input"] for entry in agent_groups[0]["hooks"]] == [
        {"tool_input": "${tool_input}", "session_id": "${session_id}"}
    ]
