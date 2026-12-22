from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import CASE_ID_RE, EVIDENCE_ID_RE, REQUEST_ID_RE

MAX_EVIDENCE_BYTES = 4 * 1024 * 1024
MAX_REPORT_CHARS = 200_000


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _inside(path: Path, directory: Path) -> Path:
    resolved = path.resolve()
    directory_resolved = directory.resolve()
    if resolved.parent != directory_resolved:
        raise ValueError("path escapes case directory")
    return resolved


class CaseStore:
    """Files for one diagnostic case, all under <root>/reports/<case-id>/."""

    def __init__(self, root: Path, case_id: str) -> None:
        if not CASE_ID_RE.match(case_id):
            raise ValueError("invalid case id")
        self.root = root.resolve()
        self.case_id = case_id
        self.case_dir = self.root / "reports" / case_id
        self.evidence_dir = self.case_dir / "evidence"
        self.pending_dir = self.case_dir / "pending-fixes"
        self.results_dir = self.case_dir / "fix-results"
        self.tmp_dir = self.case_dir / "tmp"
        for directory in (
            self.case_dir,
            self.evidence_dir,
            self.pending_dir,
            self.results_dir,
            self.tmp_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _atomic_write_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
            os.replace(tmp_name, path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def log(self, event: str, **fields: Any) -> None:
        record = {"at": utc_now(), "case_id": self.case_id, "event": event}
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False, default=str)
        with (self.case_dir / "actions.log").open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")

    # -- evidence ----------------------------------------------------------
    def save_evidence(self, evidence_id: str, payload: dict[str, Any]) -> Path:
        if not EVIDENCE_ID_RE.match(evidence_id):
            raise ValueError("invalid evidence id")
        path = _inside(self.evidence_dir / f"{evidence_id}.json", self.evidence_dir)
        encoded = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        if len(encoded) > MAX_EVIDENCE_BYTES:
            raise ValueError("evidence exceeds size limit")
        self._atomic_write_json(path, payload)
        return path

    def load_evidence(self, evidence_id: str) -> dict[str, Any]:
        if not EVIDENCE_ID_RE.match(evidence_id):
            raise ValueError("invalid evidence id")
        path = _inside(self.evidence_dir / f"{evidence_id}.json", self.evidence_dir)
        if not path.is_file():
            raise FileNotFoundError("evidence not found")
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("corrupt evidence file")
        return data

    # -- fixes -------------------------------------------------------------
    def write_pending(self, request_id: str, request: dict[str, Any]) -> Path:
        if not REQUEST_ID_RE.match(request_id):
            raise ValueError("invalid request id")
        path = _inside(self.pending_dir / f"{request_id}.json", self.pending_dir)
        self._atomic_write_json(path, request)
        return path

    def read_pending(self, request_id: str) -> dict[str, Any] | None:
        if not REQUEST_ID_RE.match(request_id):
            raise ValueError("invalid request id")
        path = _inside(self.pending_dir / f"{request_id}.json", self.pending_dir)
        if not path.is_file():
            return None
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None

    def write_fix_result(self, request_id: str, result: dict[str, Any]) -> Path:
        if not REQUEST_ID_RE.match(request_id):
            raise ValueError("invalid request id")
        path = _inside(self.results_dir / f"{request_id}.json", self.results_dir)
        self._atomic_write_json(path, result)
        return path

    def read_fix_result(self, request_id: str) -> dict[str, Any] | None:
        if not REQUEST_ID_RE.match(request_id):
            raise ValueError("invalid request id")
        path = _inside(self.results_dir / f"{request_id}.json", self.results_dir)
        if not path.is_file():
            return None
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None

    def list_pending(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in sorted(self.pending_dir.glob("*.json")):
            if not re.match(r"^[a-z0-9][a-z0-9-]{2,80}$", path.stem):
                continue
            try:
                with path.open("r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                items.append(data)
        return items

    # -- report ------------------------------------------------------------
    def save_report(self, markdown: str) -> Path:
        if not isinstance(markdown, str) or not markdown.strip():
            raise ValueError("report is empty")
        if len(markdown) > MAX_REPORT_CHARS:
            raise ValueError("report is too long")
        path = self.case_dir / "report.md"
        tmp = self.case_dir / f".report-{os.getpid()}.tmp"
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown.replace("\r\n", "\n"))
        os.replace(tmp, path)
        return path