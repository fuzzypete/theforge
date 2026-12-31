# Model Reference

> **Dated guidance.** These recommendations reflect vendor positioning as of
> **April 2026**. The model set itself now lives in the data-backed catalog
> shipped by #2204 (`src/theforge/config/data/models.yaml` — see below), so
> treat the tables as historical guidance; the catalog, the repo's
> `forge.yaml`, and [`routing-policy.md`](routing-policy.md) are current.

Per-provider model recommendations for TheForge, organized by phase and
complexity tier.

TheForge's adaptive assignment maps complexity to routing tiers
(`cheap`/`mid`/`strong`) through the current routing policy described in
[`adaptive-assignment.md`](adaptive-assignment.md) and
[`routing-policy.md`](routing-policy.md). The tables below show which concrete
model fits each tier cell. Note there are two tier vocabularies: the registry's
`routing.tier` field uses `cheap`/`fast`/`strong` (a speed/latency band), while
the adaptive pool tiers are derived from `cost_rank` as `cheap`/`mid`/`strong`
(`config/profiles.py`). This doc's tier mappings use the adaptive pool
vocabulary (`cheap`/`mid`/`strong`).

The shipped model set itself is **data**: `src/theforge/config/data/models.yaml`
inside the package, written in the canonical model-definition schema documented
in [`inputs-reference.md`](inputs-reference.md#model-definitions) and read by the
same parser that reads a project's `forge.yaml`. Adding or re-pinning a model
that runs on an existing adapter is an edit to that file — or to your own
`forge.yaml`, with no code change at all. Adding a *provider* still requires
code, because a provider needs a runner module.

> **TheForge's own `forge.yaml` is deliberately unchanged.** Moving this
> repository's config onto the canonical schema is separate operator work,
> sequenced after a release containing the schema has been cut and deployed:
> sprints here run against an *installed release*, which cannot read a schema it
> does not yet contain.

### Current identities in the catalog (checked 2026-12-31)

The per-provider tables further down predate these and are kept as the
historical guidance the note at the top describes. The identities below were
added to the catalog from each vendor's published model list and pricing page
on the date above. None has run history in forge yet, so their tier and
capability are seeds, not measurements.

| Identity | Transport | Position | Cost in the catalog (per MTok) |
|---|---|---|---|
| `anthropic/claude-fable-5-2` | cli | top tier, above the flagship | provider-reported |
| `anthropic/claude-opus-5-6` | cli | flagship | provider-reported |
| `anthropic/claude-sonnet-5-6` | cli | mid-priced workhorse | provider-reported |
| `anthropic/claude-haiku-5-5` | cli | cheap tier; preflight, review and advisor only | provider-reported |
| `openai/gpt-6.1-terra` | cli | cheap tier | $1.00 in / $5.00 out / $0.05 cached |
| `openai/gpt-6.2-sol` | cli | general coding | $2.00 in / $10.00 out / $0.10 cached |
| `openai/gpt-6.3-astra` | cli | demanding, sustained work | $8.00 in / $40.00 out / $0.40 cached |
| `google/gemini-3.6-flash` | api | previous-generation Flash, still served | $1.50 in / $7.50 out (from 2027-01-01) |
| `google/gemini-3.8-flash` | api | current stable Flash | $1.50 in / $7.50 out (from 2027-01-01) |

- The three OpenAI entries need a recent Codex CLI — OpenAI documents 0.159.0
  for `gpt-6.1-terra`, 0.166.0 for `gpt-6.2-sol` and 0.177.1 for
  `gpt-6.3-astra` under ChatGPT-account sign-in. Forge's shipped default is
  0.180.0, which runs all three (each dispatched live on the check date).
  The release is a setting,
  `runners.codex.cli_version` in `forge.yaml`; see the inputs reference.
  A catalog entry says only that the identity exists and what it costs.
  Nothing in forge compares a model's minimum against the configured release,
  so a project that sets an older release will pass `forge check-config` and
  fail at dispatch.
- The GPT-5.4 family was re-priced to OpenAI's published rates: `gpt-5.4`
  $2.50 / $15, `gpt-5.4-mini` $0.75 / $4.50, `gpt-5.4-pro` $30 / $180. The
  catalog had carried lower figures for all three, so estimates on API
  fallback runs were understated. No cost band moved.
- `anthropic/claude-opus-4-6` was re-priced to its published $5 / $25 (the
  catalog had carried the Opus 4.1 rate card, $15 / $75). Its price-derived
  cost band moved from 3 to 2 with it.
- `gemini-2.5-pro` is still in the catalog as served. Google's deprecations
  page lists it as redirected to `gemini-3.8-flash` from 2026-12-01; until the
  catalog declares that retirement, prefer `gemini-3.8-flash` directly.

---

## OpenAI (GPT-5.4 family)

Source: Codex recommendation, April 2026.

| Phase | Small | Medium | Large |
|---|---|---|---|
| Preflight | `gpt-5.4-mini` effort=medium | `gpt-5.4` effort=medium | `gpt-5.4` effort=high |
| Planning | `gpt-5.4-mini` effort=medium | `gpt-5.4` effort=high | `gpt-5.4-pro` effort=high |
| Dev | `gpt-5.4-mini` effort=low | `gpt-5.4` effort=medium | `gpt-5.4-pro` effort=high |
| Review | `gpt-5.4-mini` effort=medium | `gpt-5.4` effort=medium | `gpt-5.4` effort=high |

**Tier mapping:**
- **cheap:** `gpt-5.4-mini` — fast, cost-effective for small stories and high-volume work
- **mid:** `gpt-5.4` — flagship for complex reasoning and coding; default backbone
- **strong:** `gpt-5.4-pro` — reserved for large planning and dev where "think harder" justifies latency and cost

**Notes:**
- `o4-mini` is retired; GPT-5.4 family is the current default line
- `gpt-5.4-pro` should not be used as a reviewer — cost doesn't justify it for review workloads
- `reasoning_effort` is a first-class config key in forge.yaml profile definitions.
  Left unset, it is now resolved from the story's complexity score per phase — see
  [Routing policy](routing-policy.md#reasoning-effort-per-phase). An explicit
  profile value still wins.

---

## Anthropic (Claude family)

| Phase | Small | Medium | Large |
|---|---|---|---|
| Preflight | Sonnet | Sonnet | Sonnet |
| Planning | Sonnet | Sonnet | Opus |
| Dev | Sonnet | Sonnet | Opus |
| Review | Sonnet | Sonnet | Sonnet |

**Tier mapping:**
- **cheap:** Haiku — cheap tier for preflight and review (TheForge's own config enables it for both as of v0.13); not dev-capable. Shipped in the catalog as the `haiku` shorthand and as pinned versions
- **mid:** Sonnet — strong all-rounder; handles most stories well
- **strong:** Opus — highest capability; large planning and dev

**Notes:**
- Sonnet is the default for TheForge's CLI transport (`cli: claude, model: sonnet`)
- Opus is expensive; reserve for large stories where Sonnet struggles
- Claude CLI handles session management natively (session ID extraction from stdout)

---

## Google (Gemini family)

Per Google's April 2026 recommendation:

| Phase | Small | Medium | Large |
|---|---|---|---|
| Preflight | `gemini-3.1-pro-preview` + thinking | `gemini-3.1-pro-preview` + thinking | `gemini-3.1-pro-preview` + thinking |
| Planning | not applicable | `gemini-3.1-pro-preview` + thinking | `gemini-3.1-pro-preview` + thinking |
| Dev | `gemini-3-flash-preview` | `gemini-3.1-pro-preview` | `gemini-3.1-pro-preview` |
| Review (audit) | not applicable | `gemini-3.1-pro-preview` | `gemini-3.1-pro-preview` |
| Review (synthesis) | `gemini-3-flash-preview` | `gemini-3-flash-preview` | `gemini-3-flash-preview` |

**Tier mapping:**
- **cheap:** `gemini-3-flash-preview` — lightning-fast for small edits and synthesis tasks
- **strong:** `gemini-3.1-pro-preview` with `thinkingConfig` — architectural reasoning, deep audit, complex planning

**Key points:**
- **Preflight is load-bearing:** Use 3.1 Pro + thinking for all complexities to ensure correct
  complexity routing and avoid false ALREADY_DONE verdicts
- **Dev split:** Flash for small/localized; 3.1 Pro for multi-file plans and test debugging
- **Review synthesis (consensus):** Use Flash even for large stories — merging findings from multiple
  reviewers into structured YAML is mechanical and doesn't need heavyweight reasoning
- **Review audit (deep dive):** Use 3.1 Pro to catch subtle architectural drift and missed acceptance criteria
- `thinkingConfig` (extended thinking) is essential for preflight and planning phases to handle
  complex spec-to-codebase reasoning

---

## DeepSeek

| Phase | Small | Medium | Large |
|---|---|---|---|
| Preflight | `deepseek-v4-pro` | `deepseek-v4-pro` | `deepseek-v4-pro` |
| Planning | not recommended | not recommended | not recommended |
| Dev | not recommended | not recommended | not recommended |
| Review | not recommended | not recommended | not recommended |

**Notes:**
- `deepseek-v4-pro` is used for preflight classification — the reasoning
  overhead is justified because preflight drives $20-50 of downstream spend
- Not recommended for dev or review due to tool-use limitations
- **`deepseek-chat` and `deepseek-reasoner` are retired upstream** (#2352) and
  are no longer routable. Both still resolve at DeepSeek's API, which is why the
  catalog declares the retirement explicitly rather than deleting the entries:
  naming one in `models.enabled` now fails at config load with the replacement
  named, instead of running and recording spend off a replaced rate card.
- Reasoning is a request parameter on this provider (`thinking: {type,
  reasoning_effort}`), not a model-name distinction. The catalog entries declare
  `invocation.reasoning_mode: enabled`, and forge's score-driven reasoning-effort
  axis maps `low`/`medium`/`high` onto DeepSeek's `low`/`high`/`max`.
- In thinking mode **with tool calls**, DeepSeek requires the assistant turn's
  `reasoning_content` to be passed back on every subsequent request, and returns
  400 if it is not. Forge records it on the loop's assistant turn and replays it;
  without that the first tool call succeeds and every continuation is rejected,
  which reads as a reviewer that starts and then dies mid-review.
- DeepSeek bills prompt-cache hits at roughly 2% of the uncached rate. That tier
  is declared as `cost.cached_input_per_mtok` and applied from the counts the
  provider reports, rather than through forge's generic 10% cache discount.
- Cost: ~$0.30 per preflight call

---

## Pragmatic defaults

If you don't want to think about the full matrix:

| Complexity | Dev | Preflight | Plan | Review (audit) | Review (synthesis) |
|---|---|---|---|---|---|
| Small | `gpt-5.4-mini` | `gemini-3.1-pro` + thinking | `gpt-5.4-mini` | — | `gemini-3-flash` |
| Medium | `gpt-5.4` | `gemini-3.1-pro` + thinking | `gpt-5.4` | `gemini-3.1-pro` | `gemini-3-flash` |
| Large | `gpt-5.4-pro` | `gemini-3.1-pro` + thinking | `gpt-5.4-pro` | `gemini-3.1-pro` | `gemini-3-flash` |

Cross-provider review pools (OpenAI + Google) catch more issues than
single-provider pools. The cost of a second reviewer is small relative to
the cost of a missed P1 causing a dev retry cycle.
