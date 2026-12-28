# nanoclaw-tesla

A NanoClaw overlay plugin that reads and controls Tesla vehicles through the [Tessie](https://developer.tessie.com/llms.txt) REST API. Everything the agent does is a deterministic script: the model picks the script and words the result, it does not drive the API call by call.

## Status

This is the Tesla1 foundation ([issue #1](https://github.com/jbaruch/nanoclaw-tesla/issues/1)): the Tessie client, vehicle allowlist, chat authorization, cached reads, confirmed controls, a no-wake health check, packaging and CI. Calendar charging ([#2](https://github.com/jbaruch/nanoclaw-tesla/issues/2)) adds a protected standing-owner workflow and reusable measured-energy estimates; enrollment and native acceptance remain separate. The read-only vehicle morning summary ([#4](https://github.com/jbaruch/nanoclaw-tesla/issues/4)) integrates with the optional Admin gather source; generic firmware-active coverage and native acceptance remain open. Tesla3/5/6 remain separate work. Running-late ([#7](https://github.com/jbaruch/nanoclaw-tesla/issues/7)) adds the event-bound consumer and protected host companion; source publication still requires installed authority and actual native acceptance. Solar and Powerwall ([#8](https://github.com/jbaruch/nanoclaw-tesla/issues/8)) stays deferred.

Merged source is not an installed plugin and a passing test suite is not a live smoke test; see the [setup reference](skills/tessie-ops/references/setup.md) for the owner steps that remain.

## What it guarantees

- **Credential stays in the vault.** The host broker uses the existing normal OneCLI gateway and vaulted Tessie key. Scripts use native IPC; key values never enter containers, logs or chat.
- **Default deny.** The protected host policy selects current non-archived vehicles dynamically from fresh Tessie inventory. Active OWNER and DRIVER vehicles are admitted under that explicit owner predicate; unknown access and archived vehicles are refused. Unnamed vehicles receive stable aliases. Explicit protected lists remain an optional mode.
- **Chat authorization.** Controls need a control or owner chat; precise location needs an owner chat. The host resolves the registered source directory and enforces protected VIN/role policy on every request; agent-writable allowlists grant nothing.
- **Reads never wake the car.** Interactive reads via `tessie-read.py` probe status and use Tessie's cache. Mileage exports read cached drive history without probing status.
- **Acceptance is not state.** Tessie's `result: true` is reported as `accepted`; only matching cached state at or after actual host dispatch produces `confirmed`. Failed readback preserves accepted receipts.
- **Bounded retries.** One request per call; controls ask Tessie for at most 3 attempts. HTTP 429, 408 and 5xx fail with a diagnostic instead of looping.

## Skills

| Skill | Purpose |
| --- | --- |
| `tessie-ops` | Action router: list vehicles, inspect the allowlist, read state, read location, preview and run controls, confirm state, tag drives |
| `tessie-charge` | Native next-day planning for [the car assigned to each drive](docs/setup.md#charging-for-a-shared-schedule), private status and measured departure estimates. The host operator owns enrollment and cadence. |
| `tessie-running-late` | Event-specific approval, native three-minute polling and a shared two-message limit across owner and approved recipient |
| `tessie-brief` | Read-only deterministic vehicle lines for morning gather, with explicit unknown coverage and no vehicle wake or controls. Callers must read the [vehicle brief host contract](skills/tessie-brief/references/host-contract.md). |
| `tessie-watch` | Daily precheck that wakes the agent only for a low unplugged battery, a credential or API failure, or unreadable state |

## Rules

| Rule | Purpose |
| --- | --- |
| `rules/tessie-credentials.md` | The token lives in the vault; the agent never holds, requests or prints it |
| `rules/vehicle-allowlist.md` | Host-only vehicle admission, selection and denial guardrails, with a required inventory reference |
| `rules/provider-identity.md` | Provider namespace and declared surfaces remain consistent |
| `rules/location-privacy.md` | Precise location stays in owner chats |
| `rules/command-authorization.md` | Controls need an authorized chat, a named plan and a reported outcome |

## Install

After the ACR release is published, run both commands from the ACR-managed checkout:

```bash
acr install github:jbaruch/nanoclaw-tesla
acr realize
```

Install records the dependency. Realize writes its artifacts into the selected agents' native layouts. Neither step enables vehicle access or changes a running overlay.

Use `tessl install jbaruch/nanoclaw-tesla` only while your deployment cannot consume ACR overlays. Migrate it to ACR when it supports those overlays.

The overlay loads per chat through `containerConfig.additionalTiles` with the bare name `nanoclaw-tesla`, on a protected owner-authorized chat, including the existing owner main chat. Token, allowlist, install and verification steps are in the [setup reference](skills/tessie-ops/references/setup.md). See the [command surface](skills/tessie-ops/references/command-surface.md) for supported commands and their limits.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.lock
python -m pre_commit install
python -m ruff check tests skills .github/scripts
python -m ruff format --check tests skills .github/scripts
python -m pyright
python -m pytest
```

The normal commit hook runs pinned Gitleaks source through pre-commit 4.7.0. Keep the hook installed; Renovate’s enabled pre-commit manager in `renovate.json` renews its source SHA.

Tests use synthetic VINs, a frozen clock and a fake transport; nothing reaches Tessie. `requirements-dev.lock` is compiled from `requirements-dev.txt` with `uv pip compile requirements-dev.txt --python-version 3.11 --generate-hashes -o requirements-dev.lock`.

The owner enrolls this repository in the existing central review GitHub App. Publication uses the repository `TESSL_TOKEN` secret; never create a broad review token or store CI credentials in `.env`.

Tessl continues to auto-bump and stamp `CHANGELOG.md`. ACR publishes
independently from the exact `main` push that raises `agent-plugin.yaml`'s
top-level version in a reviewed release change. Choose an unused version above
both the current manifest and the latest ACR release. Do not manually bump
Tessl's manifest for an ACR-only release. Introducing the ACR manifest sets a
baseline, and dispatches, Tessl bookkeeping and ordinary same-version pushes do
not release to ACR.

The development `jbaruch/coding-policy` dependency pins 0.5.10. This new provider
is outside the host contract’s enumerated floating-manifest set. No committed
scanner tracks the Tessl registry; the maintainer checks it monthly with
`tessl update jbaruch/coding-policy --yes` and lands any reviewed manifest update
as a separate change. [Renovate](renovate.json) is this repository's only
dependency scanner, running in full mode before 6am on Monday. Its native
[pip requirements](https://docs.renovatebot.com/modules/manager/pip_requirements/)
and [GitHub Actions](https://docs.renovatebot.com/modules/manager/github-actions/)
managers renew Python dependencies, external action and reusable workflow digests,
and the exact CI Python patch within 3.11; the enabled pre-commit manager renews hook pins.
Minor, patch and digest updates share one PR; major updates open PRs automatically.
Renovate uses `chore(deps)` commits and opens at most five PRs
at once. After a Python dependency bump, regenerate `requirements-dev.lock` with
the command above and run the checks in [.github/workflows/test.yml](.github/workflows/test.yml).
