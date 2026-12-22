from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path

SCOPES = (
    "overview",
    "stability",
    "disk",
    "network",
    "performance",
    "devices",
    "security",
    "power",
)

SCOPE_SCRIPTS = {
    "overview": "Get-SystemOverview.ps1",
    "stability": "Get-StabilityInfo.ps1",
    "disk": "Get-DiskInfo.ps1",
    "network": "Get-NetworkInfo.ps1",
    "performance": "Get-PerformanceInfo.ps1",
    "devices": "Get-DevicesInfo.ps1",
    "security": "Get-SecurityInfo.ps1",
    "power": "Get-PowerInfo.ps1",
}

# Scopes where an elevated re-run usually unlocks extra evidence.
ELEVATION_HINT_SCOPES = {"disk", "stability", "security", "power"}

# Case folder: "<computer-name>_<yyyyMMdd-HHmmss>", e.g. DESKTOP-ABC123_20261222-093015.
# Old timestamp-random names (lowercase letters, digits, hyphens) remain valid.
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,79}\Z")
EVIDENCE_ID_RE = re.compile(r"^[a-z]+-[0-9]{6}-[0-9a-f]{6}$")
REQUEST_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,80}$")


def computer_label() -> str:
    """Readable, filesystem-safe computer name for case folders."""
    import socket

    name = os.environ.get("COMPUTERNAME") or ""
    if not name:
        try:
            name = socket.gethostname()
        except OSError:
            name = ""
    name = name.split(".", 1)[0]
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-_")
    return name[:24] or "PC"


def new_case_id() -> str:
    return f"{computer_label()}_{datetime.now().strftime('%Y%m%d-%H%M%S')}"


def case_id_from_env() -> str:
    value = os.environ.get("REPAIR_CASE_ID", "").strip()
    if CASE_ID_RE.match(value):
        return value
    return new_case_id()


def find_root() -> Path:
    """Locate the USB root (or the repo root during development)."""
    env = os.environ.get("REPAIR_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if getattr(sys, "frozen", False):
        # <root>/app/mcp/repair-mcp.exe
        return Path(sys.executable).resolve().parents[2]
    # <root>/src/repair_mcp/config.py
    return Path(__file__).resolve().parents[2]