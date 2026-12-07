import hashlib
import json
from pathlib import Path

import aiosqlite

from near_zero_agent.models.form_identity import application_key
from near_zero_agent.models.page import FormField


def _fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class PrivateAnswerCache:
    def __init__(
        self, database_path: Path, profile_id: str, profile: dict[str, str | bool]
    ) -> None:
        self.path = database_path
        self.profile_id = profile_id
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
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT answer FROM private_answers WHERE profile_id = ? AND cache_key = ?",
                (self.profile_id, key),
            )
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
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """INSERT INTO private_answers VALUES (?, ?, ?)
                   ON CONFLICT(profile_id, cache_key) DO UPDATE SET answer = excluded.answer""",
                (
                    self.profile_id,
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
