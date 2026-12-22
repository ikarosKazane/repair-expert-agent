from __future__ import annotations

import json
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from .cases import MAX_REPORT_CHARS, CaseStore, utc_now
from .collectors import CollectorRunner
from .config import ELEVATION_HINT_SCOPES, REQUEST_ID_RE, SCOPES
from .fixes import FixCatalog, FixCatalogError
from .sanitize import Sanitizer

MAX_REASON_CHARS = 500
MIN_READ_LIMIT = 400
MAX_READ_LIMIT = 8000


class RepairService:
    """All behaviour the MCP layer can trigger. Deliberately has no execute-fix path."""

    def __init__(
        self,
        root: Path,
        case_id: str,
        *,
        runner: CollectorRunner | None = None,
        sanitizer: Sanitizer | None = None,
    ) -> None:
        self.root = root.resolve()
        self.store = CaseStore(self.root, case_id)
        self.case_id = self.store.case_id
        self.runner = runner or CollectorRunner(self.root)
        self.sanitizer = sanitizer or Sanitizer()
        self._catalog: FixCatalog | None = None

    # -- catalog -----------------------------------------------------------
    @property
    def catalog(self) -> FixCatalog:
        if self._catalog is None:
            self._catalog = FixCatalog(self.root)
        return self._catalog

    # -- diagnostics -------------------------------------------------------
    @staticmethod
    def _summarize(data: dict[str, Any]) -> dict[str, Any]:
        summary: dict[str, Any] = {}
        for section, value in data.items():
            if isinstance(value, list):
                entry: dict[str, Any] = {"type": "list", "count": len(value)}
                if value and isinstance(value[0], dict):
                    entry["item_keys"] = sorted(str(key) for key in value[0].keys())[:15]
                summary[section] = entry
            elif isinstance(value, dict):
                compact: dict[str, Any] = {}
                for key, item in value.items():
                    if isinstance(item, (str, int, float, bool)) or item is None:
                        compact[key] = item if not isinstance(item, str) else item[:300]
                    elif isinstance(item, list):
                        compact[key] = f"[{len(item)} items]"
                    elif isinstance(item, dict):
                        compact[key] = f"{{{len(item)} fields}}"
                summary[section] = compact
            else:
                summary[section] = value
        return summary

    def collect(self, scope: str, elevate: bool = False) -> dict[str, Any]:
        scope = str(scope).strip().lower()
        if scope not in SCOPES:
            raise ValueError(f"unknown scope: {scope!r}")
        outcome = self.runner.run(
            scope,
            elevate=bool(elevate),
            tmp_dir=self.store.tmp_dir,
        )
        if not outcome.get("ok"):
            error_text = self.sanitizer.scrub_text(str(outcome.get("error") or "采集失败"), 400)
            self.store.log(
                "collect_failed",
                scope=scope,
                elevate=bool(elevate),
                elevation_cancelled=bool(outcome.get("elevation_cancelled")),
                returncode=outcome.get("returncode"),
            )
            return {
                "ok": False,
                "case_id": self.case_id,
                "scope": scope,
                "error": error_text,
                "elevation_cancelled": bool(outcome.get("elevation_cancelled")),
            }

        raw = outcome["raw"]
        sanitized = self.sanitizer.sanitize_evidence(scope, raw)
        evidence_id = (
            f"{scope}-{datetime.now().strftime('%H%M%S')}-{secrets.token_hex(3)}"
        )
        payload = {
            "evidence_id": evidence_id,
            "case_id": self.case_id,
            **sanitized,
        }
        try:
            self.store.save_evidence(evidence_id, payload)
        except ValueError as exc:
            return {
                "ok": False,
                "case_id": self.case_id,
                "scope": scope,
                "error": self.sanitizer.scrub_text(str(exc), 300),
            }

        self.store.log("collect", scope=scope, evidence_id=evidence_id, elevated=sanitized["elevated"])
        elevation_hint = bool(
            scope in ELEVATION_HINT_SCOPES and not elevate and not sanitized["elevated"]
        )
        sections = sorted(sanitized["data"].keys())
        return {
            "ok": True,
            "case_id": self.case_id,
            "evidence_id": evidence_id,
            "scope": scope,
            "elevated": sanitized["elevated"],
            "summary": self._summarize(sanitized["data"]),
            "sections": sections,
            "errors": sanitized["errors"],
            "elevation_hint": elevation_hint,
            "next_step": (
                f"用 read_evidence(evidence_id='{evidence_id}', section=...) 读取完整脱敏证据；"
                "可用 section：" + ", ".join(sections + ["errors"]) + "。"
            ),
        }

    def read_evidence(
        self,
        evidence_id: str,
        section: str = "all",
        offset: int = 0,
        limit: int = 6000,
    ) -> dict[str, Any]:
        evidence = self.store.load_evidence(str(evidence_id).strip())
        data = evidence.get("data") if isinstance(evidence.get("data"), dict) else {}
        if section != "all" and section != "errors" and section not in data:
            raise ValueError(
                "unknown section; available: " + ", ".join(sorted(data.keys()) + ["errors"])
            )
        if not isinstance(offset, int) or offset < 0 or offset > 1_000_000:
            raise ValueError("offset out of range")
        if not isinstance(limit, int):
            raise ValueError("limit must be an integer")
        limit = max(MIN_READ_LIMIT, min(MAX_READ_LIMIT, limit))

        if section == "all":
            selected: Any = {"scope": evidence.get("scope"), "data": data, "errors": evidence.get("errors", [])}
        elif section == "errors":
            selected = evidence.get("errors", [])
        else:
            selected = data[section]
        text = json.dumps(selected, ensure_ascii=False, indent=2, default=str)
        total = len(text)
        chunk = text[offset : offset + limit]
        next_offset = offset + len(chunk)
        if next_offset >= total:
            next_offset_value: int | None = None
        else:
            next_offset_value = next_offset
        return {
            "evidence_id": evidence_id,
            "section": section,
            "text": chunk,
            "offset": offset,
            "total_chars": total,
            "next_offset": next_offset_value,
        }

    # -- fixes (proposal only) ---------------------------------------------
    def list_fixes(self, category: str | None = None) -> dict[str, Any]:
        try:
            category_value = str(category).strip().lower() if category else None
            fixes = self.catalog.list(category_value)
            categories = self.catalog.categories()
        except FixCatalogError as exc:
            raise ValueError(str(exc)) from exc
        return {
            "ok": True,
            "categories": categories,
            "fixes": fixes,
            "note": "每个修复都必须由使用者运行 修复.cmd 并输入 CONFIRM 后才会执行；本工具不会改动系统。",
        }

    def propose_fix(self, fix_id: str, reason: str) -> dict[str, Any]:
        fix_id = str(fix_id).strip().lower()
        try:
            entry = self.catalog.get(fix_id)
        except FixCatalogError as exc:
            raise ValueError(str(exc)) from exc
        if entry is None:
            raise ValueError("unknown fix id")
        clean_reason = self.sanitizer.scrub_text(str(reason), MAX_REASON_CHARS).strip()
        if len(clean_reason) < 2:
            raise ValueError("reason must describe the evidence for this fix")

        request_id = ""
        for _ in range(5):
            candidate = f"{fix_id}-{secrets.token_hex(3)}"
            if self.store.read_pending(candidate) is None:
                request_id = candidate
                break
        if not request_id:
            raise RuntimeError("could not allocate a request id")

        public = self.catalog.public(entry)
        request = {
            "request_id": request_id,
            "case_id": self.case_id,
            "fix_id": fix_id,
            "reason": clean_reason,
            "created_at": utc_now(),
            "catalog_version": self.catalog.version,
            "status": "pending",
        }
        self.store.write_pending(request_id, request)
        self.store.log("propose_fix", request_id=request_id, fix_id=fix_id)
        return {
            "ok": True,
            "case_id": self.case_id,
            "request_id": request_id,
            "fix": public,
            "command": f"修复.cmd {request_id}",
            "how_to_confirm": (
                "请使用者打开 U 盘里的「电脑维修专家」文件夹（也就是 启动电脑维修专家.cmd 所在文件夹），"
                "在那里运行上面这条命令，核对改动内容后手动输入 CONFIRM。"
                "Agent 无法执行它；在你确认之前系统不会发生任何改动。"
            ),
        }

    def get_fix_status(self, request_id: str) -> dict[str, Any]:
        request_id = str(request_id).strip().lower()
        if not REQUEST_ID_RE.match(request_id):
            raise ValueError("invalid request id")
        pending = self.store.read_pending(request_id)
        result = self.store.read_fix_result(request_id)
        if pending is None and result is None:
            return {"found": False, "request_id": request_id}
        status = "pending"
        if result is not None:
            result = self.sanitizer.sanitize(result)
            status = str(result.get("status") or "unknown")
        return {
            "found": True,
            "request_id": request_id,
            "status": status,
            "fix_id": (pending or {}).get("fix_id") or (result or {}).get("fix_id"),
            "created_at": (pending or {}).get("created_at"),
            "result": result or None,
        }

    # -- report ------------------------------------------------------------
    def save_report(self, markdown: str) -> dict[str, Any]:
        if not isinstance(markdown, str) or not markdown.strip():
            raise ValueError("report is empty")
        if len(markdown) > MAX_REPORT_CHARS:
            raise ValueError("report is too long")
        scrubbed = self.sanitizer.scrub_text(markdown)
        if len(scrubbed) > MAX_REPORT_CHARS:
            scrubbed = scrubbed[:MAX_REPORT_CHARS]
        path = self.store.save_report(scrubbed)
        self.store.log("save_report", chars=len(scrubbed))
        return {
            "ok": True,
            "case_id": self.case_id,
            "path": f"reports/{self.case_id}/report.md",
            "chars": len(scrubbed),
            "note": "报告已脱敏并保存到 U 盘；它是当前版本，再次保存会覆盖。",
        }