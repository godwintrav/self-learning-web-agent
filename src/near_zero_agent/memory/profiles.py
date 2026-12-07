import json
from pathlib import Path

import aiosqlite

from near_zero_agent.engine.profile_answers import add_rate_equivalents


def load_profile(path: Path) -> dict[str, str | bool]:
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile, dict) or any(
        not isinstance(value, (str, bool)) for value in profile.values()
    ):
        raise ValueError("Use a JSON object of string and boolean profile values.")
    first, last = profile.get("first_name"), profile.get("last_name")
    if "full_name" not in profile and isinstance(first, str) and isinstance(last, str):
        profile["full_name"] = f"{first.strip()} {last.strip()}".strip()
    add_rate_equivalents(profile)
    return profile


class ProfileStore:
    def __init__(self, database_path: Path):
        self.database_path = database_path

    async def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.database_path.touch(mode=0o600, exist_ok=True)
        self.database_path.chmod(0o600)
        async with aiosqlite.connect(self.database_path) as db:
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS profiles (
                    profile_id TEXT PRIMARY KEY,
                    source_path TEXT NOT NULL UNIQUE,
                    profile_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS private_answers (
                    profile_id TEXT NOT NULL REFERENCES profiles(profile_id) ON UPDATE CASCADE,
                    cache_key TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    PRIMARY KEY (profile_id, cache_key)
                );
            """)

    async def import_file(
        self,
        path: Path,
        profile_id: str | None = None,
    ) -> tuple[str, dict[str, str | bool]]:
        profile = load_profile(path)
        path = path.resolve()
        legacy = path.with_name(path.name + ".answers.sqlite3")
        answers = []
        if legacy.is_file():
            async with aiosqlite.connect(legacy.as_uri() + "?mode=ro", uri=True) as db:
                table = await db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'answers'"
                )
                if await table.fetchone():
                    cursor = await db.execute("SELECT cache_key, answer FROM answers")
                    answers = await cursor.fetchall()

        async with aiosqlite.connect(self.database_path) as db:
            await db.execute("PRAGMA foreign_keys = ON")
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT profile_id FROM profiles WHERE source_path = ?", (str(path),)
            )
            existing = await cursor.fetchone()
            # A full path keeps same-named files from different folders isolated.
            profile_id = profile_id or (existing[0] if existing else str(path))
            if existing and existing[0] not in {str(path), profile_id}:
                raise ValueError(f"This profile file already uses ID {existing[0]!r}.")
            cursor = await db.execute(
                "SELECT source_path FROM profiles WHERE profile_id = ?", (profile_id,)
            )
            owner = await cursor.fetchone()
            if owner and owner[0] != str(path):
                raise ValueError(f"Profile ID {profile_id!r} belongs to another file.")
            if existing and existing[0] != profile_id:
                await db.execute(
                    "UPDATE profiles SET profile_id = ? WHERE profile_id = ?",
                    (profile_id, existing[0]),
                )
            await db.execute(
                """INSERT INTO profiles VALUES (?, ?, ?)
                   ON CONFLICT(profile_id) DO UPDATE SET profile_json = excluded.profile_json""",
                (profile_id, str(path), json.dumps(profile)),
            )
            await db.executemany(
                "INSERT OR IGNORE INTO private_answers VALUES (?, ?, ?)",
                ((profile_id, key, value) for key, value in answers),
            )
            await db.commit()
        return profile_id, profile

    async def resolve(self, reference: str | Path) -> tuple[str, Path, dict[str, str | bool]]:
        path = Path(reference)
        if path.is_file():
            profile_id, profile = await self.import_file(path)
            return profile_id, path.resolve(), profile
        async with aiosqlite.connect(self.database_path) as db:
            cursor = await db.execute(
                "SELECT source_path, profile_json FROM profiles WHERE profile_id = ?",
                (str(reference),),
            )
            row = await cursor.fetchone()
        if row is None:
            raise ValueError(
                f"Unknown profile {str(reference)!r}. Supply a JSON file or import it."
            )
        return str(reference), Path(row[0]), json.loads(row[1])
