from pathlib import Path

import aiosqlite

from near_zero_agent.models.form_identity import (
    application_key,
    platform_hosts,
    workflow_fingerprints,
)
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
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS workflow_fingerprints (
                    fingerprint TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL REFERENCES workflows(workflow_id)
                );
                CREATE TABLE IF NOT EXISTS workflow_attempts (
                    attempt_id TEXT PRIMARY KEY,
                    application_key TEXT NOT NULL,
                    workflow_id TEXT REFERENCES workflows(workflow_id),
                    form_signature TEXT,
                    outcome TEXT NOT NULL,
                    actions INTEGER NOT NULL,
                    cost_usd REAL,
                    elapsed_seconds REAL NOT NULL,
                    log_path TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflow_winners (
                    application_key TEXT PRIMARY KEY,
                    attempt_id TEXT NOT NULL REFERENCES workflow_attempts(attempt_id)
                );
            """)
            await db.commit()

    async def save_snapshot(self, snapshot: PageSnapshot) -> int:
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                "INSERT INTO page_snapshots(platform, url, captured_at, snapshot_json) VALUES (?, ?, ?, ?)",
                (
                    snapshot.platform,
                    str(snapshot.url),
                    snapshot.captured_at,
                    snapshot.model_dump_json(),
                ),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def record_attempt(
        self,
        *,
        url: str,
        attempt_id: str,
        outcome: str,
        actions: int,
        cost_usd: float | None,
        elapsed_seconds: float,
        log_path: Path,
        workflow: WorkflowTemplate | None,
    ) -> str | None:
        key = application_key(url)
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys = ON")
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT workflow_id FROM workflow_attempts WHERE attempt_id = ?", (attempt_id,)
            )
            existing = await cursor.fetchone()
            if existing is not None:
                return existing[0]

            workflow_id = signature = None
            if workflow is not None and outcome == "verified_pre_submit":
                fingerprint, signature = workflow_fingerprints(workflow)
                cursor = await db.execute(
                    "SELECT workflow_id FROM workflow_fingerprints WHERE fingerprint = ?",
                    (fingerprint,),
                )
                stored = await cursor.fetchone()
                workflow_id = stored[0] if stored else workflow.workflow_id
                if stored is None:
                    await db.execute(
                        """INSERT INTO workflows
                           (workflow_id, platform, page_type, version, workflow_json)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(workflow_id) DO NOTHING""",
                        (
                            workflow_id,
                            workflow.platform,
                            workflow.page_type,
                            workflow.version,
                            workflow.model_dump_json(),
                        ),
                    )
                    await db.execute(
                        "INSERT INTO workflow_fingerprints VALUES (?, ?)",
                        (fingerprint, workflow_id),
                    )

            await db.execute(
                """INSERT INTO workflow_attempts (
                    attempt_id, application_key, workflow_id, form_signature, outcome,
                    actions, cost_usd, elapsed_seconds, log_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attempt_id,
                    key,
                    workflow_id,
                    signature,
                    outcome,
                    actions,
                    cost_usd,
                    elapsed_seconds,
                    str(log_path),
                ),
            )
            if workflow_id is not None:
                await db.execute(
                    """INSERT INTO workflow_winners (application_key, attempt_id)
                       SELECT application_key, attempt_id
                       FROM workflow_attempts
                       WHERE application_key = ? AND form_signature = ?
                         AND outcome = 'verified_pre_submit' AND workflow_id IS NOT NULL
                       ORDER BY actions, cost_usd IS NULL, cost_usd, elapsed_seconds, rowid
                       LIMIT 1
                       ON CONFLICT(application_key)
                       DO UPDATE SET attempt_id = excluded.attempt_id""",
                    (key, signature),
                )
            await db.commit()
            return workflow_id

    async def load_winner(self, url: str) -> tuple[str, str] | None:
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                """SELECT a.workflow_id, a.attempt_id FROM workflow_winners w
                   JOIN workflow_attempts a ON a.attempt_id = w.attempt_id
                   WHERE w.application_key = ?""",
                (application_key(url),),
            )
            row = await cursor.fetchone()
        return (row[0], row[1]) if row else None

    async def load_platform_winners(self, host: str) -> list[WorkflowTemplate]:
        hosts = platform_hosts(host)
        parameters = ", ".join("?" for _ in hosts)
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                f"""SELECT DISTINCT f.workflow_id, f.workflow_json
                    FROM workflow_winners w
                    JOIN workflow_attempts a ON a.attempt_id = w.attempt_id
                    JOIN workflows f ON f.workflow_id = a.workflow_id
                    WHERE a.outcome = 'verified_pre_submit' AND f.platform IN ({parameters})
                    ORDER BY f.workflow_id""",
                hosts,
            )
            return [WorkflowTemplate.model_validate_json(row[1]) for row in await cursor.fetchall()]

    async def load_workflow(self, workflow_id: str) -> WorkflowTemplate | None:
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                "SELECT workflow_json FROM workflows WHERE workflow_id = ?",
                (workflow_id,),
            )
            row = await cursor.fetchone()
        return WorkflowTemplate.model_validate_json(row[0]) if row else None
