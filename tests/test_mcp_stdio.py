from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from conftest import REPO_ROOT


def _payload(result):
    structured = getattr(result, "structuredContent", None)
    if structured:
        if set(structured.keys()) == {"result"}:
            return structured["result"]
        return structured
    return json.loads(result.content[0].text)


def test_mcp_stdio_lists_only_read_only_tools_and_round_trips(temp_root: Path):
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "REPAIR_ROOT": str(temp_root),
            "REPAIR_CASE_ID": "mcptest-0001",
            "PYTHONUTF8": "1",
        }
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "repair_mcp"],
        env=env,
        cwd=str(temp_root),
    )

    async def scenario() -> None:
        with open(os.devnull, "w", encoding="utf-8") as errlog:
            async with stdio_client(params, errlog=errlog) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    names = {tool.name for tool in tools.tools}
                    assert names == {
                        "collect",
                        "read_evidence",
                        "list_fixes",
                        "propose_fix",
                        "get_fix_status",
                        "save_report",
                    }

                    fixes = _payload(await session.call_tool("list_fixes", {"category": "network"}))
                    assert fixes["ok"] is True
                    assert {item["id"] for item in fixes["fixes"]} == {
                        "flush-dns",
                        "renew-dhcp",
                        "reset-network-stack",
                    }

                    proposal = _payload(
                        await session.call_tool(
                            "propose_fix",
                            {"fix_id": "flush-dns", "reason": "MCP 测试：DNS 缓存异常"},
                        )
                    )
                    request_id = proposal["request_id"]
                    assert proposal["command"] == f"修复.cmd {request_id}"

                    status = _payload(await session.call_tool("get_fix_status", {"request_id": request_id}))
                    assert status["status"] == "pending"

                    report = _payload(
                        await session.call_tool(
                            "save_report",
                            {"markdown": "# 报告\n路径 C:\\Users\\alice\\x 已脱敏"},
                        )
                    )
                    assert report["ok"] is True
                    saved = (temp_root / "reports" / "mcptest-0001" / "report.md").read_text(encoding="utf-8")
                    assert "alice" not in saved

                    bad = await session.call_tool("collect", {"scope": "shell"})
                    assert bad.isError is True

                    bad_fix = await session.call_tool("propose_fix", {"fix_id": "format-disk", "reason": "x"})
                    assert bad_fix.isError is True

    asyncio.run(asyncio.wait_for(scenario(), timeout=45))