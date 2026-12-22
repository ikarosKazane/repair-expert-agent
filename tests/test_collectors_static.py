from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

from conftest import REPO_ROOT
from repair_mcp.service import RepairService

BANNED_VERB_RE = re.compile(
    r"(?im)(?<![\w-])(Set|Remove|Stop|Start|Restart|Clear|Disable|Enable|Rename|Move|Copy|"
    r"Format-(?!Time\b)|Initialize|Repair|Reset|Uninstall|Install|New-(?!Object\b))-[A-Za-z]+"
)
BANNED_OTHER_RE = re.compile(r"(?i)\b(Invoke-Expression|iex|Start-Process|Remove-Item|Set-ItemProperty|reg\s+add|schtasks)\b")


def test_all_powershell_scripts_have_utf8_bom():
    scripts = list((REPO_ROOT / "app").rglob("*.ps1")) + list((REPO_ROOT / "launcher").rglob("*.ps1"))
    assert scripts
    for script in scripts:
        assert script.read_bytes().startswith(b"\xef\xbb\xbf"), f"{script} is missing a UTF-8 BOM (Windows PowerShell 5.1 needs it)"


def test_collectors_contain_no_mutating_commands():
    collectors = sorted((REPO_ROOT / "app" / "collectors").glob("*.ps1"))
    assert len(collectors) >= 9
    offenders = []
    for script in collectors:
        text = script.read_text(encoding="utf-8-sig")
        for match in BANNED_VERB_RE.finditer(text):
            offenders.append((script.name, match.group(0)))
        for match in BANNED_OTHER_RE.finditer(text):
            offenders.append((script.name, match.group(0)))
    assert offenders == [], f"collectors must stay read-only: {offenders}"


def test_every_catalog_fix_script_exists_and_is_bom_encoded():
    catalog = json.loads((REPO_ROOT / "app" / "fixes" / "catalog.json").read_text(encoding="utf-8-sig"))
    fixes_dir = REPO_ROOT / "app" / "fixes"
    for entry in catalog["fixes"]:
        script = fixes_dir / entry["script"]
        assert script.is_file(), entry["id"]
        assert script.read_bytes().startswith(b"\xef\xbb\xbf"), entry["id"]
        text = script.read_text(encoding="utf-8-sig")
        assert "ValidateSet('Check', 'Apply')" in text, entry["id"]


def test_cmd_entrypoints_use_crlf():
    # cmd.exe misparses LF-only batch files (especially with UTF-8 output).
    for name in ("启动电脑维修专家.cmd", "修复.cmd"):
        data = (REPO_ROOT / name).read_bytes()
        assert b"\r\n" in data, f"{name} must use CRLF"
        assert b"\n" not in data.replace(b"\r\n", b""), f"{name} contains a bare LF"
        assert b"\r\r\n" not in data, f"{name} contains duplicated CR"


@pytest.mark.skipif(sys.platform != "win32", reason="collectors use Windows PowerShell")
def test_real_overview_collector_end_to_end(temp_root):
    service = RepairService(temp_root, "itest-0001")
    result = service.collect("overview")
    assert result["ok"] is True, result
    assert {"os", "hardware", "volumes"} <= set(result["sections"])
    assert result["elevated"] is False

    evidence_path = temp_root / "reports" / "itest-0001" / "evidence" / f"{result['evidence_id']}.json"
    text = evidence_path.read_text(encoding="utf-8")
    for key in ("USERNAME", "COMPUTERNAME", "USERPROFILE"):
        value = os.environ.get(key, "")
        if len(value) >= 5:
            assert value.lower() not in text.lower(), f"{key} leaked into evidence"

    tmp_files = list((temp_root / "reports" / "itest-0001" / "tmp").glob("collector-*"))
    assert tmp_files == [], "raw collector output must be deleted after sanitisation"