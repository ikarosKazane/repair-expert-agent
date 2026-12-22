"""Allowlist-based sanitisation of collector output and free text.

The collectors are written to avoid personal data in the first place. This
module is the second line of defence: unknown top-level sections are dropped,
sensitive keys are removed anywhere in the tree, and free text is scrubbed of
user paths, account names, host names, e-mail addresses, MAC addresses and
public IP addresses.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from typing import Any

SCOPE_ALLOWLIST: dict[str, set[str]] = {
    "overview": {"os", "hardware", "security_boot", "time", "volumes"},
    "stability": {"shutdowns", "bugchecks", "driver_errors", "app_crashes", "minidumps"},
    "disk": {"physical_disks", "volumes", "bitlocker"},
    "network": {
        "adapters",
        "ipv4_addresses",
        "default_gateways",
        "dns_servers",
        "proxy",
        "hosts_entries",
        "vpn_connections",
        "probes",
    },
    "performance": {
        "memory",
        "top_cpu",
        "top_memory",
        "startup",
        "key_services",
        "stopped_auto_services",
        "hotfixes",
        "pending_reboot",
        "uptime",
    },
    "devices": {
        "printers",
        "print_environment",
        "problem_devices",
        "sound_devices",
        "bluetooth_devices",
        "usb_host_controllers",
    },
    "security": {"defender", "threats", "firewall", "startup", "expiring_certificates"},
    "power": {"battery", "power_plan", "sleep_events", "last_wake"},
}

# PowerShell unrolls single-item arrays and turns empty arrays into objects when
# serialising. Normalise these sections so the agent always sees a list.
SCOPE_LIST_SECTIONS: dict[str, set[str]] = {
    "overview": {"volumes"},
    "stability": {"shutdowns", "bugchecks", "driver_errors", "app_crashes"},
    "disk": {"physical_disks", "volumes", "bitlocker"},
    "network": {
        "adapters",
        "ipv4_addresses",
        "default_gateways",
        "dns_servers",
        "hosts_entries",
        "vpn_connections",
    },
    "performance": {"top_memory", "startup", "key_services", "hotfixes"},
    "devices": {
        "printers",
        "problem_devices",
        "sound_devices",
        "bluetooth_devices",
        "usb_host_controllers",
    },
    "security": {"firewall", "startup", "expiring_certificates"},
    "power": {"sleep_events"},
}

MAX_STRING = 1200
MAX_LIST = 200
MAX_DEPTH = 10
MAX_NODES = 20000

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6_RE = re.compile(
    r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![0-9A-Fa-f:])"
)
_SECRET_RE = re.compile(
    r"(?i)\b(?:bearer|password|passwd|pwd|token|api[_-]?key|secret)\s*[:=]\s*\S+"
)
_USER_DIR_RE = re.compile(r"(?i)\b[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"'<>]+")
_UNC_USER_DIR_RE = re.compile(
    r"(?i)(\\\\[^\\/\s\"'<>]+)\\+((?:Users)|(?:home))\\+[^\\/\s\"'<>]+"
)
_PROFILE_ENV_RE = re.compile(r"%USERPROFILE%", re.IGNORECASE)

_BLOCKED_KEY_SUBSTRINGS = (
    "serial",
    "password",
    "passwd",
    "secret",
    "token",
    "credential",
    "recovery",
    "barcode",
    "productkey",
    "product_key",
    "instanceid",
    "pnpdeviceid",
    "uniqueid",
    "deviceid",
    "hardwareid",
)
_BLOCKED_KEYS = {
    "username",
    "user_name",
    "user",
    "hostname",
    "computer_name",
    "computername",
    "ssid",
    "mac",
    "mac_address",
    "macaddress",
    "email",
    "uuid",
}


def _is_blocked_key(key: str) -> bool:
    lowered = key.strip().lower().replace("-", "_")
    if lowered in _BLOCKED_KEYS:
        return True
    compact = lowered.replace("_", "")
    for part in _BLOCKED_KEY_SUBSTRINGS:
        if part in lowered or part in compact:
            return True
    return False


class Sanitizer:
    """Scrubs strings using identities from the current process environment."""

    def __init__(self, extra_literals: dict[str, str] | None = None) -> None:
        self._replacements: list[tuple[re.Pattern[str], str]] = []

        profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        if profile and len(profile) > 3:
            for variant in {profile, profile.replace("\\", "/")}:
                self._replacements.append(
                    (re.compile(re.escape(variant), re.IGNORECASE), "%USERPROFILE%")
                )

        username = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        if len(username) >= 2:
            self._replacements.append(
                (
                    re.compile(
                        r"(?<![A-Za-z0-9_])" + re.escape(username) + r"(?![A-Za-z0-9_])",
                        re.IGNORECASE,
                    ),
                    "%USER%",
                )
            )

        hostname = os.environ.get("COMPUTERNAME") or ""
        if not hostname:
            try:
                hostname = socket.gethostname()
            except OSError:
                hostname = ""
        if len(hostname) >= 3:
            self._replacements.append(
                (
                    re.compile(
                        r"(?<![A-Za-z0-9_-])" + re.escape(hostname) + r"(?![A-Za-z0-9_-])",
                        re.IGNORECASE,
                    ),
                    "%HOST%",
                )
            )

        for literal, placeholder in (extra_literals or {}).items():
            if literal:
                self._replacements.append(
                    (re.compile(re.escape(literal), re.IGNORECASE), placeholder)
                )

    # -- free text ---------------------------------------------------------
    def scrub_text(self, text: str, max_length: int | None = None) -> str:
        if not isinstance(text, str):
            text = str(text)
        text = text.replace("\x00", "")
        for pattern, replacement in self._replacements:
            text = pattern.sub(replacement, text)
        if _PROFILE_ENV_RE.search(text):
            # Already normalised; the user-directory pass must not eat the placeholder.
            pass
        text = _USER_DIR_RE.sub(r"%USERPROFILE%", text)
        text = _UNC_USER_DIR_RE.sub(r"\1\\\2\\%USER%", text)
        text = _EMAIL_RE.sub("[email]", text)
        text = _MAC_RE.sub("[mac]", text)
        text = _SECRET_RE.sub("[secret]", text)
        text = self._scrub_ips(text)
        # Strip control characters other than tab/newline.
        text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
        if max_length is not None and len(text) > max_length:
            text = text[:max_length] + "\n...[truncated]"
        return text

    @staticmethod
    def _scrub_ips(text: str) -> str:
        def replace(match: re.Match[str]) -> str:
            candidate = match.group(0)
            try:
                addr = ipaddress.ip_address(candidate)
            except ValueError:
                return candidate
            if addr.is_global:
                return "[public-ip]"
            return candidate

        return _IPV6_RE.sub(replace, _IPV4_RE.sub(replace, text))

    # -- structured data ---------------------------------------------------
    def sanitize(self, value: Any, *, key: str | None = None, _depth: int = 0, _state: dict[str, int] | None = None) -> Any:
        if _state is None:
            _state = {"nodes": 0}
        _state["nodes"] += 1
        if _state["nodes"] > MAX_NODES:
            return "[truncated:node-limit]"
        if _depth > MAX_DEPTH:
            return "[truncated:depth]"
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, str):
            return self.scrub_text(value, max_length=MAX_STRING)
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for raw_key, item in value.items():
                key_text = str(raw_key)
                if _is_blocked_key(key_text):
                    continue
                if _state["nodes"] > MAX_NODES:
                    result["_truncated"] = "node-limit"
                    break
                result[key_text] = self.sanitize(
                    item, key=key_text, _depth=_depth + 1, _state=_state
                )
            return result
        if isinstance(value, (list, tuple)):
            result_list = []
            for item in list(value)[:MAX_LIST]:
                if _state["nodes"] > MAX_NODES:
                    result_list.append("[truncated:node-limit]")
                    break
                result_list.append(self.sanitize(item, _depth=_depth + 1, _state=_state))
            if len(value) > MAX_LIST:
                result_list.append(f"[truncated:{len(value) - MAX_LIST}-more]")
            return result_list
        return self.scrub_text(str(value), max_length=MAX_STRING)

    def sanitize_evidence(self, scope: str, raw: dict[str, Any]) -> dict[str, Any]:
        """Return only allowlisted sections for ``scope`` plus safe metadata."""
        if scope not in SCOPE_ALLOWLIST:
            raise ValueError(f"unknown scope: {scope}")
        raw_data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        allowed = SCOPE_ALLOWLIST[scope]
        state = {"nodes": 0}
        data: dict[str, Any] = {}
        list_sections = SCOPE_LIST_SECTIONS.get(scope, set())
        for section, value in raw_data.items():
            if section not in allowed:
                continue
            if section in list_sections:
                if value is None or (isinstance(value, dict) and not value):
                    value = []
                elif not isinstance(value, list):
                    value = [value]
            data[section] = self.sanitize(value, _depth=1, _state=state)
        errors = self.sanitize(raw.get("errors") or [], _depth=1)
        if not isinstance(errors, list):
            errors = [errors]
        return {
            "scope": scope,
            "collected_at": self.scrub_text(str(raw.get("collected_at") or ""), 64),
            "elevated": bool(raw.get("elevated", False)),
            "data": data,
            "errors": errors[:20],
        }