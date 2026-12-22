"""电脑维修专家 · 桌面会话窗口.

A small Tkinter app around Claude Agent SDK. When launched directly (the root
exe / shortcut) it verifies the manifest, checks the model endpoint, shows the
consent notice and then hosts one persistent chat session with a clickable Stop
button. Stop sends the SDK interrupt request and keeps the session alive for
follow-up questions. Started via the legacy PowerShell launcher with
REPAIR_PREAUTHORIZED=1, those checks are skipped because the launcher did them.
"""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from repair_mcp.config import CASE_ID_RE, new_case_id

TOOL_LABELS = {
    "mcp__repair__collect": "只读采集",
    "mcp__repair__read_evidence": "读取证据",
    "mcp__repair__list_fixes": "查看修复目录",
    "mcp__repair__propose_fix": "提出修复请求（不会执行）",
    "mcp__repair__get_fix_status": "查询修复结果",
    "mcp__repair__save_report": "保存报告",
    "Skill": "加载技能",
}

ALLOWED_PROVIDER_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_")
SECRETISH = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")


def _hide_sdk_backend_console() -> None:
    """Stop the SDK's console-subsystem backend from opening a visible console window.

    The GUI is a windowed exe; without CREATE_NO_WINDOW, Windows creates a separate
    black console titled "claude" for the child process. anyio.open_process accepts
    creationflags, so wrap it narrowly for the SDK transport module.
    """
    if os.name != "nt":
        return
    try:
        import subprocess as _subprocess

        from claude_agent_sdk._internal.transport import subprocess_cli as sdk_transport

        if getattr(sdk_transport, "_repair_console_patched", False):
            return
        original = sdk_transport.anyio.open_process

        async def hidden_open_process(*args: Any, **kwargs: Any) -> Any:
            flags = int(kwargs.get("creationflags", 0) or 0)
            kwargs["creationflags"] = flags | _subprocess.CREATE_NO_WINDOW
            return await original(*args, **kwargs)

        sdk_transport.anyio.open_process = hidden_open_process
        sdk_transport._repair_console_patched = True  # type: ignore[attr-defined]
    except Exception:
        # Hiding the console is cosmetic; never prevent the session from starting.
        pass


_hide_sdk_backend_console()


def find_root() -> Path:
    env = os.environ.get("REPAIR_ROOT", "").strip()
    if env:
        return Path(env).resolve()
    if getattr(sys, "frozen", False):
        # <root>/app/gui/repair-gui.exe
        return Path(sys.executable).resolve().parents[2]
    return Path(__file__).resolve().parents[1]


def friendly_error(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    if len(text) > 500:
        text = text[:500] + "…"
    return text


def verify_manifest(root: Path, progress: Callable[[int, int], None] | None = None) -> int:
    """Verify every file listed in manifest.sha256 (same rules as the PowerShell launcher)."""
    manifest = root / "manifest.sha256"
    if not manifest.is_file():
        raise RuntimeError("缺少完整性清单 manifest.sha256，请重新生成或复制完整的程序文件夹。")
    lines = [line.strip() for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(lines) < 5:
        raise RuntimeError("完整性清单内容过少，无法确认 U 盘文件。")
    root_resolved = root.resolve()
    bad: list[str] = []
    checked = 0
    total = len(lines)
    for line in lines:
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if not match:
            raise RuntimeError("manifest.sha256 格式损坏，已停止启动。")
        expected = match.group(1).lower()
        relative = match.group(2).strip().replace("\\", "/")
        full = (root_resolved / relative).resolve()
        if root_resolved not in full.parents:
            raise RuntimeError("manifest.sha256 包含越界路径，已停止启动。")
        if not full.is_file():
            bad.append(relative + "（缺失）")
        else:
            digest = hashlib.sha256()
            with full.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                bad.append(relative + "（内容不一致）")
        checked += 1
        if progress is not None:
            progress(checked, total)
        if len(bad) >= 10:
            break
    if bad:
        raise RuntimeError("以下文件与完整性清单不一致，U 盘可能被改动或损坏：\n" + "\n".join("· " + item for item in bad))
    return checked


def check_service_connectivity(env: dict[str, str], timeout: float = 5.0) -> str:
    """Check TCP reachability of the configured model endpoint; return host name."""
    base_url = env.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
    try:
        parsed = urlparse(base_url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise RuntimeError("模型服务地址（ANTHROPIC_BASE_URL）格式无效。") from exc
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise RuntimeError("模型服务地址（ANTHROPIC_BASE_URL）必须以 http:// 或 https:// 开头。")
    try:
        with socket.create_connection((parsed.hostname, port), timeout=timeout):
            pass
    except OSError as exc:
        raise RuntimeError(
            f"无法连接到模型服务 {parsed.hostname}:{port}。本工具需要联网访问模型服务，请检查网络或公司防火墙。"
        ) from exc
    return parsed.hostname


def prepare_env(root: Path, case_id: str) -> dict[str, str]:
    """Build the child environment from provider.json / credentials.json and inherited env."""
    env = dict(os.environ)

    provider_path = root / "config" / "provider.json"
    if provider_path.is_file():
        try:
            provider = json.loads(provider_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"config/provider.json 无法读取：{type(exc).__name__}") from exc
        provider_env = provider.get("env") if isinstance(provider, dict) else None
        if isinstance(provider_env, dict):
            for name, value in provider_env.items():
                upper = str(name).upper()
                if not upper.startswith(ALLOWED_PROVIDER_PREFIXES):
                    continue
                if any(part in upper for part in SECRETISH):
                    continue
                env[str(name)] = str(value)

    credential_path = root / "config" / "credentials.json"
    if credential_path.is_file():
        try:
            cred = json.loads(credential_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"config/credentials.json 无法读取：{type(exc).__name__}") from exc
        auth_env = str(cred.get("auth_env", "")) if isinstance(cred, dict) else ""
        value = cred.get("value") if isinstance(cred, dict) else ""
        if auth_env not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN") or not isinstance(value, str) or not value.strip():
            raise RuntimeError("config/credentials.json 结构无效（需要 auth_env 和 value）")
        other = "ANTHROPIC_API_KEY" if auth_env == "ANTHROPIC_AUTH_TOKEN" else "ANTHROPIC_AUTH_TOKEN"
        env.pop(other, None)
        env[auth_env] = value

    if not env.get("ANTHROPIC_API_KEY") and not env.get("ANTHROPIC_AUTH_TOKEN"):
        raise RuntimeError("没有可用的模型密钥：请通过启动器启动，或检查 config/credentials.json / 环境变量。")

    env["REPAIR_ROOT"] = str(root)
    env["REPAIR_CASE_ID"] = case_id
    env.setdefault("CLAUDE_CONFIG_DIR", str(root / "state" / "claude"))
    env.setdefault("DISABLE_AUTOUPDATER", "1")
    env.setdefault("DISABLE_TELEMETRY", "1")
    env.setdefault("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
    env["PYTHONUTF8"] = "1"
    return env


def build_options(root: Path, case_id: str, env: dict[str, str]) -> ClaudeAgentOptions:
    claude_exe = root / "runtime" / "claude" / "claude.exe"
    mcp_exe = root / "app" / "mcp" / "repair-mcp.exe"
    settings_path = root / "config" / "settings.json"
    prompt_path = root / "config" / "system-prompt.md"
    for required in (claude_exe, mcp_exe, settings_path, prompt_path):
        if not required.is_file():
            raise RuntimeError(f"缺少必要文件：{required.relative_to(root)}")

    (root / "state" / "claude").mkdir(parents=True, exist_ok=True)
    (root / "reports" / case_id).mkdir(parents=True, exist_ok=True)
    system_prompt = prompt_path.read_text(encoding="utf-8")
    mcp_servers: dict[str, Any] = {
        "repair": {
            "type": "stdio",
            "command": str(mcp_exe),
            "args": [],
            "env": {
                "REPAIR_ROOT": str(root),
                "REPAIR_CASE_ID": case_id,
                "PYTHONUTF8": "1",
            },
        }
    }
    return ClaudeAgentOptions(
        cli_path=str(claude_exe),
        cwd=str(root / "workspace"),
        env=env,
        settings=str(settings_path),
        system_prompt={"type": "preset", "append": system_prompt},
        mcp_servers=mcp_servers,
        strict_mcp_config=True,
        tools=["Skill"],
        setting_sources=[],
        extra_args={"bare": None, "restricted": None, "no-session-persistence": None},
        include_partial_messages=False,
    )


def format_tool_call(name: str, data: Any) -> str:
    label = TOOL_LABELS.get(name, name)
    params = data if isinstance(data, dict) else {}
    if name.endswith("collect"):
        detail = f"scope={params.get('scope', '?')}"
        if params.get("elevate"):
            detail += "（申请管理员只读采集）"
    elif name.endswith("read_evidence"):
        detail = f"evidence={params.get('evidence_id', '?')}，section={params.get('section', 'all')}"
    elif name.endswith("list_fixes"):
        detail = f"category={params.get('category')}" if params.get("category") else "全部"
    elif name.endswith("propose_fix"):
        detail = f"fix_id={params.get('fix_id', '?')}"
    elif name.endswith("get_fix_status"):
        detail = f"request_id={params.get('request_id', '?')}"
    elif name.endswith("save_report"):
        detail = f"{len(str(params.get('markdown', '')))} 字符"
    elif name == "Skill":
        detail = str(params.get("skill") or params.get("name") or "?")
    else:
        detail = json.dumps(params, ensure_ascii=False)[:200]
    return f"{label}（{detail}）"


def preview_result(content: Any, limit: int = 220) -> str:
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or item))
            else:
                parts.append(str(item))
        text = " ".join(parts)
    elif isinstance(content, dict):
        text = json.dumps(content, ensure_ascii=False)
    elif content is None:
        text = ""
    else:
        text = str(content)
    text = " ".join(text.split())
    if len(text) > limit:
        return text[:limit] + "…"
    return text


class AgentWorker(threading.Thread):
    """Owns the asyncio loop and one persistent ClaudeSDKClient session."""

    def __init__(self, options: ClaudeAgentOptions, emit: Callable[[str, dict[str, Any]], None]) -> None:
        super().__init__(daemon=True, name="repair-agent")
        self.options = options
        self._emit_cb = emit
        self.loop: asyncio.AbstractEventLoop | None = None
        self.client: ClaudeSDKClient | None = None
        self._ready = False
        self._stop_requested = False

    def _emit(self, kind: str, data: dict[str, Any] | None = None) -> None:
        self._emit_cb(kind, data or {})

    def run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.client = ClaudeSDKClient(options=self.options)
            self.loop.run_until_complete(self.client.connect())
            self._ready = True
            self._emit("ready")
            self.loop.run_forever()
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            self._emit("fatal", {"text": friendly_error(exc)})
        finally:
            try:
                if self.client is not None and self.loop is not None:
                    self.loop.run_until_complete(asyncio.wait_for(self.client.disconnect(), timeout=5))
            except Exception:
                pass
            try:
                if self.loop is not None:
                    self.loop.close()
            except Exception:
                pass

    def send(self, text: str) -> bool:
        if not self._ready or self.loop is None or not self.loop.is_running():
            return False
        self._stop_requested = False
        asyncio.run_coroutine_threadsafe(self._run_query(text), self.loop)
        return True

    def stop(self) -> bool:
        if not self._ready or self.loop is None or not self.loop.is_running() or self.client is None:
            return False
        self._stop_requested = True

        async def do_interrupt() -> None:
            try:
                await self.client.interrupt()  # type: ignore[union-attr]
            except Exception as exc:  # noqa: BLE001
                self._emit("error", {"text": "停止请求失败：" + friendly_error(exc)})

        asyncio.run_coroutine_threadsafe(do_interrupt(), self.loop)
        return True

    async def _run_query(self, text: str) -> None:
        self._emit("turn_started")
        saw_text = False
        try:
            assert self.client is not None
            await self.client.query(text)
            async for msg in self.client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for block in msg.content:
                        if isinstance(block, TextBlock):
                            if block.text.strip():
                                saw_text = True
                                self._emit("assistant_text", {"text": block.text})
                        elif isinstance(block, ToolUseBlock):
                            self._emit("tool_use", {"text": format_tool_call(block.name, block.input)})
                elif isinstance(msg, UserMessage):
                    if isinstance(msg.content, list):
                        for block in msg.content:
                            if isinstance(block, ToolResultBlock):
                                prefix = "工具返回错误：" if block.is_error else "工具返回："
                                self._emit(
                                    "tool_result",
                                    {"text": prefix + preview_result(block.content), "is_error": bool(block.is_error)},
                                )
                elif isinstance(msg, ResultMessage):
                    if msg.is_error:
                        if self._stop_requested:
                            self._emit("stopped")
                        else:
                            detail = ""
                            if msg.errors:
                                detail = "；".join(str(item) for item in list(msg.errors)[:2])[:300]
                            message = "本轮处理失败" + (f"：{detail}" if detail else f"（{msg.subtype}）")
                            self._emit("error", {"text": message})
                    else:
                        if not saw_text and msg.result:
                            self._emit("assistant_text", {"text": str(msg.result)})
                        cost = msg.total_cost_usd
                        self._emit(
                            "result_ok",
                            {"duration_ms": msg.duration_ms or 0, "cost_usd": cost if cost is not None else None},
                        )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            if not self._stop_requested:
                self._emit("error", {"text": friendly_error(exc)})
        finally:
            stopped = self._stop_requested
            self._stop_requested = False
            self._emit("turn_done", {"stopped": stopped})

    def shutdown(self) -> None:
        if self.loop is not None and self.loop.is_running():
            try:
                self.loop.call_soon_threadsafe(self.loop.stop)
            except Exception:
                pass


class RepairChatApp:
    def __init__(self, root_dir: Path, case_id: str | None = None, preauthorized: bool = False) -> None:
        import tkinter as tk
        from tkinter import scrolledtext, ttk

        self.tk = tk
        self.root_dir = root_dir
        self.preauthorized = bool(preauthorized and case_id)
        self.case_id: str | None = case_id if self.preauthorized else None
        self.case_dir: Path | None = (root_dir / "reports" / case_id) if self.case_id else None
        self.ready = False
        self.busy = False
        self.closing = False
        self.fatal = False
        self.worker: AgentWorker | None = None
        self.consent_given = self.preauthorized
        self.preflight_done = self.preauthorized
        self.startup_failed = False
        self._welcome_shown = False
        self._manifest_count = 0
        self.api_host = ""

        self.win = tk.Tk()
        self.win.title("电脑维修专家")
        self.win.geometry("1000x740")
        self.win.minsize(760, 520)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)
        icon_path = root_dir / "assets" / "repair.ico"
        if icon_path.is_file():
            try:
                self.win.iconbitmap(str(icon_path))
            except Exception:
                pass

        style = ttk.Style(self.win)
        try:
            if "vista" in style.theme_names():
                style.theme_use("vista")
        except Exception:
            pass

        body_font = ("Microsoft YaHei UI", 10)
        small_font = ("Microsoft YaHei UI", 9)

        top = ttk.Frame(self.win, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        title_box = ttk.Frame(top)
        title_box.pack(side="left", fill="x", expand=True)
        ttk.Label(title_box, text="电脑维修专家", font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
        ttk.Label(title_box, text="开发人：小李", font=small_font, foreground="#333333").pack(anchor="w")
        self.case_var = self.tk.StringVar(
            value=(f"案例 {self.case_id} · 只读排查自动执行，修复必须另开窗口确认"
                   if self.case_id else "只读排查自动执行，修复必须另开窗口确认")
        )
        ttk.Label(title_box, textvariable=self.case_var, font=small_font, foreground="#555555").pack(anchor="w")
        self.open_folder_btn = ttk.Button(
            top, text="打开案例文件夹", command=self._open_case_folder,
            state="normal" if self.case_id else "disabled",
        )
        self.open_folder_btn.pack(side="right", padx=(8, 0))

        chat_frame = ttk.Frame(self.win, padding=(12, 4, 12, 4))
        chat_frame.pack(fill="both", expand=True)
        self.chat = scrolledtext.ScrolledText(
            chat_frame, wrap="word", state="disabled", font=body_font, padx=12, pady=10,
            relief="solid", borderwidth=1, background="#ffffff",
        )
        self.chat.pack(fill="both", expand=True)
        self.chat.tag_configure("user", foreground="#0b5394", font=("Microsoft YaHei UI", 10, "bold"), spacing1=5)
        self.chat.tag_configure("assistant", foreground="#111111", font=body_font, spacing1=5)
        self.chat.tag_configure("tool", foreground="#666666", font=small_font, lmargin1=14, lmargin2=14)
        self.chat.tag_configure("tool_error", foreground="#b45309", font=small_font, lmargin1=14, lmargin2=14)
        self.chat.tag_configure("system", foreground="#6b7280", font=small_font, spacing1=4)
        self.chat.tag_configure("error", foreground="#b91c1c", font=("Microsoft YaHei UI", 10, "bold"), spacing1=5)

        self.input_area = ttk.Frame(self.win, padding=(12, 4, 12, 4))
        ttk.Label(self.input_area, text="描述你遇到的问题（Enter 发送，Shift+Enter 换行）：", font=small_font, foreground="#555555").pack(anchor="w")
        row = ttk.Frame(self.input_area)
        row.pack(fill="x", pady=(4, 0))
        self.input = tk.Text(row, height=3, wrap="word", font=body_font, padx=8, pady=6, relief="solid", borderwidth=1, state="disabled")
        self.input.pack(side="left", fill="x", expand=True)
        self.input.bind("<Return>", self._on_return)
        buttons = ttk.Frame(row)
        buttons.pack(side="right", padx=(8, 0), fill="y")
        self.send_btn = ttk.Button(buttons, text="发送", command=self._on_send, state="disabled")
        self.send_btn.pack(fill="x", pady=(0, 6), ipadx=18, ipady=4)
        self.stop_btn = ttk.Button(buttons, text="停止", command=self._on_stop, state="disabled")
        self.stop_btn.pack(fill="x", ipadx=18, ipady=4)

        self.consent_area = ttk.Frame(self.win, padding=(12, 6, 12, 6))
        ttk.Label(
            self.consent_area,
            text="请先阅读上方的使用前告知。检查通过后，点击右侧按钮表示已获得电脑使用者同意。",
            font=small_font, foreground="#555555",
        ).pack(side="left")
        consent_buttons = ttk.Frame(self.consent_area)
        consent_buttons.pack(side="right")
        self.consent_btn = ttk.Button(
            consent_buttons, text="同意并开始诊断", command=self._on_consent, state="disabled"
        )
        self.consent_btn.pack(side="left", padx=(0, 6), ipadx=12, ipady=5)
        ttk.Button(consent_buttons, text="退出", command=self._on_close).pack(side="left", ipadx=8, ipady=5)

        status_frame = ttk.Frame(self.win, padding=(12, 4, 12, 8))
        status_frame.pack(fill="x")
        self.status_var = self.tk.StringVar(value="正在准备…")
        self.status_label = ttk.Label(status_frame, textvariable=self.status_var, font=small_font, foreground="#555555")
        self.status_label.pack(side="left")
        self.hint_var = self.tk.StringVar(value="")
        ttk.Label(status_frame, textvariable=self.hint_var, font=small_font, foreground="#777777").pack(side="right")

        if self.preauthorized:
            self.input_area.pack(fill="x")
            self._append(
                "会话已打开。请描述你遇到的电脑问题，例如：“打印机打印不了，帮我看看。”\n"
                "Agent 会边检查边显示过程；处理过程中可随时点击“停止”，停止后可以继续输入新的问题。",
                "system",
            )
            self._welcome_shown = True
            self.win.after(150, self._start_worker)
        else:
            self.consent_area.pack(fill="x")
            self._set_status("正在校验 U 盘文件完整性…", "#0b5394")
            self.win.after(150, self._start_preflight)

    # -- UI helpers --------------------------------------------------------
    def _append(self, text: str, tag: str) -> None:
        self.chat.configure(state="normal")
        if self.chat.index("end-1c") != "1.0":
            self.chat.insert("end", "\n\n" if tag in ("user", "assistant", "error") else "\n")
        self.chat.insert("end", text, (tag,))
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _set_status(self, text: str, color: str = "#555555") -> None:
        self.status_var.set(text)
        try:
            self.status_label.configure(foreground=color)
        except Exception:
            pass

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        can_type = self.ready and not busy and not self.fatal
        self.send_btn.configure(state="normal" if can_type else "disabled")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self.input.configure(state="normal" if (not self.fatal) else "disabled")

    def _open_case_folder(self) -> None:
        try:
            target = self.case_dir if self.case_dir is not None else (self.root_dir / "reports")
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            self._append("无法打开案例文件夹：" + friendly_error(exc), "error")

    # -- preflight & consent (direct app entry) ----------------------------
    def _start_preflight(self) -> None:
        threading.Thread(target=self._preflight_worker, daemon=True, name="repair-preflight").start()

    def _preflight_worker(self) -> None:
        try:
            last_emit = [0.0]

            def progress(done: int, total: int) -> None:
                now = time.time()
                if done == total or now - last_emit[0] >= 0.2:
                    last_emit[0] = now
                    self._emit_from_worker(
                        "preflight_progress",
                        {"text": f"正在校验 U 盘文件完整性 {done}/{total}…"},
                    )

            count = verify_manifest(self.root_dir, progress)
            self._emit_from_worker(
                "preflight_progress",
                {"text": f"完整性校验通过（{count} 个文件），正在检查运行环境…"},
            )
            for rel in (
                "runtime/claude/claude.exe",
                "app/mcp/repair-mcp.exe",
                "config/settings.json",
                "config/system-prompt.md",
            ):
                if not (self.root_dir / rel).is_file():
                    raise RuntimeError(f"缺少必要文件：{rel}")
            base_env = prepare_env(self.root_dir, "pending-0000")
            self._emit_from_worker("preflight_progress", {"text": "正在检查模型服务连通性…"})
            host = check_service_connectivity(base_env)
            self._emit_from_worker("preflight_ok", {"count": count, "host": host})
        except Exception as exc:  # noqa: BLE001
            self._emit_from_worker("preflight_failed", {"text": friendly_error(exc)})

    def _consent_text(self, host: str) -> str:
        return (
            "【使用前告知】\n"
            "1. 本工具只读采集系统信息：系统版本、事件日志、磁盘/网络/设备/安全状态、进程名、启动项等。\n"
            "   不读取文件内容、聊天记录、浏览器数据、密码、剪贴板或 BitLocker 恢复密钥。\n"
            f"2. 采集结果会先脱敏，再发送给在线模型服务（{host}）用于分析，因此需要联网。\n"
            "3. Agent 不能运行命令或修改系统。任何修复都必须由你另开窗口运行“修复.cmd”并输入 CONFIRM，\n"
            "   可能需要管理员 UAC；在那之前系统不会发生改动。\n"
            "4. 报告和脱敏证据保存在 U 盘的 reports 目录；本次对话不保存到磁盘。\n"
            "   请确认已获得这台电脑使用者的同意，并知道数据会发送给上述模型服务。"
        )

    def _on_consent(self) -> None:
        if not self.preflight_done or self.consent_given or self.preauthorized:
            return
        self.consent_btn.configure(state="disabled")
        try:
            base_id = new_case_id()
            case_id = base_id
            suffix = 2
            while (self.root_dir / "reports" / case_id).exists():
                case_id = f"{base_id}-{suffix}"
                suffix += 1
            case_dir = self.root_dir / "reports" / case_id
            for sub in ("", "evidence", "pending-fixes", "fix-results", "tmp"):
                (case_dir / sub if sub else case_dir).mkdir(parents=True, exist_ok=True)
            consent = {
                "acknowledged": True,
                "acknowledged_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "notice_version": 1,
                "api_host": self.api_host,
                "tool": "电脑维修专家",
            }
            (case_dir / "consent.json").write_text(
                json.dumps(consent, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.case_id = case_id
            self.case_dir = case_dir
            self.consent_given = True
            self.case_var.set(f"案例 {case_id} · 只读排查自动执行，修复必须另开窗口确认")
            self.open_folder_btn.configure(state="normal")
            self.consent_area.pack_forget()
            self.input_area.pack(fill="x")
            self._append("已确认告知，正在连接会话…", "system")
            self._set_status("正在连接会话…", "#0b5394")
            self._start_worker()
        except Exception as exc:  # noqa: BLE001
            self.consent_btn.configure(state="normal")
            self._append("无法开始会话：" + friendly_error(exc), "error")
            self._set_status("启动失败", "#b91c1c")

    # -- worker lifecycle --------------------------------------------------
    def _start_worker(self) -> None:
        try:
            if not self.case_id:
                raise RuntimeError("尚未创建案例目录。")
            env = prepare_env(self.root_dir, self.case_id)
            options = build_options(self.root_dir, self.case_id, env)
            self.worker = AgentWorker(options, self._emit_from_worker)
            self.worker.start()
        except Exception as exc:  # noqa: BLE001
            self.fatal = True
            self._set_status("会话启动失败", "#b91c1c")
            self._append("会话启动失败：" + friendly_error(exc), "error")
            self._set_busy(False)

    def _emit_from_worker(self, kind: str, data: dict[str, Any]) -> None:
        if self.closing:
            return
        try:
            self.win.after(0, self._handle_event, kind, data)
        except Exception:
            pass

    def _handle_event(self, kind: str, data: dict[str, Any]) -> None:
        if self.closing:
            return
        if kind == "ready":
            self.ready = True
            if not self._welcome_shown:
                self._welcome_shown = True
                self._append(
                    "会话已打开。请描述你遇到的电脑问题，例如：“打印机打印不了，帮我看看。”\n"
                    "Agent 会边检查边显示过程；处理过程中可随时点击“停止”，停止后可以继续输入新的问题。",
                    "system",
                )
            self._set_status("就绪")
            self._set_busy(False)
            self.input.focus_set()
        elif kind == "preflight_progress":
            self._set_status(str(data.get("text", "")), "#0b5394")
        elif kind == "preflight_ok":
            self.preflight_done = True
            self._manifest_count = int(data.get("count", 0))
            self.api_host = str(data.get("host", ""))
            self._append(self._consent_text(self.api_host), "assistant")
            self.consent_btn.configure(state="normal")
            self._set_status("检查通过，请阅读告知后点击“同意并开始诊断”", "#0b5394")
        elif kind == "preflight_failed":
            self.startup_failed = True
            self._set_status("启动检查未通过", "#b91c1c")
            self._append("启动检查未通过：" + str(data.get("text", "未知错误")), "error")
            self.consent_btn.configure(state="disabled")
        elif kind == "fatal":
            self.fatal = True
            self.ready = False
            self._set_status("会话启动失败", "#b91c1c")
            self._append("会话启动失败：" + str(data.get("text", "未知错误")), "error")
            self._set_busy(False)
        elif kind == "turn_started":
            self._set_busy(True)
            self._set_status("正在处理…可随时点击“停止”", "#0b5394")
        elif kind == "assistant_text":
            text = str(data.get("text", "")).strip()
            if text:
                self._append("电脑维修专家：\n" + text, "assistant")
        elif kind == "tool_use":
            self._append("  ⚙ " + str(data.get("text", "")), "tool")
        elif kind == "tool_result":
            tag = "tool_error" if data.get("is_error") else "tool"
            self._append("    ↳ " + str(data.get("text", "")), tag)
        elif kind == "stopped":
            self._append("⏹ 已停止当前处理，会话保留，可以继续提问。", "system")
        elif kind == "error":
            self._append("⚠ " + str(data.get("text", "处理出错")), "error")
        elif kind == "result_ok":
            cost = data.get("cost_usd")
            if isinstance(cost, (int, float)) and cost > 0:
                self.hint_var.set(f"本轮约 ${cost:.4f}")
            else:
                self.hint_var.set("")
        elif kind == "turn_done":
            self._set_busy(False)
            self._set_status("就绪")
            if self.ready:
                self.input.focus_set()

    # -- user actions ------------------------------------------------------
    def _on_return(self, event: Any) -> str | None:
        if event.state & 0x0001:  # Shift+Enter inserts a newline
            return None
        self._on_send()
        return "break"

    def _on_send(self) -> None:
        if self.busy or not self.ready or self.fatal:
            return
        text = self.input.get("1.0", "end").strip()
        if not text:
            return
        if self.worker is None or not self.worker.send(text):
            self._append("会话尚未就绪，请稍候再试。", "system")
            return
        self.input.delete("1.0", "end")
        self._append("你：\n" + text, "user")
        self._set_busy(True)
        self._set_status("正在处理…可随时点击“停止”", "#0b5394")

    def _on_stop(self) -> None:
        if not self.busy or self.worker is None:
            return
        self.stop_btn.configure(state="disabled")
        self._set_status("正在停止…", "#b45309")
        if not self.worker.stop():
            self._append("当前没有可停止的任务。", "system")
            self._set_status("就绪")
            self._set_busy(False)

    def _on_close(self) -> None:
        self.closing = True
        if self.worker is not None:
            self.worker.shutdown()
        try:
            self.win.destroy()
        except Exception:
            pass

    def run(self) -> int:
        self.win.mainloop()
        return 0


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
        except Exception:
            pass


def main() -> int:
    enable_dpi_awareness()
    root_dir = find_root()
    raw_case = os.environ.get("REPAIR_CASE_ID", "").strip()
    valid_case = bool(CASE_ID_RE.match(raw_case))
    preauthorized = os.environ.get("REPAIR_PREAUTHORIZED") == "1" and valid_case
    app = RepairChatApp(root_dir, raw_case if preauthorized else None, preauthorized=preauthorized)
    return app.run()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        try:
            import tkinter as tk
            from tkinter import messagebox

            tmp = tk.Tk()
            tmp.withdraw()
            messagebox.showerror("电脑维修专家", "启动失败：" + friendly_error(exc))
            tmp.destroy()
        except Exception:
            pass
        raise SystemExit(1)