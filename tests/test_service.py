from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from repair_mcp.service import RepairService

RAW_SCOPE = {
    "overview": {
        "os": {"caption": "Windows 11", "user": "should-be-dropped"},
        "hardware": {"model": "Test PC", "total_memory_gb": 16},
        "volumes": [{"drive": "C:", "free_percent": 42.0}],
        "unknown_top_level": {"x": 1},
    },
    "disk": {
        "physical_disks": [{"name": "SSD", "health": "Healthy"}],
        "volumes": [{"drive": "C:", "free_percent": 42.0}],
        "bitlocker": None,
    },
    "network": {"adapters": [{"name": "Ethernet", "status": "Up"}]},
}


class FakeRunner:
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    def run(self, scope, *, elevate, tmp_dir, timeout=None):
        self.calls.append((scope, elevate))
        if scope in self.results:
            return self.results[scope]
        raw = {
            "schema_version": 1,
            "scope": scope,
            "collected_at": "2026-01-01T00:00:00+00:00",
            "elevated": bool(elevate),
            "errors": [],
            "data": RAW_SCOPE.get(scope, {}),
        }
        return {"ok": True, "raw": raw, "returncode": 0}


def make_service(temp_root: Path, runner=None, case_id="testcase-0001") -> RepairService:
    return RepairService(temp_root, case_id, runner=runner or FakeRunner())


def test_collect_sanitizes_saves_and_summarises(temp_root):
    runner = FakeRunner()
    svc = make_service(temp_root, runner)

    result = svc.collect("overview")

    assert result["ok"] is True
    assert result["case_id"] == "testcase-0001"
    assert result["evidence_id"].startswith("overview-")
    assert result["summary"]["os"]["caption"] == "Windows 11"
    assert result["summary"]["volumes"]["count"] == 1
    assert "unknown_top_level" not in result["summary"]

    saved = svc.store.load_evidence(result["evidence_id"])
    assert saved["data"]["os"] == {"caption": "Windows 11"}
    assert "unknown_top_level" not in saved["data"]
    assert runner.calls == [("overview", False)]


def test_elevation_hint_only_when_relevant(temp_root):
    svc = make_service(temp_root)
    assert svc.collect("overview")["elevation_hint"] is False
    disk = svc.collect("disk")
    assert disk["elevation_hint"] is True
    assert disk["elevated"] is False


def test_collect_failure_is_reported_without_raising(temp_root):
    runner = FakeRunner(
        results={
            "disk": {
                "ok": False,
                "error": "管理员授权被取消，未执行提权采集。",
                "elevation_cancelled": True,
                "returncode": 1223,
            }
        }
    )
    svc = make_service(temp_root, runner)
    result = svc.collect("disk", elevate=True)
    assert result["ok"] is False
    assert result["elevation_cancelled"] is True
    assert "取消" in result["error"]


def test_collect_rejects_unknown_scope(temp_root):
    with pytest.raises(ValueError):
        make_service(temp_root).collect("total_control")


def test_read_evidence_paginates_and_validates(temp_root):
    runner = FakeRunner()
    svc = make_service(temp_root, runner)
    result = svc.collect("overview")
    evidence_id = result["evidence_id"]

    first = svc.read_evidence(evidence_id, "hardware", 0, 400)
    assert first["total_chars"] < 400
    assert first["next_offset"] is None

    # Force multi-chunk reading of the whole record.
    chunks = []
    offset = 0
    while True:
        page = svc.read_evidence(evidence_id, "all", offset, 400)
        assert len(page["text"]) <= 400
        chunks.append(page["text"])
        if page["next_offset"] is None:
            break
        offset = page["next_offset"]
    full = "".join(chunks)
    assert json.loads(full)["data"]["os"]["caption"] == "Windows 11"

    with pytest.raises(ValueError):
        svc.read_evidence(evidence_id, "not-a-section")
    with pytest.raises(ValueError):
        svc.read_evidence("../../etc/passwd")
    with pytest.raises(FileNotFoundError):
        svc.read_evidence("overview-000000-abcdef")
    with pytest.raises(ValueError):
        svc.read_evidence(evidence_id, "all", -1, 400)


def test_list_and_propose_fix_only_write_pending_request(temp_root):
    svc = make_service(temp_root)

    listing = svc.list_fixes()
    assert listing["ok"] is True
    ids = {item["id"] for item in listing["fixes"]}
    assert {"flush-dns", "restart-spooler", "clear-print-queue"} <= ids
    assert all("script" not in item for item in listing["fixes"])

    network_only = svc.list_fixes("network")
    assert {item["id"] for item in network_only["fixes"]} == {"flush-dns", "renew-dhcp", "reset-network-stack"}

    proposal = svc.propose_fix("flush-dns", "DNS 解析失败，其他网络测试正常，用户目录 C:\\Users\\alice\\x")
    assert proposal["ok"] is True
    request_id = proposal["request_id"]
    assert proposal["command"] == f"修复.cmd {request_id}"
    assert "CONFIRM" in proposal["how_to_confirm"]

    pending = svc.store.read_pending(request_id)
    assert pending["status"] == "pending"
    assert "alice" not in pending["reason"]
    assert svc.store.read_fix_result(request_id) is None

    status = svc.get_fix_status(request_id)
    assert status["found"] is True and status["status"] == "pending"

    with pytest.raises(ValueError):
        svc.propose_fix("format-disk", "nope")
    with pytest.raises(ValueError):
        svc.propose_fix("flush-dns", " ")


def test_fix_status_sanitizes_runner_result(temp_root):
    svc = make_service(temp_root)
    request_id = svc.propose_fix("flush-dns", "DNS 异常")["request_id"]
    svc.store.write_fix_result(
        request_id,
        {
            "request_id": request_id,
            "fix_id": "flush-dns",
            "status": "failed",
            "ok": False,
            "message": r"失败：C:\Users\alice\AppData 中出错，访问 8.8.8.8 超时",
            "details": [r"C:\Users\alice\secret.txt"],
        },
    )
    status = svc.get_fix_status(request_id)
    assert status["status"] == "failed"
    blob = json.dumps(status, ensure_ascii=False)
    assert "alice" not in blob
    assert "8.8.8.8" not in blob
    assert "%USERPROFILE%" in blob

    with pytest.raises(ValueError):
        svc.get_fix_status("../bad")


def test_save_report_scrubs_identity_and_validates(temp_root):
    svc = make_service(temp_root)
    result = svc.save_report("# 报告\n路径 C:\\Users\\alice\\x，邮箱 a@b.com，公网 1.2.3.4")
    assert result["ok"] is True
    path = temp_root / "reports" / "testcase-0001" / "report.md"
    text = path.read_text(encoding="utf-8")
    assert "alice" not in text and "a@b.com" not in text and "1.2.3.4" not in text
    assert "%USERPROFILE%" in text

    with pytest.raises(ValueError):
        svc.save_report("   ")
    with pytest.raises(ValueError):
        svc.save_report("x" * 200_001)


def test_mcp_surface_has_no_command_or_apply_tool():
    from repair_mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    names = {tool.name for tool in tools}
    assert names == {
        "collect",
        "read_evidence",
        "list_fixes",
        "propose_fix",
        "get_fix_status",
        "save_report",
    }
    for forbidden in ("run_command", "apply_fix", "execute_fix", "read_file", "write_file", "shell"):
        assert forbidden not in names