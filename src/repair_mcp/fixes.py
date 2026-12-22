from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FIX_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
ALLOWED_RISKS = {"low", "medium", "high"}


class FixCatalogError(RuntimeError):
    pass


class FixCatalog:
    """The single source of truth for changes the fix runner may execute."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.fixes_dir = self.root / "app" / "fixes"
        self.catalog_path = self.fixes_dir / "catalog.json"
        self._entries: dict[str, dict[str, Any]] = {}
        self.version: int = 0
        self._load()

    def _load(self) -> None:
        if not self.catalog_path.is_file():
            raise FixCatalogError("fix catalog is missing")
        try:
            payload = json.loads(self.catalog_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FixCatalogError(f"fix catalog is unreadable: {type(exc).__name__}") from exc
        entries = payload.get("fixes") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            raise FixCatalogError("fix catalog has no fixes list")
        self.version = int(payload.get("version", 0))
        for entry in entries:
            self._validate(entry)
            fix_id = entry["id"]
            if fix_id in self._entries:
                raise FixCatalogError(f"duplicate fix id: {fix_id}")
            self._entries[fix_id] = entry

    def _validate(self, entry: Any) -> None:
        if not isinstance(entry, dict):
            raise FixCatalogError("catalog entry is not an object")
        required_strings = (
            "id",
            "title",
            "category",
            "risk",
            "description",
            "interrupts",
            "rollback",
            "script",
        )
        for field in required_strings:
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise FixCatalogError(f"catalog entry missing field: {field}")
        if not FIX_ID_RE.match(entry["id"]):
            raise FixCatalogError("invalid fix id")
        if entry["risk"] not in ALLOWED_RISKS:
            raise FixCatalogError(f"invalid risk for {entry['id']}")
        for field in ("requires_admin", "requires_restart", "create_restore_point"):
            if field in entry and not isinstance(entry[field], bool):
                raise FixCatalogError(f"{field} must be boolean for {entry['id']}")
        for field in ("changes",):
            if not isinstance(entry.get(field), list) or not all(
                isinstance(item, str) and item.strip() for item in entry[field]
            ):
                raise FixCatalogError(f"{field} must be a non-empty list of strings for {entry['id']}")
        script_name = entry["script"]
        if Path(script_name).name != script_name or not script_name.endswith(".ps1"):
            raise FixCatalogError("fix script must be a plain .ps1 filename")
        script_path = (self.fixes_dir / script_name).resolve()
        if script_path.parent != self.fixes_dir.resolve():
            raise FixCatalogError("fix script escaped fixes directory")
        if not script_path.is_file():
            raise FixCatalogError(f"fix script missing for {entry['id']}")

    def get(self, fix_id: str) -> dict[str, Any] | None:
        return self._entries.get(fix_id)

    def script_path(self, entry: dict[str, Any]) -> Path:
        return (self.fixes_dir / entry["script"]).resolve()

    def public(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": entry["id"],
            "title": entry["title"],
            "category": entry["category"],
            "risk": entry["risk"],
            "requires_admin": bool(entry.get("requires_admin", False)),
            "requires_restart": bool(entry.get("requires_restart", False)),
            "estimated_seconds": int(entry.get("estimated_seconds", 0)),
            "description": entry["description"],
            "changes": list(entry["changes"]),
            "interrupts": entry["interrupts"],
            "rollback": entry["rollback"],
        }

    def list(self, category: str | None = None) -> list[dict[str, Any]]:
        items = list(self._entries.values())
        if category:
            items = [item for item in items if item["category"] == category]
        return [self.public(item) for item in items]

    def categories(self) -> list[str]:
        return sorted({item["category"] for item in self._entries.values()})