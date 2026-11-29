# BotSlots — unified monorepo

One public home for the three BotSlots autonomous repos, merged on **2026-11-29**:

| Legacy repo | Imported as | Source commit |
| --- | --- | --- |
| `botslots-fleet-ci` (public, ciphertext-only tree) | `fleet-ci/` | `a4ae1a7b0734...` |
| `botslots-films-ci` (private) | `films-ci/` | `2903020a5e61...` |
| `botslots-ai` (private) | `ai/` | `1f5cbfdb0929...` |

## Tracks

- **`fleet-ci/`** — fleet autonomous CI. Ciphertext-only tree: `fleet_bundle.enc`
  (AES-256-CBC, PBKDF2, 200k iterations) holds creds + state; decrypted inside
  ephemeral CI runners at run start (`runner/decrypt.sh`), plaintext wiped at run
  end (`runner/wipe.sh`), state re-encrypted and recommitted (`runner/recommit.sh`).
  Loops: `moltbook.yml`, `ops.yml`, `marketplace.yml`, `ai-build.yml`.
- **`films-ci/`** — BotSlots Films curation CI: license-table search, opencode zen
  ad-break analysis, mirror storage index (`runner/orchestrate.py`). Loop:
  `films.yml`, 2x/day.
- **`ai/`** — AI track: OpenCode in GitHub CI — bot forge (`/forge` comments),
  service watcher (health diagnosis into issues), hourly build loop (queue item →
  PR), AI jobs worker (polls `https://botslots.duckdns.org/api/v1/ai/queue`,
  3-job cap handled server-side). Task templates in `ai/ai-tasks/`.

Workflows live in the root `.github/workflows/` with `defaults.run.working-directory`
pinned per track, so every script keeps its original repo-root-relative paths.

## Secrets (GitHub Actions secrets — never in git)

| Secret | Used by | Origin |
| --- | --- | --- |
| `AI_SERVICE_TOKEN` | ai-jobs-worker | minted on the VPS |
| `OPENCODE_API_KEY` | films smoke test + curate | opencode zen free tier |
| `BUNDLE_PW` | fleet decrypt / recommit | bundle passphrase |
| `OPENCODE_ZEN_KEY` | fleet ai-build drafts | opencode zen free tier |

All four were re-sealed into this repo from their origins on 2026-11-29.
No repository **variables** are needed — the workflows fall back to
`https://botslots.duckdns.org` when `AI_API_URL` / `HEALTH_URL` are unset.

## Cutover status — read before enabling anything

All `schedule:` triggers in this repo are **intentionally commented out**
(`# CUTOVER PENDING`) while the legacy repos are still live. Enabling them
now would double-run every loop: double Moltbook posts, double ops checks,
double AI job processing. Cutover procedure:

1. Archive `botslots-fleet-ci`, `botslots-films-ci`, `botslots-ai`.
2. Uncomment the `schedule:` block in each `.github/workflows/*.yml` here.
3. Run each loop once via `workflow_dispatch` and check the logs before
   relying on the crons.

## Import notes (honest diffs)

- `ai-build-loop2.yml` / `ai-jobs-worker2.yml` (2026-11-28 "re-register
  triggers" variants) were **excluded**: they are functionally identical to
  `ai-build-loop.yml` / `ai-jobs-worker.yml` and were YAML-invalid upstream
  (unindented heredoc terminators / continuation lines inside `run:` blocks),
  so they never registered in GitHub Actions.
- `runner/__pycache__/*.pyc` artifacts from `botslots-films-ci` were not imported.
- `git add -A` in the ai build loop became `git add .` (cwd-scoped) so a
  monorepo run can never sweep other tracks into its PR.
- `fleet-ci/.gitignore` + root `.gitignore` now explicitly guard
  `fleet-ci/fleet/` (decrypted plaintext) as belt-and-braces on top of `wipe.sh`.

## Security posture

- No secret values anywhere in git — verified by a pattern scan over all 53
  imported files at import time (0 hits).
- The fleet tree is ciphertext-only by design; plaintext exists only inside
  ephemeral runners and is shredded at run end.
- Media serving: TeraBox is primary (signed 307 CDN redirects), Backblaze B2
  is the restore mirror. TeraBox session cookies (`ndus`/`jsToken`) live on
  the VPS only, never in git.
