"""Which Codex CLI release forge runs.

Forge launches the Codex CLI through ``npx`` at one exact release. Running an
exact release is the point: an unpinned spec resolves to whatever npm serves
that day, so an upstream release that renames a flag takes out every Codex agent
mid-sprint with no commit to blame (see ``runners/runner_codex.py``).

The release used to be a constant in the runner's source, which made raising it
a code change and a new forge release. It is a setting now — ``runners.codex.
cli_version`` in ``forge.yaml`` — with the shipped default below, so the operator
can move it the day a vendor changes which models a sign-in can reach. The
property that mattered is kept by validation rather than by location: only an
exact ``MAJOR.MINOR.PATCH`` is accepted, never a range or a tag.

This module is a leaf: it imports nothing from the rest of ``config`` so both
the loader and the runner can depend on it.
"""

from __future__ import annotations

import re
from typing import Any

CODEX_NPM_PACKAGE = "@openai/codex"

# Shipped default. Verified live on 2026-12-31 against a ChatGPT-account
# sign-in: fresh, resumed and write-sandboxed `exec --json` runs on the GPT-6
# family all completed and reported usage.
DEFAULT_CODEX_CLI_VERSION = "0.180.0"

SOURCE_DEFAULT = "shipped default"
SOURCE_PROJECT = "forge.yaml"

_SETTING = "runners.codex.cli_version"
_EXACT_RELEASE = re.compile(r"^\d+\.\d+\.\d+$")

# The release in force for this process. ``None`` means "no project override":
# the shipped default applies. Set once per config load (see ``load_config``).
_configured: str | None = None


def validate_codex_cli_version(value: Any) -> str:
    """Return ``value`` if it names one exact release; raise ``ValueError`` otherwise.

    Anything that could resolve to a different CLI on a different day — a range
    (``^0.180``, ``>=0.177``), a dist-tag (``latest``), a partial version, an
    empty value — is refused. So is a non-string: YAML reads an unquoted
    ``0.18`` as a float, and guessing which release that meant is how a pin
    stops being one.
    """
    if not isinstance(value, str) or not _EXACT_RELEASE.fullmatch(value.strip()):
        raise ValueError(
            f"forge.yaml: {_SETTING} must be an exact release such as "
            f"{DEFAULT_CODEX_CLI_VERSION} (quote it); got {value!r}"
        )
    return value.strip()


def parse_codex_cli_version(raw: dict[str, Any]) -> str | None:
    """Read ``runners.codex.cli_version`` from a raw ``forge.yaml`` mapping.

    Returns ``None`` when the project does not set it. A ``runners`` or
    ``runners.codex`` block of the wrong shape is an error, not an absence.
    """
    runners = raw.get("runners")
    if runners is None:
        return None
    if not isinstance(runners, dict):
        raise ValueError("forge.yaml: runners must be a mapping")
    codex = runners.get("codex")
    if codex is None:
        return None
    if not isinstance(codex, dict):
        raise ValueError("forge.yaml: runners.codex must be a mapping")
    unknown = sorted(set(codex) - {"cli_version"})
    if unknown:
        raise ValueError(
            f"forge.yaml: runners.codex has unknown key(s) {unknown}; "
            "only 'cli_version' is supported"
        )
    if "cli_version" not in codex:
        return None
    return validate_codex_cli_version(codex["cli_version"])


def set_codex_cli_version(version: str | None) -> None:
    """Set the release this process runs; ``None`` restores the shipped default."""
    global _configured
    _configured = None if version is None else validate_codex_cli_version(version)


def codex_cli_version() -> str:
    """The exact Codex CLI release this process will run."""
    return _configured if _configured is not None else DEFAULT_CODEX_CLI_VERSION


def codex_cli_version_source() -> str:
    """Where :func:`codex_cli_version` came from."""
    return SOURCE_PROJECT if _configured is not None else SOURCE_DEFAULT


def codex_package() -> str:
    """The ``npx`` package spec for the release in force, e.g. ``@openai/codex@0.180.0``."""
    return f"{CODEX_NPM_PACKAGE}@{codex_cli_version()}"
