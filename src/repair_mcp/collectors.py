from __future__ import annotations

import json
import os
import secrets
import subprocess
from pathlib import Path
from typing import Any

from .config import SCOPE_SCRIPTS, SCOPES

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
COLLECTOR_TIMEOUTS = {
    "overview": 90,
    "stability": 180,
    "disk": 90,
    "network": 120,
    "performance": 120,
    "devices": 120,
    "security": 120,
    "power": 120,
}


class CollectorError(RuntimeError):
    """A collector did not produce usable output."""


class CollectorRunner:
    """Runs fixed PowerShell collectors by scope; never accepts a script path."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.collectors_dir = self.root / "app" / "collectors"
        self.elevation_helper = self.root / "app" / "helpers" / "Run-ElevatedCollector.ps1"

    def script_for(self, scope: str) -> Path:
        if scope not in SCOPES:
            raise ValueError(f"unknown scope: {scope}")
        script = (self.collectors_dir / SCOPE_SCRIPTS[scope]).resolve()
        if script.parent != self.collectors_dir.resolve():
            raise CollectorError("collector path escaped collector directory")
        if not script.is_file():
            raise CollectorError(f"collector script not found for scope: {scope}")
        return script

    def run(
        self,
        scope: str,
        *,
        elevate: bool,
        tmp_dir: Path,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        script = self.script_for(scope)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        output_path = tmp_dir / f"collector-{scope}-{secrets.token_hex(6)}.json"
        effective_timeout = timeout or COLLECTOR_TIMEOUTS.get(scope, 120)

        if elevate:
            if not self.elevation_helper.is_file():
                return {
                    "ok": False,
                    "error": "管理员采集助手缺失，无法请求管理员权限。",
                    "elevation_cancelled": False,
                    "returncode": -1,
                }
            argv = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(self.elevation_helper),
                "-ScriptPath",
                str(script),
                "-OutputPath",
                str(output_path),
            ]
        else:
            argv = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-OutputPath",
                str(output_path),
            ]

        try:
            completed = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=effective_timeout,
                shell=False,
                creationflags=CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            self._cleanup(output_path)
            return {
                "ok": False,
                "error": f"采集超时（{effective_timeout} 秒）。",
                "elevation_cancelled": False,
                "returncode": -1,
            }
        except OSError as exc:
            self._cleanup(output_path)
            return {
                "ok": False,
                "error": f"无法启动采集进程：{type(exc).__name__}",
                "elevation_cancelled": False,
                "returncode": -1,
            }

        try:
            if completed.returncode == 1223 and elevate:
                return {
                    "ok": False,
                    "error": "管理员授权被取消，未执行提权采集。",
                    "elevation_cancelled": True,
                    "returncode": completed.returncode,
                }
            if not output_path.is_file():
                stderr_tail = (completed.stderr or "").strip()[-400:]
                return {
                    "ok": False,
                    "error": "采集脚本未生成结果。"
                    + (f" 详情：{stderr_tail}" if stderr_tail else ""),
                    "elevation_cancelled": False,
                    "returncode": completed.returncode,
                }
            try:
                raw = json.loads(output_path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError) as exc:
                return {
                    "ok": False,
                    "error": f"采集结果不是有效 JSON：{type(exc).__name__}",
                    "elevation_cancelled": False,
                    "returncode": completed.returncode,
                }
            if not isinstance(raw, dict) or not isinstance(raw.get("data"), dict):
                return {
                    "ok": False,
                    "error": "采集结果结构无效。",
                    "elevation_cancelled": False,
                    "returncode": completed.returncode,
                }
            return {"ok": True, "raw": raw, "returncode": completed.returncode}
        finally:
            self._cleanup(output_path)

    @staticmethod
    def _cleanup(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass