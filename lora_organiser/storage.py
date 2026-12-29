from __future__ import annotations

import json
import os
import shutil
import sqlite3
from dataclasses import asdict
from pathlib import Path

from .domain import CaptionLocationMode, DatasetItem, PreparationProfile, ProjectConfig, StageStatus, TaskSnapshot, TaskStage, TaskStatus, utc_now
from .paths import app_data_dir, cache_dir


# SQLite normally treats different spellings of a Windows path as distinct draft keys.
_PATH_COLLATION = "COLLATE NOCASE" if os.name == "nt" else ""
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    image_root TEXT NOT NULL,
    caption_mode TEXT NOT NULL DEFAULT 'alongside_images',
    caption_root TEXT,
    default_output_root TEXT,
    profile_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_opened_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dataset_items (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_items_project ON dataset_items(project_id);
CREATE TABLE IF NOT EXISTS caption_drafts (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    image_path TEXT {_PATH_COLLATION} NOT NULL,
    target TEXT {_PATH_COLLATION} NOT NULL,
    text TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, image_path, target)
);
CREATE TABLE IF NOT EXISTS caption_history (
    token TEXT NOT NULL,
    project_id TEXT NOT NULL,
    operation_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    image_path TEXT NOT NULL,
    target TEXT NOT NULL,
    before_text TEXT,
    after_text TEXT NOT NULL,
    restored INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(token, target)
);
CREATE INDEX IF NOT EXISTS idx_caption_history ON caption_history(project_id, created_at);
CREATE TABLE IF NOT EXISTS task_history (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    updated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS operation_journal (
    token TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    operation_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""


class AppRepository:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else app_data_dir() / "projects.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
            if "caption_mode" not in columns:
                connection.execute(
                    "ALTER TABLE projects ADD COLUMN caption_mode TEXT NOT NULL DEFAULT 'alongside_images'"
                )
                connection.execute(
                    """UPDATE projects SET caption_mode = CASE
                    WHEN image_root = '' THEN 'unassigned'
                    WHEN caption_root IS NULL OR caption_root = '' OR lower(caption_root) = lower(image_root)
                        THEN 'alongside_images'
                    ELSE 'separate' END"""
                )
            connection.execute(
                "UPDATE projects SET caption_root=NULL WHERE caption_mode='alongside_images'"
            )
            connection.execute("PRAGMA user_version=2")

    def save_project(self, project: ProjectConfig) -> None:
        if self.project_name_exists(project.name, excluding_id=project.id):
            raise ValueError(f"A workspace named '{project.name}' already exists.")
        values = (
            project.id,
            project.name,
            project.image_root or "",
            project.caption_mode.value,
            project.caption_root,
            project.default_output_root,
            json.dumps(asdict(project.profile)),
            project.created_at,
            project.updated_at,
            project.last_opened_at,
        )
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO projects (
                    id, name, image_root, caption_mode, caption_root,
                    default_output_root, profile_json, created_at, updated_at, last_opened_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, image_root=excluded.image_root,
                    caption_mode=excluded.caption_mode,
                    caption_root=excluded.caption_root,
                    default_output_root=excluded.default_output_root,
                    profile_json=excluded.profile_json,
                    updated_at=excluded.updated_at,
                    last_opened_at=excluded.last_opened_at""",
                values,
            )

    def update_project(self, project: ProjectConfig) -> None:
        self.save_project(project)

    def project_name_exists(self, name: str, excluding_id: str | None = None) -> bool:
        sql = "SELECT 1 FROM projects WHERE lower(name)=lower(?)"
        params: tuple = (name.strip(),)
        if excluding_id:
            sql += " AND id<>?"
            params = (name.strip(), excluding_id)
        with self._connect() as connection:
            return connection.execute(sql + " LIMIT 1", params).fetchone() is not None

    def mark_project_opened(self, project_id: str) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                "UPDATE projects SET last_opened_at=?, updated_at=? WHERE id=?",
                (now, now, project_id),
            )

    def list_projects(self) -> list[ProjectConfig]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY last_opened_at DESC"
            ).fetchall()
        return [self._row_to_project(row) for row in rows]

    def get_project(self, project_id: str) -> ProjectConfig | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return self._row_to_project(row) if row else None

    def remove_project(self, project_id: str) -> None:
        self.delete_workspace(project_id)

    def delete_workspace(self, project_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM dataset_items WHERE project_id=?", (project_id,))
            connection.execute("DELETE FROM task_history WHERE project_id=?", (project_id,))
            connection.execute("DELETE FROM operation_journal WHERE project_id=?", (project_id,))
            connection.execute("DELETE FROM caption_history WHERE project_id=?", (project_id,))
            connection.execute("DELETE FROM projects WHERE id=?", (project_id,))
        project_cache = cache_dir() / project_id
        if project_cache.is_dir():
            shutil.rmtree(project_cache)

    def clear_project_items(self, project_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM dataset_items WHERE project_id=?", (project_id,))

    def _row_to_project(self, row: sqlite3.Row) -> ProjectConfig:
        return ProjectConfig(
            id=row["id"],
            name=row["name"],
            image_root=row["image_root"] or None,
            caption_mode=CaptionLocationMode(row["caption_mode"]),
            caption_root=row["caption_root"],
            default_output_root=row["default_output_root"],
            profile=PreparationProfile(**json.loads(row["profile_json"])),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_opened_at=row["last_opened_at"],
        )

    def save_draft(self, item: DatasetItem, target: str, text: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO caption_drafts VALUES (?, ?, ?, ?, ?)",
                (item.project_id, item.image_path, target, text, utc_now()),
            )

    def list_drafts(self, project_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM caption_drafts WHERE project_id=? ORDER BY updated_at DESC", (project_id,)
            )
            return [dict(row) for row in rows]

    def clear_draft(self, project_id: str, image_path: str, target: str, text: str) -> None:
        # A delayed save can only consume the text it actually wrote.
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM caption_drafts WHERE project_id=? AND image_path=? AND target=? AND text=?",
                (project_id, image_path, target, text),
            )

    def replace_items(self, project_id: str, items: list[DatasetItem]) -> None:
        if any(item.project_id != project_id for item in items):
            raise ValueError("Cannot store items from another workspace.")
        with self._connect() as connection:
            connection.execute("DELETE FROM dataset_items WHERE project_id=?", (project_id,))
            connection.executemany(
                "INSERT INTO dataset_items(id, project_id, payload_json) VALUES (?, ?, ?)",
                [(item.id, project_id, json.dumps(asdict(item))) for item in items],
            )

    def list_items(self, project_id: str) -> list[DatasetItem]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM dataset_items WHERE project_id=? ORDER BY payload_json",
                (project_id,),
            ).fetchall()
        payloads = [json.loads(row["payload_json"]) for row in rows]
        # Old cached pairs may share a caption. Rebuild those indexes on the next scan.
        if any(item["project_id"] != project_id or "caption_ambiguous" not in item for item in payloads):
            return []
        return [DatasetItem(**item) for item in payloads]

    def save_task(self, task: TaskSnapshot) -> None:
        payload = json.dumps(task.to_dict())
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO task_history(id, project_id, updated_at, payload_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at,
                payload_json=excluded.payload_json""",
                (task.id, task.project_id, utc_now(), payload),
            )

    def list_tasks(self, limit: int = 50) -> list[TaskSnapshot]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM task_history ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        tasks: list[TaskSnapshot] = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            payload["status"] = TaskStatus(payload["status"])
            payload["stages"] = [
                TaskStage(stage["name"], StageStatus(stage["status"]), stage.get("current", 0), stage.get("total", 0))
                for stage in payload.get("stages", [])
            ]
            tasks.append(TaskSnapshot(**payload))
        return tasks

    def record_caption(self, token: str, item: DatasetItem, path: Path, before: str | None,
                       after: str, operation: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO caption_history
                   (token,project_id,operation_type,created_at,image_path,target,before_text,after_text)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (token, item.project_id, operation, utc_now(), item.image_path, str(path), before, after),
            )

    def forget_unwritten_caption(self, token: str, path: Path) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM caption_history WHERE token=? AND target=?", (token, str(path)))

    def list_history(self, project_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT token, operation_type, created_at, 0 AS restored FROM operation_journal
                   WHERE project_id=? UNION ALL
                   SELECT token, operation_type, MAX(created_at), MAX(restored) FROM caption_history
                   WHERE project_id=? GROUP BY token ORDER BY created_at DESC""", (project_id, project_id)
            )
            return [dict(row) for row in rows]

    def history_entry(self, token: str) -> dict | None:
        with self._connect() as connection:
            operation = connection.execute(
                "SELECT project_id, operation_type FROM operation_journal WHERE token=?", (token,)
            ).fetchone()
            if operation:
                return {**dict(operation), **self.get_journal(token), "token": token}
            rows = connection.execute(
                "SELECT * FROM caption_history WHERE token=? ORDER BY target", (token,)
            ).fetchall()
        if rows:
            return {"project_id": rows[0]["project_id"], "operation_type": rows[0]["operation_type"],
                    "token": token, "restored": bool(rows[0]["restored"]),
                    "edits": [dict(row) for row in rows]}
        return None

    def mark_captions_restored(self, token: str) -> None:
        with self._connect() as connection:
            if not connection.execute(
                "UPDATE caption_history SET restored=1 WHERE token=? AND restored=0", (token,)
            ).rowcount:
                raise ValueError("This caption edit has already been undone.")

    def save_journal(self, token: str, project_id: str, operation_type: str, payload: dict) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO operation_journal VALUES (?, ?, ?, ?, ?)",
                (token, project_id, operation_type, utc_now(), json.dumps(payload)),
            )

    def get_journal(self, token: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT operation_type, payload_json FROM operation_journal WHERE token=?", (token,)
            ).fetchone()
        if not row:
            return None
        payload = json.loads(row["payload_json"])
        # Pre-Phase 1 rename journals stored current -> original. Trash always used original -> current.
        if row["operation_type"] == "rename" and "version" not in payload:
            payload["moves"] = [[original, current] for current, original in payload["moves"]]
        return payload

    def consume_journal(self, token: str) -> None:
        with self._connect() as connection:
            if not connection.execute("DELETE FROM operation_journal WHERE token=?", (token,)).rowcount:
                raise ValueError("This operation has already been restored.")
