import json
import sqlite3
from pathlib import Path

import pytest

from near_zero_agent.memory.private_answers import PrivateAnswerCache
from near_zero_agent.memory.profiles import ProfileStore
from near_zero_agent.models.page import FormField


async def test_import_preserves_resume_path_and_isolates_answers(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "agent.db")
    await profiles.initialize()
    first = tmp_path / "avery.json"
    second = tmp_path / "jordan.json"
    data = {"first_name": "Test", "last_name": "Example", "resume_path": "resume.txt"}
    for path in (first, second):
        path.write_text(json.dumps(data))
    (tmp_path / "resume.txt").write_text("Synthetic résumé")
    await profiles.import_file(first, "avery")
    await profiles.import_file(second, "jordan")
    profile_id, source, facts = await profiles.resolve("avery")
    assert profile_id == "avery"
    assert facts["full_name"] == "Test Example"
    assert (source.parent / facts["resume_path"]).is_file()

    cache = PrivateAnswerCache(profiles.database_path, profile_id, facts)
    other = PrivateAnswerCache(profiles.database_path, "jordan", facts)
    field = FormField(label="Availability", input_type="text")
    context = {"url": "https://example.test/jobs/1"}
    first_key = cache.manual_key(context, field)
    assert first_key == other.manual_key(context, field)
    await cache.save(first_key, "Availability", "Monday", [], user_supplied=True)
    assert await cache.load(first_key) == "Monday"
    assert await other.load(first_key) is None
    assert await cache.load(cache.manual_key({"url": "https://example.test/jobs/2"}, field)) is None

    with pytest.raises(ValueError, match="already uses ID"):
        await profiles.import_file(second, "avery")
    third = tmp_path / "one-off.json"
    third.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="belongs to another file"):
        await profiles.import_file(third, "avery")


async def test_legacy_import_preserves_existing_confirmed_answer(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    path.write_text('{"first_name":"Avery"}')
    legacy = path.with_name(path.name + ".answers.sqlite3")
    with sqlite3.connect(legacy) as db:
        db.execute("CREATE TABLE answers (cache_key TEXT PRIMARY KEY, answer TEXT NOT NULL)")
        db.execute("INSERT INTO answers VALUES (?, ?)", ("legacy", '{"answer":"old"}'))

    profiles = ProfileStore(tmp_path / "agent.db")
    await profiles.initialize()
    profile_id, data = await profiles.import_file(path, "avery")
    cache = PrivateAnswerCache(profiles.database_path, profile_id, data)
    assert await cache.load("legacy") == "old"
    await cache.save("legacy", "Answer", "new", [])
    await profiles.import_file(path, "avery")
    assert await cache.load("legacy") == "new"
