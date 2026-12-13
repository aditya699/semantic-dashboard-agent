"""Per-user dashboard storage: one JSON file per user, with the last few versions for undo.

A JSON file is enough for a demo and easy to open and read. In a company this would be a
table keyed by user id; the interface (load, save, undo) stays the same.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from app.dashboards.spec import Dashboard

KEEP_VERSIONS = 20


class HistoryEntry(BaseModel):
    at: str
    request: str
    changes: list[str] = Field(default_factory=list)


class UserDashboard(BaseModel):
    user: str
    dashboard: Dashboard
    updated_at: str
    history: list[HistoryEntry] = Field(default_factory=list)
    versions: list[Dashboard] = Field(default_factory=list, description="Older specs, newest last.")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class DashboardStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._lock = threading.Lock()

    def _path(self, user_id: str) -> Path:
        return self.folder / f"{user_id}.json"

    def load(self, user_id: str) -> UserDashboard | None:
        path = self._path(user_id)
        if not path.exists():
            return None
        return UserDashboard.model_validate_json(path.read_text("utf-8"))

    def save(
        self, user_id: str, dashboard: Dashboard, request: str, changes: list[str]
    ) -> UserDashboard:
        with self._lock:
            current = self.load(user_id)
            versions = [*current.versions, current.dashboard][-KEEP_VERSIONS:] if current else []
            history = current.history if current else []
            record = UserDashboard(
                user=user_id,
                dashboard=dashboard,
                updated_at=_now(),
                history=[*history, HistoryEntry(at=_now(), request=request, changes=changes)][-50:],
                versions=versions,
            )
            self._write(user_id, record)
            return record

    def undo(self, user_id: str) -> UserDashboard | None:
        with self._lock:
            current = self.load(user_id)
            if current is None or not current.versions:
                return None
            record = current.model_copy(
                update={
                    "dashboard": current.versions[-1],
                    "versions": current.versions[:-1],
                    "updated_at": _now(),
                    "history": [
                        *current.history,
                        HistoryEntry(at=_now(), request="undo", changes=["Went back one version."]),
                    ],
                }
            )
            self._write(user_id, record)
            return record

    def delete(self, user_id: str) -> None:
        self._path(user_id).unlink(missing_ok=True)

    def _write(self, user_id: str, record: UserDashboard) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._path(user_id).with_suffix(".tmp")
        tmp.write_text(json.dumps(record.model_dump(mode="json"), indent=2), "utf-8")
        tmp.replace(self._path(user_id))
