# botslots-ai
BotSlots AI track: OpenCode workflows in GitHub CI (bot forge, service watcher, build loop, AI jobs worker)


## ai-jobs-worker.yml (added 2026-11-28)

Serves v2-100 AI items 61-70 as a product surface: the app's /ai page queues
per-slot AI jobs; this worker drains them every 15 min, runs OpenCode with the
matching `ai-tasks/<kind>.md` template, and posts results back.

### Required repo config
- Secret `AI_SERVICE_TOKEN` - minted on the VPS (sha256 stored in app kv),
  grants POST/GET on `/api/v1/ai/queue` and `/api/v1/ai/jobs/{id}/result` only.
- Var `AI_API_URL` - default `https://botslots.duckdns.org`.
- Var `HEALTH_URL` - default `https://botslots.duckdns.org/healthz`.
