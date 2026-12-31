"""The December 2026 catalog refresh, pinned as data.

Each identity added or re-priced in the refresh is asserted here with the
routing seed, price and cache rate it was given, so a later edit to
``config/data/models.yaml`` that moves one of them has to change this file too.
The cost band is asserted against the price rule rather than restated, because
the two disagreeing is the failure worth catching.
"""

from __future__ import annotations

import pytest

from theforge.config.models import AGENT_REGISTRY
from theforge.config.pricing import custom_model_cost_rank

# identity -> (tier, capability, cost_rank, input, output, cached input)
PRICED = {
    "openai/gpt-6.1-terra/cli": ("cheap", 7, 1, 1.00, 5.00, 0.05),
    "openai/gpt-6.2-sol/cli": ("fast", 9, 2, 2.00, 10.00, 0.10),
    "openai/gpt-6.3-astra/cli": ("strong", 10, 3, 8.00, 40.00, 0.40),
    "google/gemini-3.6-flash/api": ("strong", 9, 2, 1.50, 7.50, None),
    "google/gemini-3.8-flash/api": ("strong", 9, 2, 1.50, 7.50, None),
    "openai/gpt-5.4/cli": ("strong", 9, 2, 2.50, 15.00, None),
    "openai/gpt-5.4/api": ("strong", 9, 2, 2.50, 15.00, None),
    "openai/gpt-5.4-mini/cli": ("cheap", 7, 1, 0.75, 4.50, None),
    "openai/gpt-5.4-mini/api": ("cheap", 7, 1, 0.75, 4.50, None),
    "openai/gpt-5.4-pro/cli": ("strong", 10, 3, 30.00, 180.00, None),
    "openai/gpt-5.4-pro/api": ("strong", 10, 3, 30.00, 180.00, None),
}

# identity -> (tier, capability, cost_rank)
PROVIDER_REPORTED = {
    "anthropic/claude-fable-5-2/cli": ("strong", 10, 3),
    "anthropic/claude-opus-5-6/cli": ("strong", 10, 3),
    "anthropic/claude-sonnet-5-6/cli": ("fast", 7, 1),
    "anthropic/claude-haiku-5-5/cli": ("cheap", 6, 1),
}


@pytest.mark.parametrize("identity", sorted(PRICED))
def test_a_priced_identity_carries_its_published_rate(identity):
    tier, capability, cost_rank, input_rate, output_rate, cached = PRICED[identity]
    spec = AGENT_REGISTRY[identity]

    assert (spec.tier, spec.capability, spec.cost_rank) == (tier, capability, cost_rank)
    assert spec.input_cost_per_mtok == input_rate
    assert spec.output_cost_per_mtok == output_rate
    assert spec.cached_input_cost_per_mtok == cached
    # The price is attributed to the identity that is billed, so it may band.
    assert spec.pricing_provenance == identity.split("/")[1]


@pytest.mark.parametrize("identity", sorted(PRICED))
def test_a_priced_identity_sits_in_the_band_its_price_derives(identity):
    spec = AGENT_REGISTRY[identity]

    assert spec.cost_rank == custom_model_cost_rank(
        spec.input_cost_per_mtok,
        spec.output_cost_per_mtok,
        pricing_provenance=spec.pricing_provenance,
    )


@pytest.mark.parametrize("identity", sorted(PROVIDER_REPORTED))
def test_a_claude_cli_identity_is_seeded_without_a_price(identity):
    spec = AGENT_REGISTRY[identity]

    assert (spec.tier, spec.capability, spec.cost_rank) == PROVIDER_REPORTED[identity]
    assert spec.input_cost_per_mtok is None
    assert spec.pricing_provenance is None


def test_the_cheap_claude_identity_is_kept_out_of_dev_and_plan():
    haiku = AGENT_REGISTRY["anthropic/claude-haiku-5-5/cli"]

    assert haiku.dev_capable is False
    assert set(haiku.phase_eligibility) == {"preflight", "review", "advisor"}


@pytest.mark.parametrize(
    "identity",
    [
        "anthropic/claude-fable-5-2/cli",
        "anthropic/claude-opus-5-6/cli",
        "anthropic/claude-sonnet-5-6/cli",
    ],
)
def test_the_other_claude_identities_can_develop(identity):
    assert AGENT_REGISTRY[identity].dev_capable is True
