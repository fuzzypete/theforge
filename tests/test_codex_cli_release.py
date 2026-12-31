"""The Codex CLI release is a validated setting, not a constant in the runner.

Two things are pinned here. First, the setting itself: a project may name another
release in ``forge.yaml``, only an exact release is accepted, and every argv the
runner builds uses the one resolved value. Second, the three behaviours the
runner needed to keep working on a current release — each was observed failing
live on 0.180.0 before it was fixed, so each is asserted by name.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from theforge.cli.check_config import cmd_check_config
from theforge.config import ModelProfile, codex_cli, load_config
from theforge.config.codex_cli import (
    DEFAULT_CODEX_CLI_VERSION,
    codex_cli_version,
    codex_cli_version_source,
    codex_package,
    parse_codex_cli_version,
    set_codex_cli_version,
    validate_codex_cli_version,
)
from theforge.runners.runner_codex import (
    _run_codex,
    _session_id_from_events,
    build_argv,
    build_resume_argv,
)

_RUN_TARGET = "theforge.runners.runner_codex.process_group.run_in_process_group"


@pytest.fixture(autouse=True)
def _restore_default_release():
    """The resolved release is process state; never leak it into another test."""
    set_codex_cli_version(None)
    yield
    set_codex_cli_version(None)


def _profile(**overrides) -> ModelProfile:
    fields = dict(
        name="dev",
        cli="codex",
        model="gpt-6.2-sol",
        budget_usd=2.0,
        timeout_seconds=900,
        allowed_tools=("Read", "Edit", "Write", "Bash"),
        sandbox_mode="workspace-write",
    )
    fields.update(overrides)
    return ModelProfile(**fields)


def _config(tmp_path: Path, **extra) -> Path:
    body = {
        "project": "p",
        "models": {"enabled": ["anthropic/sonnet/cli", "openai/gpt-6.2-sol/cli"]},
        "budget_usd": 30.0,
        "workspace": {
            "create_command": "true",
            "path_pattern": str(tmp_path / "{slug}"),
            "branch_pattern": "x/{slug}",
        },
        "validation": {"gate_command": "true"},
        **extra,
    }
    path = tmp_path / "forge.yaml"
    path.write_text(yaml.dump(body), encoding="utf-8")
    return path


# ── The setting ───────────────────────────────────────────────────────────


def test_the_shipped_default_is_an_exact_release_that_runs_the_gpt6_family():
    assert validate_codex_cli_version(DEFAULT_CODEX_CLI_VERSION) == DEFAULT_CODEX_CLI_VERSION
    # OpenAI documents 0.177.1 as the minimum for gpt-6.3-astra, the newest.
    assert tuple(int(p) for p in DEFAULT_CODEX_CLI_VERSION.split(".")) >= (0, 177, 1)


def test_a_project_that_sets_nothing_runs_the_shipped_default(tmp_path):
    load_config(_config(tmp_path))

    assert codex_cli_version() == DEFAULT_CODEX_CLI_VERSION
    assert codex_cli_version_source() == codex_cli.SOURCE_DEFAULT
    assert codex_package() == f"@openai/codex@{DEFAULT_CODEX_CLI_VERSION}"


def test_a_project_can_name_another_exact_release(tmp_path):
    load_config(_config(tmp_path, runners={"codex": {"cli_version": "0.177.1"}}))

    assert codex_cli_version() == "0.177.1"
    assert codex_cli_version_source() == codex_cli.SOURCE_PROJECT


def test_loading_a_config_without_the_setting_clears_an_earlier_override(tmp_path):
    load_config(_config(tmp_path, runners={"codex": {"cli_version": "0.177.1"}}))
    load_config(_config(tmp_path))

    assert codex_cli_version() == DEFAULT_CODEX_CLI_VERSION


@pytest.mark.parametrize(
    "value",
    ["latest", "^0.180.0", ">=0.177.1", "0.180", "0.180.x", "", "  ", "v0.180.0", 0.18, 180, None],
)
def test_anything_that_is_not_one_exact_release_is_refused_at_load(tmp_path, value):
    path = _config(tmp_path, runners={"codex": {"cli_version": value}})

    with pytest.raises(ValueError, match=r"runners\.codex\.cli_version must be an exact release"):
        load_config(path)


@pytest.mark.parametrize(
    "runners",
    [["codex"], {"codex": "0.180.0"}, {"codex": {"version": "0.180.0"}}],
)
def test_a_misshapen_runners_block_is_an_error_not_an_absence(runners):
    with pytest.raises(ValueError, match="runners"):
        parse_codex_cli_version({"runners": runners})


def test_every_argv_the_runner_builds_uses_the_one_resolved_release(tmp_path):
    set_codex_cli_version("0.177.1")
    out = tmp_path / "out.txt"

    fresh = build_argv(profile=_profile(), working_dir=tmp_path, output_file=out, prompt="p")
    resume = build_resume_argv(profile=_profile(), output_file=out, session_id="s")

    assert fresh[:2] == ["npx", "@openai/codex@0.177.1"]
    assert resume[:2] == ["npx", "@openai/codex@0.177.1"]


def _check_config_output(path: Path, capsys) -> str:
    with patch("theforge.cli.check_config.check_agent_auth", return_value=(True, "")):
        cmd_check_config(argparse.Namespace(config=str(path)))
    return capsys.readouterr().out


def test_check_config_names_the_default_release_it_will_run(tmp_path, capsys):
    out = _check_config_output(_config(tmp_path), capsys)

    assert f"Codex CLI: @openai/codex@{DEFAULT_CODEX_CLI_VERSION} (shipped default)" in out


def test_check_config_says_when_the_release_came_from_the_project(tmp_path, capsys):
    path = _config(tmp_path, runners={"codex": {"cli_version": "0.177.1"}})

    out = _check_config_output(path, capsys)

    assert (
        "Codex CLI: @openai/codex@0.177.1 "
        f"(from forge.yaml; shipped default {DEFAULT_CODEX_CLI_VERSION})"
    ) in out


# ── What a current release needs from the runner ──────────────────────────


def _completed(stdout: str = "") -> MagicMock:
    proc = MagicMock()
    proc.returncode = 0
    proc.stdout = stdout
    proc.stderr = ""
    return proc


def test_a_fresh_run_closes_stdin_so_the_turn_starts(tmp_path):
    """Current releases wait on stdin for "additional input" before the turn.

    An inherited stdin that never closes hung a live run to its timeout. An empty
    input is a pipe closed at once; ``None`` is "inherit", which is the bug.
    """
    with patch(_RUN_TARGET, return_value=_completed()) as run:
        _run_codex(prompt="do it", profile=_profile(), working_dir=tmp_path, is_pool=True)

    assert run.call_args.kwargs["input"] == ""


def test_a_resumed_run_still_sends_its_prompt_on_stdin(tmp_path):
    with patch(_RUN_TARGET, return_value=_completed()) as run:
        _run_codex(
            prompt="continue",
            profile=_profile(),
            working_dir=tmp_path,
            session_id="sess-1",
            is_pool=True,
        )

    assert run.call_args.kwargs["input"] == "continue"


def test_the_session_id_is_read_from_the_runs_own_event_stream():
    stdout = "\n".join(
        [
            json.dumps({"type": "thread.started", "thread_id": "01a2cc6e-5b39"}),
            json.dumps({"type": "turn.started"}),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1}}),
        ]
    )

    assert _session_id_from_events(stdout) == "01a2cc6e-5b39"
    assert _session_id_from_events(json.dumps({"type": "turn.started"})) is None
    assert _session_id_from_events("not json") is None


def test_a_pool_run_gets_its_own_session_id_without_the_shared_index(tmp_path):
    """The event stream is per-run, so it is safe where the global index is not."""
    stdout = json.dumps({"type": "thread.started", "thread_id": "mine"})
    with patch(_RUN_TARGET, return_value=_completed(stdout)):
        with patch("theforge.runners.runner_codex._get_codex_session_id") as index_scan:
            result = _run_codex(
                prompt="review", profile=_profile(), working_dir=tmp_path, is_pool=True
            )

    assert result.session_id == "mine"
    index_scan.assert_not_called()


def test_a_resume_skips_the_git_repo_trust_gate_like_a_fresh_run(tmp_path):
    resume = build_resume_argv(profile=_profile(), output_file=tmp_path / "o.txt", session_id="s")

    assert "--skip-git-repo-check" in resume


def test_reasoning_effort_uses_the_current_flag_on_both_paths(tmp_path):
    profile = _profile(reasoning_effort="high")
    out = tmp_path / "o.txt"

    fresh = build_argv(profile=profile, working_dir=tmp_path, output_file=out, prompt="p")
    resume = build_resume_argv(profile=profile, output_file=out, session_id="s")

    for argv in (fresh, resume):
        assert argv[argv.index("--effort") + 1] == "high"
        assert not any("model_reasoning_effort" in part for part in argv)
