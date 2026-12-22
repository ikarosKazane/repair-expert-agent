#!/usr/bin/env python3
"""Assemble a ready-to-copy USB folder for 电脑维修专家.

Usage:
    python tools/build_usb.py                # build dist/RepairExpert
    python tools/build_usb.py --skip-runtime # do not copy claude.exe (dev only)

The Claude Code binary is copied from this machine's official install at build
time and is intentionally excluded from version control. It is not
redistributed by this repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "dist" / "RepairExpert"
APP_ICON = REPO_ROOT / "assets" / "repair.ico"

LOCAL_PROVIDER_KEYS = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL_NAME",
    "ANTHROPIC_DEFAULT_OPUS_MODEL_NAME",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL_NAME",
    "ANTHROPIC_DEFAULT_FABLE_MODEL_NAME",
)
_SECRETISH = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.IGNORECASE)


def copy_credentials(out: Path) -> bool:
    """Copy the pre-written key file if the developer created one locally.

    The target file is excluded from the manifest and from version control so
    the user can remove or rotate it without rebuilding.
    """
    src = REPO_ROOT / ".secrets" / "credentials.json"
    if not src.is_file():
        return False
    try:
        raw = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        print("Warning: .secrets/credentials.json is not valid JSON; skipping pre-written key")
        return False
    if (
        not isinstance(raw, dict)
        or raw.get("auth_env") not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
        or not isinstance(raw.get("value"), str)
        or not raw["value"].strip()
    ):
        print("Warning: .secrets/credentials.json has an invalid structure; skipping pre-written key")
        return False
    shutil.copy2(src, out / "config" / "credentials.json")
    print("Copied pre-written credentials file (value not shown)")
    return True


def write_local_provider(out: Path) -> bool:
    """Write config/provider.json from non-secret local endpoint settings.

    Only allowlisted endpoint/model keys are copied; anything that looks like a
    credential (by name or by matching a local secret value) is never written.
    The file is excluded from the manifest so the user can edit it later.
    """
    settings_env: dict[str, str] = {}
    settings_path = Path.home() / ".claude" / "settings.json"
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("env"), dict):
            settings_env = {str(k): str(v) for k, v in raw["env"].items() if isinstance(v, str)}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        settings_env = {}

    values: dict[str, str] = {}
    for key in LOCAL_PROVIDER_KEYS:
        if _SECRETISH.search(key):
            continue
        value = os.environ.get(key)
        if not value:
            value = settings_env.get(key)
        if isinstance(value, str) and value.strip():
            values[key] = value.strip()
    if not values:
        return False

    secrets = [
        value
        for source in (os.environ, settings_env)
        for key, value in source.items()
        if _SECRETISH.search(str(key)) and isinstance(value, str) and len(value) >= 8
    ]
    values = {key: value for key, value in values.items() if not any(secret in value for secret in secrets)}

    has_token = bool(os.environ.get("ANTHROPIC_AUTH_TOKEN") or settings_env.get("ANTHROPIC_AUTH_TOKEN"))
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or settings_env.get("ANTHROPIC_API_KEY"))
    auth_env = "ANTHROPIC_AUTH_TOKEN" if (has_token and not has_key) else "ANTHROPIC_API_KEY"

    provider = {"auth_env": auth_env, "env": values}
    (out / "config" / "provider.json").write_text(
        json.dumps(provider, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote config/provider.json using local non-secret settings: {', '.join(sorted(values))}")
    return True


def _copy_filtered(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    shutil.copytree(
        src,
        dst,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )


def _ensure_bom(path: Path) -> None:
    data = path.read_bytes()
    if not data.startswith(b"\xef\xbb\xbf"):
        path.write_bytes(b"\xef\xbb\xbf" + data)


def _ensure_crlf(path: Path) -> None:
    """cmd.exe misparses LF-only batch files, especially with UTF-8 text."""
    data = path.read_bytes()
    normalized = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if normalized != data:
        path.write_bytes(normalized)


def _prepare_out(out: Path) -> None:
    """Refuse dangerous output paths before deleting anything."""
    if out == out.parent:
        raise SystemExit(f"refusing to use a drive or filesystem root as output: {out}")
    if out == REPO_ROOT or REPO_ROOT.is_relative_to(out):
        raise SystemExit(f"refusing to use an output directory that contains the repo: {out}")
    if out.exists():
        if not out.is_dir():
            raise SystemExit(f"output path exists and is not a directory: {out}")
        if any(out.iterdir()):
            looks_like_build = (
                (out / "manifest.sha256").is_file()
                and (out / "launcher" / "Start-Repair.ps1").is_file()
                and (out / "app" / "collectors" / "_Common.ps1").is_file()
            )
            if not looks_like_build:
                raise SystemExit(
                    "refusing to delete a non-empty directory that does not look like a previous "
                    f"RepairExpert build: {out}"
                )
        shutil.rmtree(out)
    out.mkdir(parents=True)


def find_claude_exe(explicit: str | None) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(
            Path(appdata) / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        )
    candidates.append(Path.home() / ".local" / "bin" / "claude.exe")
    candidates.append(Path.home() / ".claude" / "local" / "claude.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def build_mcp(out: Path) -> None:
    src = REPO_ROOT / "src"
    with tempfile.TemporaryDirectory(prefix="repair-mcp-build-") as tmp:
        tmp_path = Path(tmp)
        dist_dir = tmp_path / "dist"
        build_dir = tmp_path / "build"
        spec_dir = tmp_path / "spec"
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--noupx",
            "--onedir",
            "--console",
            "--name",
            "repair-mcp",
            "--distpath",
            str(dist_dir),
            "--workpath",
            str(build_dir),
            "--specpath",
            str(spec_dir),
            "--paths",
            str(src),
            "--collect-submodules",
            "mcp",
            str(src / "repair_mcp_entry.py"),
        ]
        print("Building MCP server:", " ".join(command))
        subprocess.run(command, check=True, cwd=str(REPO_ROOT))
        built = dist_dir / "repair-mcp"
        if not (built / "repair-mcp.exe").is_file():
            raise SystemExit("PyInstaller did not produce repair-mcp.exe")
        target = out / "app" / "mcp"
        target.mkdir(parents=True, exist_ok=True)
        _copy_filtered(built, target)


def build_gui(out: Path) -> None:
    src = REPO_ROOT / "src"
    with tempfile.TemporaryDirectory(prefix="repair-gui-build-") as tmp:
        tmp_path = Path(tmp)
        dist_dir = tmp_path / "dist"
        build_dir = tmp_path / "build"
        spec_dir = tmp_path / "spec"
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--noupx",
            "--onedir",
            "--windowed",
            "--name",
            "repair-gui",
            "--distpath",
            str(dist_dir),
            "--workpath",
            str(build_dir),
            "--specpath",
            str(spec_dir),
            "--paths",
            str(src),
            "--collect-submodules",
            "claude_agent_sdk",
            "--exclude-module",
            "claude_agent_sdk.testing",
        ]
        if APP_ICON.is_file():
            command += ["--icon", str(APP_ICON)]
        command.append(str(src / "repair_gui.py"))
        print("Building GUI:", " ".join(command))
        subprocess.run(command, check=True, cwd=str(REPO_ROOT))
        built = dist_dir / "repair-gui"
        if not (built / "repair-gui.exe").is_file():
            raise SystemExit("PyInstaller did not produce repair-gui.exe")
        target = out / "app" / "gui"
        target.mkdir(parents=True, exist_ok=True)
        _copy_filtered(built, target)


def build_root_launcher(out: Path) -> None:
    """Build the tiny windowed entry point copied to the USB root as 电脑维修专家.exe."""
    src = REPO_ROOT / "src"
    with tempfile.TemporaryDirectory(prefix="repair-launch-build-") as tmp:
        tmp_path = Path(tmp)
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--noupx",
            "--onefile",
            "--windowed",
            "--name",
            "repair-launch",
            "--distpath",
            str(tmp_path / "dist"),
            "--workpath",
            str(tmp_path / "build"),
            "--specpath",
            str(tmp_path / "spec"),
        ]
        if APP_ICON.is_file():
            command += ["--icon", str(APP_ICON)]
        command.append(str(src / "repair_launch.py"))
        print("Building root launcher:", " ".join(command))
        subprocess.run(command, check=True, cwd=str(REPO_ROOT))
        built = tmp_path / "dist" / "repair-launch.exe"
        if not built.is_file():
            raise SystemExit("PyInstaller did not produce the root launcher exe")
        shutil.copy2(built, out / "电脑维修专家.exe")


def generate_manifest(out: Path) -> tuple[int, int]:
    excluded_top = {"state", "reports"}
    lines: list[str] = []
    total_bytes = 0
    for path in sorted(out.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(out)
        if rel.parts and rel.parts[0] in excluded_top:
            continue
        if rel.as_posix() == "manifest.sha256":
            continue
        if rel.as_posix() in {"config/provider.json", "config/credentials.json"}:
            continue
        if any(part in {"__pycache__", ".pytest_cache"} for part in rel.parts):
            continue
        if path.suffix.lower() in {".tmp", ".pyc"}:
            continue
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        total_bytes += path.stat().st_size
        lines.append(f"{digest.hexdigest()}  {rel.as_posix()}")
    (out / "manifest.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(lines), total_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output directory")
    parser.add_argument("--claude-exe", default=None, help="path to a local claude.exe")
    parser.add_argument("--skip-runtime", action="store_true", help="do not copy claude.exe (dev only)")
    parser.add_argument(
        "--no-local-provider",
        action="store_true",
        help="do not generate config/provider.json from local non-secret endpoint/model settings",
    )
    args = parser.parse_args()

    out = Path(args.out).expanduser().resolve()
    _prepare_out(out)

    # Static application files.
    for name in ("collectors", "helpers", "fixes", "fix-runner"):
        _copy_filtered(REPO_ROOT / "app" / name, out / "app" / name)
    _copy_filtered(REPO_ROOT / "launcher", out / "launcher")
    _copy_filtered(REPO_ROOT / "workspace" / ".claude" / "skills", out / "workspace" / ".claude" / "skills")
    out_config = out / "config"
    out_config.mkdir(parents=True, exist_ok=True)
    for name in ("settings.json", "system-prompt.md", "mcp.template.json", "provider.example.json"):
        shutil.copy2(REPO_ROOT / "config" / name, out_config / name)
    # A project-level provider.json (non-secret) wins over auto-detection.
    project_provider = REPO_ROOT / "config" / "provider.json"
    if project_provider.is_file():
        shutil.copy2(project_provider, out_config / "provider.json")
        print("Copied config/provider.json from project")
    elif not args.no_local_provider:
        write_local_provider(out)
    copy_credentials(out)
    for name in ("启动电脑维修专家.cmd", "修复.cmd", "使用说明.txt"):
        source = REPO_ROOT / name
        if not source.is_file():
            raise SystemExit(f"missing required file: {name}")
        shutil.copy2(source, out / name)
    _copy_filtered(REPO_ROOT / "docs", out / "docs")
    if (REPO_ROOT / "assets").is_dir():
        _copy_filtered(REPO_ROOT / "assets", out / "assets")
    if (REPO_ROOT / "README.md").is_file():
        shutil.copy2(REPO_ROOT / "README.md", out / "README.md")

    # MCP server.
    mcp_exe = out / "app" / "mcp" / "repair-mcp.exe"
    build_mcp(out)
    if not mcp_exe.is_file():
        raise SystemExit("repair-mcp.exe is missing from the output")

    # Desktop chat window (Claude Agent SDK front-end with Stop button).
    gui_exe = out / "app" / "gui" / "repair-gui.exe"
    build_gui(out)
    if not gui_exe.is_file():
        raise SystemExit("repair-gui.exe is missing from the output")

    # Double-clickable app entry at the USB root (no console window).
    build_root_launcher(out)
    if not (out / "电脑维修专家.exe").is_file():
        raise SystemExit("电脑维修专家.exe is missing from the output")

    # Claude Code runtime (copied from this machine; not part of the repo).
    runtime_target = out / "runtime" / "claude" / "claude.exe"
    if not args.skip_runtime:
        claude_exe = find_claude_exe(args.claude_exe)
        if claude_exe is None:
            raise SystemExit(
                "claude.exe not found. Pass --claude-exe <path> or use --skip-runtime for a dev build."
            )
        runtime_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(claude_exe, runtime_target)
        print(f"Copied Claude Code runtime: {claude_exe} -> {runtime_target}")

    # PowerShell 5.1 requires a UTF-8 BOM for scripts containing Chinese text.
    for script in list((out / "app").rglob("*.ps1")) + list((out / "launcher").rglob("*.ps1")):
        _ensure_bom(script)
    for batch in out.rglob("*.cmd"):
        _ensure_crlf(batch)

    (out / "state").mkdir(exist_ok=True)
    (out / "reports").mkdir(exist_ok=True)

    count, total_bytes = generate_manifest(out)
    print()
    print(f"USB folder ready: {out}")
    print(f"Manifest entries: {count}; total size: {total_bytes / (1024 * 1024):.1f} MiB (excl. reports/state)")
    print("Next: copy the whole folder to the USB drive, then double-click 启动电脑维修专家.cmd")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())