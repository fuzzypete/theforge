"""Account-catalog availability resolution without model dispatch."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from theforge.config import TransportSpec, auth
from theforge.config.model_identity import (
    AVAILABILITY_FRESHNESS_STALE,
    IDENTITY_STATUS_RETIRED,
    MODEL_AVAILABILITY_AVAILABLE,
    MODEL_AVAILABILITY_UNAVAILABLE,
    MODEL_AVAILABILITY_UNVERIFIED,
    IdentityVerification,
)


def _target(
    *,
    model: str = "gpt-5.6-terra",
    kind: str = "cli",
    runner: str = "codex",
    key: str = "target",
    identity: IdentityVerification | None = None,
    base_url: str | None = None,
) -> auth.ModelAvailabilityTarget:
    return auth.ModelAvailabilityTarget(
        canonical_id=f"openai/{model}/{kind}",
        provider="openai",
        model=model,
        transport=TransportSpec(
            kind=kind,
            runner=runner,
            executable="codex" if kind == "cli" else None,
        ),
        base_url=base_url,
        key=key,
        **({"identity": identity} if identity is not None else {}),
    )


def _codex_account(monkeypatch, tmp_path, models: list[dict], fetched_at: datetime) -> None:
    auth_path = tmp_path / "auth.json"
    auth_path.write_text("{}", encoding="utf-8")
    cache_path = tmp_path / "models_cache.json"
    cache_path.write_text(
        json.dumps({"fetched_at": fetched_at.isoformat(), "models": models}), encoding="utf-8"
    )
    monkeypatch.setattr(auth, "codex_auth_path", lambda *_: auth_path)
    monkeypatch.setattr(auth, "codex_models_cache_path", lambda *_: cache_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def _codex_signin(
    monkeypatch,
    tmp_path,
    auth_payload: dict | None,
    *,
    cached_models: list[dict] | None = None,
) -> None:
    """Point Codex at a specific sign-in payload, leaving the environment alone.

    Unlike :func:`_codex_account` this deliberately does NOT strip
    ``OPENAI_API_KEY``: the combined "CLI signed in to a ChatGPT account AND an
    API key configured for the transport fallback" configuration is the one
    #3078 is about, and it was never exercised.
    """
    auth_path = tmp_path / "auth.json"
    if auth_payload is not None:
        auth_path.write_text(json.dumps(auth_payload), encoding="utf-8")
    cache_path = tmp_path / "models_cache.json"
    cache_path.write_text(
        json.dumps(
            {
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "models": cached_models if cached_models is not None else [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(auth, "codex_auth_path", lambda *_: auth_path)
    monkeypatch.setattr(auth, "codex_models_cache_path", lambda *_: cache_path)


def _fake_openai(monkeypatch, ids: list[str], constructed: list[dict] | None = None):
    """Install a stub ``openai`` module whose catalog lists *ids*."""

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            if constructed is not None:
                constructed.append(kwargs)
            self.models = SimpleNamespace(
                list=lambda: SimpleNamespace(data=[SimpleNamespace(id=i) for i in ids])
            )

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))


def test_a_cli_signin_is_not_reclassified_by_an_api_key_held_for_fallback(
    monkeypatch, tmp_path
) -> None:
    """The CLI presents its own sign-in, so another transport's key cannot answer (#3078).

    A project that signs Codex in with a ChatGPT account and also configures
    ``OPENAI_API_KEY`` for the CLI→API transport fallback holds two credentials
    for one provider. Classifying the CLI target by the key admitted models the
    signed-in account could not call: each was dispatched, refused with
    ``model_not_found``, and the run silently continued on the fallback.
    """
    _codex_signin(
        monkeypatch,
        tmp_path,
        {
            "auth_mode": "chatgpt",
            "OPENAI_API_KEY": None,
            "tokens": {"access_token": "t", "account_id": "a"},
        },
        cached_models=[{"slug": "gpt-5.4"}],
    )
    monkeypatch.setenv("OPENAI_API_KEY", "fallback-key")
    constructed: list[dict] = []
    # The API-key account can see the model; the ChatGPT account cannot.
    _fake_openai(monkeypatch, ["gpt-5.6-terra"], constructed)

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_UNAVAILABLE
    assert result.auth_mode == "ChatGPT-account auth"
    assert result.reason == "not in account catalog"
    assert constructed == [], "the CLI identity must not be answered by the API-key account"


def test_a_chatgpt_signin_resolves_its_own_catalog_with_an_api_key_present(
    monkeypatch, tmp_path
) -> None:
    """The mirror: a model the signed-in account *can* call still routes."""
    _codex_signin(
        monkeypatch,
        tmp_path,
        {"auth_mode": "chatgpt", "tokens": {"access_token": "t"}},
        cached_models=[{"slug": "gpt-5.6-terra"}],
    )
    monkeypatch.setenv("OPENAI_API_KEY", "fallback-key")
    _fake_openai(monkeypatch, [])

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE
    assert result.auth_mode == "ChatGPT-account auth"


def test_a_null_api_key_field_in_the_signin_is_not_a_credential(monkeypatch, tmp_path) -> None:
    """Codex writes ``OPENAI_API_KEY: null`` beside a ChatGPT sign-in's tokens.

    Key *presence* therefore says nothing; only a non-empty value is a
    credential, and reading presence alone misread the live layout as API-key
    auth even with no key in the environment at all.
    """
    _codex_signin(
        monkeypatch,
        tmp_path,
        {"OPENAI_API_KEY": None, "tokens": {"access_token": "t"}},
        cached_models=[{"slug": "gpt-5.6-terra"}],
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE
    assert result.auth_mode == "ChatGPT-account auth"


def test_a_signin_declaring_api_key_mode_is_answered_by_the_api_catalog(
    monkeypatch, tmp_path
) -> None:
    """Auth.json first does not mean auth.json's own API-key mode is ignored."""
    _codex_signin(
        monkeypatch,
        tmp_path,
        {"auth_mode": "apikey", "OPENAI_API_KEY": "sk-configured"},
        cached_models=[],
    )
    monkeypatch.setenv("OPENAI_API_KEY", "sk-configured")
    _fake_openai(monkeypatch, ["gpt-5.6-terra"])

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE
    assert result.auth_mode == "API-key auth"


def test_an_absent_signin_falls_back_to_the_environment_key(monkeypatch, tmp_path) -> None:
    """With no readable CLI sign-in, the environment key is the only evidence left."""
    _codex_signin(monkeypatch, tmp_path, None, cached_models=[])
    monkeypatch.setenv("OPENAI_API_KEY", "sk-configured")
    _fake_openai(monkeypatch, ["gpt-5.6-terra"])

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE
    assert result.auth_mode == "API-key auth"


def test_two_different_api_keys_leave_the_cli_identity_unverified(monkeypatch, tmp_path) -> None:
    """Two keys for one provider, and only the fallback's catalog is reachable.

    Answering from it would describe the fallback identity's account while
    claiming to describe the CLI's — the same wrong-credential answer, one layer
    down. Unverified never narrows a pool, so no answer is the safe one.
    """
    _codex_signin(
        monkeypatch,
        tmp_path,
        {"auth_mode": "apikey", "OPENAI_API_KEY": "sk-signin"},
        cached_models=[],
    )
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fallback")
    constructed: list[dict] = []
    _fake_openai(monkeypatch, ["gpt-5.6-terra"], constructed)

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_UNVERIFIED
    assert "different API key" in (result.reason or "")
    assert constructed == [], "the other account's catalog must not answer for this one"
    assert "sk-signin" not in (result.reason or "")
    assert "sk-fallback" not in (result.reason or "")


def test_codex_home_from_project_secrets_locates_the_signin_dispatch_will_use(
    monkeypatch, tmp_path
) -> None:
    """A ``CODEX_HOME`` in ``.forge/.env`` reaches the dispatched CLI, so it must reach here.

    Project secrets are overlaid on the inherited environment when the CLI is
    launched, so resolving these paths from ``os.environ`` alone would evaluate
    availability against a different sign-in and catalog than the call presents.
    """

    def _home(name: str, slug: str) -> str:
        home = tmp_path / name
        home.mkdir()
        (home / "auth.json").write_text('{"auth_mode": "chatgpt"}', encoding="utf-8")
        (home / "models_cache.json").write_text(
            json.dumps(
                {
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "models": [{"slug": slug}],
                }
            ),
            encoding="utf-8",
        )
        return str(home)

    ambient = _home("ambient-codex", "gpt-5.6-terra")
    project = _home("project-codex", "gpt-5.4")
    monkeypatch.setenv("CODEX_HOME", ambient)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    result = auth.resolve_model_availability([_target()], {"CODEX_HOME": project})["target"]

    assert result.state == MODEL_AVAILABILITY_UNAVAILABLE, (
        "the project's own CODEX_HOME must decide, not the ambient one"
    )
    assert result.auth_mode == "ChatGPT-account auth"
    assert result.reason == "not in account catalog"


def test_codex_cache_catalog_resolves_present_and_missing_models(monkeypatch, tmp_path) -> None:
    _codex_account(
        monkeypatch,
        tmp_path,
        [{"slug": "gpt-5.6-terra"}],
        datetime.now(timezone.utc),
    )

    results = auth.resolve_model_availability(
        [_target(key="present"), _target(model="gpt-5.4", key="missing")]
    )

    assert results["present"].state == MODEL_AVAILABILITY_AVAILABLE
    assert results["missing"].state == MODEL_AVAILABILITY_UNAVAILABLE
    assert results["missing"].reason == "not in account catalog"
    assert results["present"].auth_mode == "ChatGPT-account auth"


def test_missing_or_unsupported_catalog_is_unverified(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(auth, "codex_auth_path", lambda *_: tmp_path / "missing-auth.json")
    missing_cache = tmp_path / "missing-cache.json"
    monkeypatch.setattr(auth, "codex_models_cache_path", lambda *_: missing_cache)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    claude = auth.ModelAvailabilityTarget(
        canonical_id="anthropic/opus/cli",
        provider="anthropic",
        model="opus",
        transport=TransportSpec(kind="cli", runner="claude", executable="claude"),
        key="claude",
    )

    results = auth.resolve_model_availability([_target(), claude])

    assert results["target"].state == MODEL_AVAILABILITY_UNVERIFIED
    assert "could not be determined" in (results["target"].reason or "")
    assert results["claude"].state == MODEL_AVAILABILITY_UNVERIFIED
    assert results["claude"].reason == "provider publishes no account catalog"


def test_failed_openai_catalog_attempt_is_unverified(monkeypatch) -> None:
    class BrokenOpenAI:
        def __init__(self, **_kwargs) -> None:
            pass

        @property
        def models(self):
            raise RuntimeError("expired login")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=BrokenOpenAI))

    result = auth.resolve_model_availability([_target(kind="api", runner="openai")])["target"]

    assert result.state == MODEL_AVAILABILITY_UNVERIFIED
    assert "account catalog request failed" in (result.reason or "")


def test_local_openai_catalog_uses_dispatch_dummy_key_without_an_api_key(monkeypatch) -> None:
    received: dict[str, object] = {}

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            received.update(kwargs)
            self.models = SimpleNamespace(
                list=lambda: SimpleNamespace(data=[SimpleNamespace(id="gpt-5.6-terra")])
            )

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))

    result = auth.resolve_model_availability(
        [_target(kind="api", runner="openai", base_url="http://localhost:11434/v1")]
    )["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE
    assert result.auth_mode == "local endpoint (no API key)"
    assert received == {
        "api_key": "local",
        "base_url": "http://localhost:11434/v1",
        "timeout": 10.0,
    }


def test_local_openai_catalog_with_a_configured_key_reports_api_key_auth(monkeypatch) -> None:
    received: dict[str, object] = {}

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            received.update(kwargs)
            self.models = SimpleNamespace(
                list=lambda: SimpleNamespace(data=[SimpleNamespace(id="gpt-5.6-terra")])
            )

    monkeypatch.setenv("OPENAI_API_KEY", "configured-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))

    result = auth.resolve_model_availability(
        [_target(kind="api", runner="openai", base_url="http://localhost:11434/v1")]
    )["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE
    assert result.auth_mode == "API-key auth"
    assert received == {
        "api_key": "configured-key",
        "base_url": "http://localhost:11434/v1",
        "timeout": 10.0,
    }


def test_stale_codex_cache_is_not_reused(monkeypatch, tmp_path) -> None:
    _codex_account(
        monkeypatch,
        tmp_path,
        [{"slug": "gpt-5.6-terra"}],
        datetime.now(timezone.utc) - timedelta(days=181),
    )

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_UNVERIFIED
    assert result.freshness == AVAILABILITY_FRESHNESS_STALE
    assert result.reason == "account catalog cache is stale"


def test_codex_cache_allows_duplicate_model_entries(monkeypatch, tmp_path) -> None:
    _codex_account(
        monkeypatch,
        tmp_path,
        [{"slug": "gpt-5.6-terra"}, {"slug": "gpt-5.6-terra"}],
        datetime.now(timezone.utc),
    )

    result = auth.resolve_model_availability([_target()])["target"]

    assert result.state == MODEL_AVAILABILITY_AVAILABLE


def test_same_model_can_diverge_by_auth_mode(monkeypatch, tmp_path) -> None:
    _codex_account(
        monkeypatch,
        tmp_path,
        [{"slug": "gpt-5.6-terra"}],
        datetime.now(timezone.utc),
    )

    class FakeOpenAI:
        def __init__(self, **_kwargs) -> None:
            self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[]))

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    chatgpt = auth.resolve_model_availability([_target(key="chatgpt")])["chatgpt"]
    api = auth.resolve_model_availability(
        [_target(kind="api", runner="openai", key="api")], {"OPENAI_API_KEY": "test-key"}
    )["api"]

    assert chatgpt.state == MODEL_AVAILABILITY_AVAILABLE
    assert chatgpt.auth_mode == "ChatGPT-account auth"
    assert api.state == MODEL_AVAILABILITY_UNAVAILABLE
    assert api.auth_mode == "API-key auth"


def test_retired_identity_overrides_catalog_evidence(monkeypatch, tmp_path) -> None:
    _codex_account(
        monkeypatch,
        tmp_path,
        [{"slug": "gpt-5.6-terra"}],
        datetime.now(timezone.utc),
    )
    retired = IdentityVerification(
        status=IDENTITY_STATUS_RETIRED,
        retired_reason="withdrawn by provider",
    )

    result = auth.resolve_model_availability([_target(identity=retired)])["target"]

    assert result.state == MODEL_AVAILABILITY_UNAVAILABLE
    assert "retired upstream" in (result.reason or "")


def test_retired_non_codex_target_reports_its_dispatch_auth_mode() -> None:
    retired = IdentityVerification(
        status=IDENTITY_STATUS_RETIRED,
        retired_reason="withdrawn by provider",
    )

    result = auth.resolve_model_availability(
        [_target(kind="api", runner="deepseek", identity=retired)]
    )["target"]

    assert result.state == MODEL_AVAILABILITY_UNAVAILABLE
    assert result.auth_mode == "API-key auth"
