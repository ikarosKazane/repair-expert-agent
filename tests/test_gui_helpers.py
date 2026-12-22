from __future__ import annotations

import json
from pathlib import Path

import pytest

from repair_gui import (
    check_service_connectivity,
    format_tool_call,
    friendly_error,
    prepare_env,
    preview_result,
    verify_manifest,
)


def test_tool_call_labels_are_human_readable():
    assert format_tool_call("mcp__repair__collect", {"scope": "overview"}) == "只读采集（scope=overview）"
    assert "申请管理员" in format_tool_call("mcp__repair__collect", {"scope": "disk", "elevate": True})
    assert "flush-dns" in format_tool_call("mcp__repair__propose_fix", {"fix_id": "flush-dns"})
    assert "不会执行" in format_tool_call("mcp__repair__propose_fix", {"fix_id": "flush-dns"})
    assert format_tool_call("Skill", {"skill": "triage"}) == "加载技能（triage）"
    assert "mcp__other__thing" in format_tool_call("mcp__other__thing", {"a": 1})


def test_preview_result_flattens_and_truncates():
    assert preview_result("a\n b   c") == "a b c"
    assert preview_result([{"type": "text", "text": "hello"}, "world"]) == "hello world"
    long = preview_result("x" * 500, limit=20)
    assert long.endswith("…") and len(long) == 21
    assert friendly_error(ValueError("boom")) == "boom"
    assert len(friendly_error(RuntimeError("y" * 1000))) == 501


def test_prepare_env_applies_provider_and_credentials(tmp_path: Path, monkeypatch):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "provider.json").write_text(
        json.dumps(
            {
                "auth_env": "ANTHROPIC_AUTH_TOKEN",
                "env": {
                    "ANTHROPIC_BASE_URL": "https://example.test/apps/anthropic",
                    "ANTHROPIC_MODEL": "test-model",
                    "NOT_ALLOWED": "drop",
                    "ANTHROPIC_API_KEY": "must-not-be-read-from-provider",
                },
            }
        ),
        encoding="utf-8",
    )
    (cfg / "credentials.json").write_text(
        json.dumps({"auth_env": "ANTHROPIC_AUTH_TOKEN", "value": "test-secret-value"}), encoding="utf-8"
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-key-should-be-removed")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)

    env = prepare_env(tmp_path, "testcase-0001")

    assert env["ANTHROPIC_BASE_URL"] == "https://example.test/apps/anthropic"
    assert env["ANTHROPIC_MODEL"] == "test-model"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "test-secret-value"
    assert "ANTHROPIC_API_KEY" not in env
    assert "NOT_ALLOWED" not in env
    assert env["REPAIR_ROOT"] == str(tmp_path.resolve())
    assert env["REPAIR_CASE_ID"] == "testcase-0001"
    assert env["PYTHONUTF8"] == "1"


def test_prepare_env_requires_some_credential(tmp_path: Path, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="密钥"):
        prepare_env(tmp_path, "testcase-0001")


def test_new_case_id_uses_computer_name_and_time(monkeypatch):
    from repair_mcp.config import CASE_ID_RE, case_id_from_env, new_case_id

    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-9X8Y7Z")
    case_id = new_case_id()
    assert case_id.startswith("DESKTOP-9X8Y7Z_")
    assert CASE_ID_RE.match(case_id)
    monkeypatch.setenv("REPAIR_CASE_ID", case_id)
    assert case_id_from_env() == case_id  # case and underscore must be preserved

    monkeypatch.setenv("COMPUTERNAME", "My PC/01.office.local")
    safe_id = new_case_id()
    assert safe_id.startswith("My-PC-01_")
    assert " " not in safe_id and "." not in safe_id
    assert CASE_ID_RE.match(safe_id)

    # Old timestamp-random folder names remain recognisable.
    assert CASE_ID_RE.match("20261222-085007-9cc9")


def _write_manifest(root: Path) -> None:
    import hashlib

    lines = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name != "manifest.sha256":
            rel = p.relative_to(root).as_posix()
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {rel}")
    (root / "manifest.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_verify_manifest_accepts_valid_tree_and_detects_tampering(tmp_path: Path):
    for i in range(6):
        (tmp_path / f"file{i}.txt").write_text(f"content-{i}", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "nested.txt").write_text("nested", encoding="utf-8")
    _write_manifest(tmp_path)

    seen: list[tuple[int, int]] = []
    assert verify_manifest(tmp_path, lambda done, total: seen.append((done, total))) == 7
    assert seen[-1] == (7, 7)

    (tmp_path / "file3.txt").write_text("tampered", encoding="utf-8")
    with pytest.raises(RuntimeError, match="内容不一致"):
        verify_manifest(tmp_path)


def test_verify_manifest_rejects_missing_file_and_bad_manifest(tmp_path: Path):
    for i in range(6):
        (tmp_path / f"file{i}.txt").write_text("x", encoding="utf-8")
    _write_manifest(tmp_path)
    (tmp_path / "file1.txt").unlink()
    with pytest.raises(RuntimeError, match="缺失"):
        verify_manifest(tmp_path)

    (tmp_path / "manifest.sha256").write_text("not a manifest\n" * 6, encoding="utf-8")
    with pytest.raises(RuntimeError, match="格式损坏"):
        verify_manifest(tmp_path)

    (tmp_path / "manifest.sha256").write_text("abc  x\n" * 6, encoding="utf-8")
    with pytest.raises(RuntimeError, match="格式损坏"):
        verify_manifest(tmp_path)

    (tmp_path / "manifest.sha256").write_text(
        "\n".join(f"{'0' * 64}  ../outside-{i}.txt" for i in range(6)), encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="越界"):
        verify_manifest(tmp_path)


def test_connectivity_url_validation_and_local_socket(tmp_path: Path):
    with pytest.raises(RuntimeError, match="必须以"):
        check_service_connectivity({"ANTHROPIC_BASE_URL": "ftp://example.test"})

    import socket
    import threading

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def accept_one() -> None:
        try:
            conn, _ = server.accept()
            conn.close()
        except OSError:
            pass

    t = threading.Thread(target=accept_one, daemon=True)
    t.start()
    host = check_service_connectivity({"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}/apps/anthropic"}, timeout=2)
    assert host == "127.0.0.1"
    t.join(timeout=2)
    server.close()