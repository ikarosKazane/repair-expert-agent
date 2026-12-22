from __future__ import annotations

import os
import sys
import threading
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from .config import SCOPES, case_id_from_env, find_root
from .service import RepairService

Scope = Literal[
    "overview",
    "stability",
    "disk",
    "network",
    "performance",
    "devices",
    "security",
    "power",
]

_MAX_TOOL_OUTPUT_CHARS = 12_000

mcp = FastMCP(
    "repair",
    instructions=(
        "这是「电脑维修专家」的只读诊断工具箱。你没有任何 shell、文件读写或修改系统的能力。"
        "按技能指引先问诊，再调用 collect 采集脱敏证据，用 read_evidence 查看细节；"
        "证据不足时明确说明。需要修复时只能 list_fixes -> propose_fix 生成待确认请求，"
        "修复由使用者运行 修复.cmd 并输入 CONFIRM 后执行。不得编造工具或修复 ID。"
    ),
    log_level="ERROR",
)

_service: RepairService | None = None
_lock = threading.RLock()


def get_service() -> RepairService:
    global _service
    if _service is None:
        root = find_root()
        case_id = case_id_from_env()
        _service = RepairService(root, case_id)
        os.environ["REPAIR_CASE_ID"] = _service.case_id
    return _service


def _bounded(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep tool results compact even if a collector misbehaves."""
    import json

    if len(json.dumps(payload, ensure_ascii=False, default=str)) <= _MAX_TOOL_OUTPUT_CHARS:
        return payload
    trimmed = dict(payload)
    if isinstance(trimmed.get("summary"), dict):
        trimmed["summary"] = {"_trimmed": "摘要过大，请用 read_evidence 按 section 读取。"}
    if isinstance(trimmed.get("fixes"), list):
        trimmed["fixes"] = trimmed["fixes"][:20]
    return trimmed


@mcp.tool()
def collect(scope: Scope, elevate: bool = False) -> dict[str, Any]:
    """运行一类只读诊断采集，返回摘要和 evidence_id；细节用 read_evidence 查看。

    scope 可选：overview（系统总览）、stability（蓝屏/崩溃）、disk（磁盘与 BitLocker）、
    network（网络）、performance（性能/启动项/更新）、devices（打印机/设备）、
    security（安全状态）、power（电池/电源）。
    elevate=True 会弹出 Windows UAC 请求管理员权限做只读采集；只有确认需要时才用。
    本工具不会修改系统。
    """
    with _lock:
        return _bounded(get_service().collect(scope, elevate=elevate))


@mcp.tool()
def read_evidence(
    evidence_id: str,
    section: str = "all",
    offset: int = 0,
    limit: int = 6000,
) -> dict[str, Any]:
    """分页读取本次案例中已脱敏的证据。

    section 可以是 collect 返回的 sections 之一、errors 或 all。
    limit 范围 400–8000 字符；若返回 next_offset 不为 null，用它作为下一次 offset。
    """
    with _lock:
        return get_service().read_evidence(evidence_id, section, offset, limit)


@mcp.tool()
def list_fixes(category: str | None = None) -> dict[str, Any]:
    """列出允许提出的修复条目（不执行任何操作）。修复建议必须使用这里的 id。"""
    with _lock:
        return get_service().list_fixes(category)


@mcp.tool()
def propose_fix(fix_id: str, reason: str) -> dict[str, Any]:
    """提出一条待确认修复请求，不执行修复，不修改系统。

    fix_id 必须来自 list_fixes；reason 写清支持该修复的证据。
    返回 request_id 和让使用者运行的命令（修复.cmd <request_id>）。
    只有使用者核对并输入 CONFIRM 后，修复脚本才可能执行。
    """
    with _lock:
        return get_service().propose_fix(fix_id, reason)


@mcp.tool()
def get_fix_status(request_id: str) -> dict[str, Any]:
    """查看待确认修复的状态：pending / applied / failed 等，以及执行结果。"""
    with _lock:
        return get_service().get_fix_status(request_id)


@mcp.tool()
def save_report(markdown: str) -> dict[str, Any]:
    """把最终诊断报告（Markdown）脱敏后保存到 U 盘案例目录的 report.md。"""
    with _lock:
        return get_service().save_report(markdown)


def main() -> None:
    if sys.platform != "win32":
        # The collectors are Windows PowerShell; staying importable on other
        # platforms keeps unit tests and development tooling usable.
        print("repair-mcp: collectors require Windows", file=sys.stderr)
    mcp.run(transport="stdio")


__all__ = [
    "SCOPES",
    "collect",
    "get_fix_status",
    "list_fixes",
    "main",
    "mcp",
    "propose_fix",
    "read_evidence",
    "save_report",
]