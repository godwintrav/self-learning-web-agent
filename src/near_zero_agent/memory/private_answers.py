import hashlib
import json
from pathlib import Path

import aiosqlite

from near_zero_agent.models.form_identity import application_key
from near_zero_agent.models.page import FormField


def _fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class PrivateAnswerCache:
    def __init__(self, profile_path: Path, profile: dict[str, str | bool]) -> None:
        self.path = profile_path.with_name(profile_path.name + ".answers.sqlite3")
        self.profile_digest = _fingerprint(profile)

    def key(self, context: dict[str, str], field: FormField, *, policy: int = 2) -> str:
        return _fingerprint(
            {
                "policy": policy,
                "profile": self.profile_digest,
                "context": {**context, "url": application_key(context["url"])},
                "question": " ".join((field.label or "").casefold().split()),
                "type": field.input_type,
                "options": sorted(field.options),
            }
        )

    def manual_key(self, context: dict[str, str], field: FormField) -> str:
        return _fingerprint({"confirmed": self.key(context, field)})

    def portable_key(self, topic: str) -> str:
        return _fingerprint({"policy": 2, "profile": self.profile_digest, "topic": topic})

    def story_key(self, intent: str, *, user_supplied: bool = False) -> str:
        subject = None if user_supplied else self.profile_digest
        return _fingerprint({"story_intent": intent, "source_profile_version": subject})

    async def load(self, key: str) -> str | bool | None:
        if not self.path.is_file():
            return None
        async with aiosqlite.connect(self.path) as db:
            schema = await db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'answers'"
            )
            if await schema.fetchone() is None:
                return None
            cursor = await db.execute("SELECT answer FROM answers WHERE cache_key = ?", (key,))
            row = await cursor.fetchone()
        return json.loads(row[0])["answer"] if row else None

    async def save(
        self,
        key: str,
        question: str,
        answer: str | bool,
        source_keys: list[str],
        *,
        story_intent: str | None = None,
        user_supplied: bool = False,
    ) -> None:
        self.path.touch(mode=0o600, exist_ok=True)
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """CREATE TABLE IF NOT EXISTS answers (
                    cache_key TEXT PRIMARY KEY, answer TEXT NOT NULL
                )"""
            )
            await db.execute(
                """INSERT INTO answers VALUES (?, ?)
                   ON CONFLICT(cache_key) DO UPDATE SET answer = excluded.answer""",
                (
                    key,
                    json.dumps(
                        {
                            "question": question,
                            "answer": answer,
                            "source_keys": source_keys,
                            **(
                                {
                                    "story_intent": story_intent,
                                    "story_id": _fingerprint(story_intent),
                                    "story_version": _fingerprint((question, answer, source_keys)),
                                    "user_supplied": user_supplied,
                                }
                                if story_intent
                                else {}
                            ),
                        }
                    ),
                ),
            )
            await db.commit()
