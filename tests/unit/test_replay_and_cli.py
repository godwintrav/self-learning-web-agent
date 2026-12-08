from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from near_zero_agent import main
from near_zero_agent.engine import learn as learning
from near_zero_agent.engine import replay as replaying
from near_zero_agent.engine.application import FormPage, _linkedin_destination, advance_form
from near_zero_agent.observability.run_logger import RunLogger

URL = "https://example.test/form"


async def test_replay_passes_drift_to_verified_repair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drift = replaying.FormDrift("Required field changed")
    drift.metrics = {"ai_calls": 0}
    monkeypatch.setattr(replaying, "_replay_saved", AsyncMock(side_effect=drift))
    repair = AsyncMock(return_value={"outcome": "verified_pre_submit"})
    monkeypatch.setattr(learning, "learn", repair)
    logger = RunLogger(tmp_path)
    assert await replaying.replay(URL, "avery", None, logger) == {"outcome": "verified_pre_submit"}
    assert repair.await_args.kwargs["repair"] is True
    assert repair.await_args.kwargs["replay_metrics"] == drift.metrics


@pytest.mark.parametrize(("workflow_id", "auto_repair"), [(None, False), ("historical", True)])
async def test_debug_replay_stops_on_drift(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, workflow_id: str | None, auto_repair: bool
) -> None:
    monkeypatch.setattr(
        replaying,
        "_replay_saved",
        AsyncMock(side_effect=replaying.FormDrift("Required field changed")),
    )
    repair = AsyncMock()
    monkeypatch.setattr(learning, "learn", repair)
    with pytest.raises(ValueError, match="Required field changed"):
        await replaying.replay(
            URL, "avery", workflow_id, RunLogger(tmp_path), auto_repair=auto_repair
        )
    repair.assert_not_awaited()


def test_apply_dispatches_to_automatic_replay_or_learning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    replay = AsyncMock(return_value={"outcome": "verified_pre_submit", "total_tokens": 0})
    monkeypatch.setattr(main, "replay", replay)
    monkeypatch.setattr(main, "settings", Mock(log_directory=tmp_path))
    result = CliRunner().invoke(main.app, ["apply", URL, "--profile", "avery"])
    assert result.exit_code == 0, result.output
    assert "verified_pre_submit" in result.output
    assert replay.await_args.kwargs["auto_learn"] is True


def test_linkedin_redirect_recognizes_external_destination() -> None:
    listing = "https://www.linkedin.com/jobs/view/123"
    assert (
        _linkedin_destination(listing, "/safety/go/?url=https%3A%2F%2Femployer.test%2Fapplication")
        == "https://employer.test/application"
    )
    assert _linkedin_destination(listing, "/jobs/apply/123") is None
    assert _linkedin_destination(listing, "/safety/go/?url=http%3A%2F%2Femployer.test") is None


async def test_advance_form_refuses_to_click_final_submit() -> None:
    control = Mock(click=AsyncMock())
    current = FormPage(control, "submit", "Submit", "/application", (), {})
    with pytest.raises(ValueError, match="no intermediate control"):
        await advance_form(Mock(), current)
    control.click.assert_not_awaited()
