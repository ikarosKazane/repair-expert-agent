from __future__ import annotations

from repair_mcp.sanitize import Sanitizer


def test_scrub_text_removes_identity_and_keeps_private_ips(monkeypatch):
    monkeypatch.setenv("USERNAME", "ZhangWei")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\ZhangWei")
    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-9X8Y7Z")
    san = Sanitizer()

    raw = (
        r"用户 C:\Users\ZhangWei\AppData\Roaming\app 出错；账户 ZhangWei；主机 DESKTOP-9X8Y7Z；"
        "邮箱 zhang.wei@example.com；MAC 00:1A:2B:3C:4D:5E；公网 8.8.8.8；内网 192.168.1.10；"
        "password=hunter2；另一路径 C:\\Users\\李雷\\Desktop"
    )
    cleaned = san.scrub_text(raw)

    for secret in ("ZhangWei", "DESKTOP-9X8Y7Z", "zhang.wei@example.com", "00:1A:2B:3C:4D:5E", "8.8.8.8", "hunter2", "李雷"):
        assert secret not in cleaned
    assert "%USERPROFILE%" in cleaned
    assert "%HOST%" in cleaned
    assert "192.168.1.10" in cleaned
    assert "[public-ip]" in cleaned
    assert "[email]" in cleaned
    assert "[mac]" in cleaned
    assert "[secret]" in cleaned


def test_structured_sanitize_drops_sensitive_keys_and_caps_lists():
    san = Sanitizer(extra_literals={"保密设备名": "[device]"})
    payload = {
        "serial_number": "ABC123",
        "Serial": "XYZ",
        "mac_address": "00:11:22:33:44:55",
        "username": "alice",
        "hostname": "PC-01",
        "product_key": "XXXXX",
        "RecoveryKey": "123456",
        "name": "保密设备名",
        "nested": {"instance_id": "PCI\\VEN_1234", "ok": "keep"},
        "items": list(range(250)),
    }
    cleaned = san.sanitize(payload)
    for blocked in ("serial_number", "Serial", "mac_address", "username", "hostname", "product_key", "RecoveryKey"):
        assert blocked not in cleaned
    assert "instance_id" not in cleaned["nested"]
    assert cleaned["nested"]["ok"] == "keep"
    assert cleaned["name"] == "[device]"
    assert cleaned["items"][-1].startswith("[truncated:")


def test_sanitize_evidence_applies_allowlist_and_normalises_lists():
    san = Sanitizer()
    raw = {
        "data": {
            "volumes": {"drive": "C:", "secret_token": "nope"},  # single object from PS
            "bitlocker": {},  # PS empty-array artefact
            "os": {"caption": "Windows 11", "evil_extra": "drop me"},
            "unknown_section": {"x": 1},
        },
        "errors": {"area": "bitlocker", "message": "拒绝访问"},
    }
    cleaned = san.sanitize_evidence("disk", raw)
    assert cleaned["data"]["volumes"] == [{"drive": "C:"}]
    assert cleaned["data"]["bitlocker"] == []
    # "os" is not in the disk allowlist and must be dropped like any unknown section.
    assert "os" not in cleaned["data"]
    assert "unknown_section" not in cleaned["data"]
    assert cleaned["errors"] == [{"area": "bitlocker", "message": "拒绝访问"}]


def test_public_ipv6_and_version_numbers_survive():
    san = Sanitizer()
    text = "版本 10.0.26300.10248，时间 21:43:18，本地 fe80::1，公网 2408:8207:1234::1"
    cleaned = san.scrub_text(text)
    assert "10.0.26300.10248" in cleaned
    assert "21:43:18" in cleaned


def test_unc_user_paths_are_scrubbed():
    san = Sanitizer()
    cleaned = san.scrub_text(r"\\fileserver\Users\bob\Desktop\a.doc 和 \\nas\home\alice\x")
    assert "bob" not in cleaned and "alice" not in cleaned
    assert r"\\fileserver\Users\%USER%" in cleaned
    assert r"\\nas\home\%USER%" in cleaned