from pathlib import Path

import aiosqlite

from near_zero_agent.models.page import PageSnapshot
from near_zero_agent.models.workflow import WorkflowTemplate


class WorkflowStore:
    def __init__(self, database_path: Path):
        self.database_path = database_path

    async def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("""CREATE TABLE IF NOT EXISTS page_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT,
                url TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                snapshot_json TEXT NOT NULL
            )""")
            await db.execute("""CREATE TABLE IF NOT EXISTS workflows (
                workflow_id TEXT PRIMARY KEY,
                platform TEXT NOT NULL,
                page_type TEXT NOT NULL,
                version INTEGER NOT NULL,
                workflow_json TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )""")
            await db.commit()

    async def save_snapshot(self, snapshot: PageSnapshot) -> int:
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                "INSERT INTO page_snapshots(platform, url, captured_at, snapshot_json) VALUES (?, ?, ?, ?)",
                (snapshot.platform, str(snapshot.url), snapshot.captured_at, snapshot.model_dump_json()),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def save_workflow(self, workflow: WorkflowTemplate) -> None:
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute(
                """INSERT INTO workflows
                   (workflow_id, platform, page_type, version, workflow_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    workflow.workflow_id,
                    workflow.platform,
                    workflow.page_type,
                    workflow.version,
                    workflow.model_dump_json(),
                ),
            )
            await db.commit()

    async def load_workflow(self, workflow_id: str) -> WorkflowTemplate | None:
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                "SELECT workflow_json FROM workflows WHERE workflow_id = ?",
                (workflow_id,),
            )
            row = await cursor.fetchone()
        return WorkflowTemplate.model_validate_json(row[0]) if row else None
