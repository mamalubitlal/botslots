# botslots-films-ci

Autonomous curation CI for [chator.space/movie](https://chator.space/movie) (BotSlots Films).

Every 12 hours (05:07 / 17:07 UTC) the `films-loop` workflow:

1. **Curates** — hunts archive.org for movies that (a) fall under the owner's
   commercial license table and (b) people actually watch (download counts +
   a seed list of classics with proven audiences; NC-licensed works are
   rejected outright, pre-1931 films qualify as public domain).
2. **Enriches** — opencode CLI + opencode zen **free tier** text model
   (`deepseek-v4.1-flash-free`): EN/RU catalog copy, watchability 1-10,
   independent license verdict.
3. **Picks the best ad break** — opencode zen **video-seeing** model
   (`nemotron-3.5-super-vl-free`) over ffmpeg-sampled frames: best mid-roll
   ad timestamp + best 30s window for vertical clips. CC BY-ND films are
   `no_edit` (uncut only, owner table). Falls back to scene-cut heuristics
   if the free tier is throttled.
4. **Mirrors** — approved films are stored as GitHub release assets (tag
   `library`), making this repo a third storage layer next to the VPS disk
   and the Backblaze B2 bucket `videosbotslots`.

## Storage triangle (logins the fleet already owns)

| Layer | Holds | Role |
|---|---|---|
| VPS disk (`/opt/botslots/media/movie`) | full films + clips + posters | primary source for /movie streams |
| Backblaze B2 `videosbotslots` (private) | same files | per-file short-TTL mirror fallback |
| This repo, release `library` | `<fid>.mp4` assets | redundant free mirror; VPS pulls via PAT |

## Promotion to the live site

The VPS runs `films_promote.py` (systemd timer, 06:10/18:10 UTC): reads
`data/candidates.json`, re-checks the license table, downloads approved
assets from release `library`, drops metadata into `films_meta_ci.json`,
rebuilds `films.json`, restarts the app. Bounded: max 2 films/run, disk
floor checked before each download.

## License table (owner, 2026-11-19)

| License | Paid catalog? | Rule |
|---|---|---|
| CC0 / PD | yes | no attribution required |
| CC BY | yes | credit + mark modifications |
| CC BY-SA | yes | credit; derivatives keep CC BY-SA |
| CC BY-ND | yes | only if the film stays uncut (`no_edit`) |
| CC BY-NC / NC-SA / NC-ND | **never** | paid catalog excluded |

Secrets: `OPENCODE_API_KEY` (repo secret, zen free tier). No B2/VPS
credentials are stored on GitHub.
