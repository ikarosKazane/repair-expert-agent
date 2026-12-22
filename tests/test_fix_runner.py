from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="fix runner uses Windows PowerShell")

MARKER_SCRIPT = r"""
param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"
if ($Mode -eq 'Check') {
    Write-FixResult -FixId 'test-marker' -Mode $Mode -Ok $true -Message '检查通过，可以执行。' -OutputPath $OutputPath
    exit 0
}
Add-Content -LiteralPath $env:REPAIR_TEST_MARKER -Value 'applied' -Encoding UTF8
Write-FixResult -FixId 'test-marker' -Mode $Mode -Ok $true -Changed $true -Message '已写入测试标记。' -OutputPath $OutputPath
"""

BLOCKED_SCRIPT = r"""
param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"
if ($Mode -eq 'Check') {
    Write-FixResult -FixId 'test-blocked' -Mode $Mode -Ok $false -Message '前置条件不满足。' -OutputPath $OutputPath
    exit 0
}
Add-Content -LiteralPath $env:REPAIR_TEST_MARKER -Value 'blocked-should-never-run' -Encoding UTF8
Write-FixResult -FixId 'test-blocked' -Mode $Mode -Ok $true -Message '不应执行到这里。' -OutputPath $OutputPath
"""

CATALOG = {
    "version": 1,
    "fixes": [
        {
            "id": "test-marker",
            "title": "测试修复",
            "category": "test",
            "risk": "low",
            "requires_admin": False,
            "requires_restart": False,
            "create_restore_point": False,
            "estimated_seconds": 1,
            "description": "仅在临时目录写标记，用于测试确认流程。",
            "changes": ["写入测试标记"],
            "interrupts": "无",
            "rollback": "删除测试标记。",
            "script": "Test-Marker.ps1",
        },
        {
            "id": "test-blocked",
            "title": "会被前置检查拦截的修复",
            "category": "test",
            "risk": "low",
            "requires_admin": False,
            "requires_restart": False,
            "create_restore_point": False,
            "estimated_seconds": 1,
            "description": "前置检查永远失败。",
            "changes": ["不应发生"],
            "interrupts": "无",
            "rollback": "无。",
            "script": "Test-Blocked.ps1",
        },
    ],
}

CASE_ID = "DESKTOP-ABC123_20261222-093015"


def _bom_write(path: Path, text: str) -> None:
    path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))


@pytest.fixture
def runner_root(temp_root: Path) -> Path:
    fixes = temp_root / "app" / "fixes"
    _bom_write(fixes / "Test-Marker.ps1", MARKER_SCRIPT)
    _bom_write(fixes / "Test-Blocked.ps1", BLOCKED_SCRIPT)
    (fixes / "catalog.json").write_text(json.dumps(CATALOG, ensure_ascii=False), encoding="utf-8")
    (temp_root / "reports" / CASE_ID / "pending-fixes").mkdir(parents=True)
    return temp_root


def make_request(root: Path, request_id: str, fix_id: str = "test-marker", **overrides) -> dict:
    request = {
        "request_id": request_id,
        "case_id": CASE_ID,
        "fix_id": fix_id,
        "reason": "测试原因",
        "created_at": "2026-01-01T00:00:00+00:00",
        "catalog_version": 1,
        "status": "pending",
    }
    request.update(overrides)
    path = root / "reports" / CASE_ID / "pending-fixes" / f"{request_id}.json"
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    return request


def run_runner(root: Path, request_id: str, stdin_text: str = "", extra=(), marker: Path | None = None):
    script = root / "app" / "fix-runner" / "Invoke-PendingFix.ps1"
    env = dict(os.environ)
    if marker is not None:
        env["REPAIR_TEST_MARKER"] = str(marker)
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-RequestId",
            request_id,
            *extra,
        ],
        input=stdin_text,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        cwd=str(root),
        env=env,
        timeout=60,
    )
    return completed


def result_path(root: Path, request_id: str) -> Path:
    return root / "reports" / CASE_ID / "fix-results" / f"{request_id}.json"


def test_preview_does_not_execute_or_create_result(runner_root, tmp_path):
    marker = tmp_path / "marker.txt"
    make_request(runner_root, "test-marker-aaaaaa")
    completed = run_runner(runner_root, "test-marker-aaaaaa", extra=["-Preview"], marker=marker)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert not marker.exists()
    assert not result_path(runner_root, "test-marker-aaaaaa").exists()


def test_without_confirm_nothing_runs(runner_root, tmp_path):
    marker = tmp_path / "marker.txt"
    make_request(runner_root, "test-marker-bbbbbb")
    completed = run_runner(runner_root, "test-marker-bbbbbb", stdin_text="yes please\n", marker=marker)
    assert completed.returncode == 1
    assert not marker.exists()
    result = json.loads(result_path(runner_root, "test-marker-bbbbbb").read_text(encoding="utf-8-sig"))
    assert result["status"] == "cancelled"
    assert result["ok"] is False
    assert "CONFIRM" in result["message"]


def test_confirm_runs_once_and_records_audit_log(runner_root, tmp_path):
    marker = tmp_path / "marker.txt"
    make_request(runner_root, "test-marker-cccccc")
    completed = run_runner(runner_root, "test-marker-cccccc", stdin_text="CONFIRM\n", marker=marker)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert marker.read_text(encoding="utf-8-sig").strip() == "applied"
    result = json.loads(result_path(runner_root, "test-marker-cccccc").read_text(encoding="utf-8-sig"))
    assert result["status"] == "applied"
    assert result["ok"] is True and result["changed"] is True

    log = (runner_root / "reports" / CASE_ID / "actions.log").read_text(encoding="utf-8")
    assert "fix_confirmed" in log and "fix_result" in log

    # A second attempt must not apply again.
    again = run_runner(runner_root, "test-marker-cccccc", stdin_text="CONFIRM\n", marker=marker)
    assert again.returncode == 0
    assert marker.read_text(encoding="utf-8-sig").strip() == "applied"


def test_failed_precondition_blocks_before_prompt(runner_root, tmp_path):
    marker = tmp_path / "marker.txt"
    make_request(runner_root, "test-blocked-dddddd", fix_id="test-blocked")
    completed = run_runner(runner_root, "test-blocked-dddddd", stdin_text="CONFIRM\n", marker=marker)
    assert completed.returncode == 1
    assert not marker.exists()
    result = json.loads(result_path(runner_root, "test-blocked-dddddd").read_text(encoding="utf-8-sig"))
    assert result["status"] == "blocked"
    assert result["message"] == "前置条件不满足。"


def test_tampered_or_unknown_requests_are_rejected(runner_root, tmp_path):
    marker = tmp_path / "marker.txt"
    make_request(runner_root, "test-marker-eeeeee", case_id="other-case-9999")
    done = run_runner(runner_root, "test-marker-eeeeee", stdin_text="CONFIRM\n", marker=marker)
    assert done.returncode == 1 and not marker.exists()

    make_request(runner_root, "test-marker-ffffff", fix_id="not-in-catalog")
    done = run_runner(runner_root, "test-marker-ffffff", stdin_text="CONFIRM\n", marker=marker)
    assert done.returncode == 1 and not marker.exists()
    result = json.loads(result_path(runner_root, "test-marker-ffffff").read_text(encoding="utf-8-sig"))
    assert result["status"] == "blocked"

    done = run_runner(runner_root, "does-not-exist-1234", stdin_text="CONFIRM\n", marker=marker)
    assert done.returncode == 1 and not marker.exists()

    done = run_runner(runner_root, "../../evil", marker=marker)
    assert done.returncode == 1 and not marker.exists()