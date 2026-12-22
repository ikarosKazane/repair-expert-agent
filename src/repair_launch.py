"""Root-level app launcher (built as 电脑维修专家.exe).

Starts the windowed chat app with a fresh case. All integrity, network and
consent checks happen inside the app window, so no console window appears.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def show_error(message: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        tmp = tk.Tk()
        tmp.withdraw()
        messagebox.showerror("电脑维修专家", message)
        tmp.destroy()
    except Exception:
        pass


def main() -> int:
    root = app_root()
    gui = root / "app" / "gui" / "repair-gui.exe"
    if not gui.is_file():
        show_error("找不到会话程序 app\\gui\\repair-gui.exe，请重新复制完整的「电脑维修专家」文件夹。")
        return 1
    env = dict(os.environ)
    env["REPAIR_ROOT"] = str(root)
    env.pop("REPAIR_CASE_ID", None)
    env.pop("REPAIR_PREAUTHORIZED", None)
    try:
        subprocess.Popen(
            [str(gui)],
            cwd=str(root / "workspace"),
            env=env,
            close_fds=True,
        )
    except OSError as exc:
        show_error("启动会话程序失败：" + str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())