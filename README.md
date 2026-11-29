# TaskFlow – AI to-do extraction from email, chat and meetings

TaskFlow reads your Gmail, Outlook, Slack and Zoom (read-only), uses a large language model to pull out the
actual to-dos and meetings, and shows them on a task board and calendar – each task linked back to the exact
sentence it came from.

Team capstone project (University of Sydney, COMP5703). See [My role](#my-role) for who did what. 中文说明：[README.zh.md](README.zh.md)

> Screenshot / demo GIF: `docs/screenshot.png` (to be added).

## Features

- **Read-only source connectors** – Gmail, Outlook (Microsoft Graph), Slack channels and Zoom meetings / cloud
  transcripts via OAuth 2.0 + PKCE. Tokens are encrypted at rest (Fernet, rotatable keys) and refreshed
  automatically; sync runs on Celery Beat with per-account status, retries and incremental cursors.
- **Pluggable LLM extraction** – DeepSeek, OpenAI GPT or Anthropic Claude, chosen per user with the user's own
  API key (stored encrypted, never returned by the API). An optional local model (Qwen3.5 on llama.cpp) can be
  downloaded from inside the app, hash-checked and self-tested before it is switched on.
- **Prompt-injection defences** – message content is placed inside a fence derived from its own content hash,
  the model output is strictly validated, and every task must quote the source message *verbatim*; malformed
  output counts as a failure, not an empty result (`backend/apps/ai/providers/llm_common.py`).
- **Email hygiene** – rule-based filter for promotions / OTP codes / digests (for non-LLM engines), removal of
  quoted reply history, and automatic retry of failed extractions.
- **Safe meeting links** – only genuine Zoom / Teams / Meet / Webex hosts are treated as meeting links;
  look-alike URLs (`zoom.us@evil.example`, `zoom.us.evil.example`, …) are rejected
  (`backend/tests/test_meeting_link_hosts.py`).
- **Time handling** – deadlines vs. windows vs. date-only tasks, IANA planning time zone, DST gaps/folds sent to
  review instead of guessed, calendar conflict detection.
- **Review queue** – uncertain times, possible duplicates and image-derived tasks wait for confirmation.
- **UI** – React task board, calendar, Day List, Important page, import page and in-app manual;
  day/night themes and English / Chinese switch.
- **User isolation** – session auth with CSRF; every API and background job is scoped to and re-checks the owner.

## Quick start

Requirements: Docker Desktop (or Docker Engine + Compose v2).

```bash
cp .env.example .env          # placeholders only; fill in what you need
docker compose up -d --build  # frontend, backend, postgres, redis, celery worker + beat
```

Open <http://127.0.0.1:5173/>, register an account, then go to **Connections** to pick an extraction engine and
paste your own API key. One-click launchers do the same and also generate local secrets:
`Start-TaskFlow.cmd` (Windows) / `Start-TaskFlow.command` (macOS).

Lightweight dev mode (rule-based mock extractor, no model downloads):

```bash
docker compose -f compose.dev.yml up -d --build --wait
```

Connecting real Gmail / Outlook / Slack / Zoom accounts needs your own OAuth app for each provider and the local
HTTPS gateway; the step-by-step guide with screenshots is in the app under **Manual** and in
`frontend/public/guides/connect-accounts/`. Without any OAuth app you can still try it with the demo sources,
the import page (paste text, upload files, `.ics`) or `python manage.py seed_demo_messages --username <name>`.

## Tests

```bash
docker compose -p taskflow-ci -f compose.ci.yml build backend frontend
docker compose -p taskflow-ci -f compose.ci.yml up -d --wait postgres
docker compose -p taskflow-ci -f compose.ci.yml run --rm backend    # Django checks, migrations, pytest on PostgreSQL
docker compose -p taskflow-ci -f compose.ci.yml run --rm frontend   # eslint, tsc, vitest, production build
docker compose -p taskflow-ci -f compose.ci.yml down --remove-orphans
```

The last full local run recorded by the team (13 Oct 2026) passed 693 backend and 125 frontend tests. Provider
HTTP calls and LLM responses are mocked in tests. A GitHub Actions workflow
(`.github/workflows/baseline.yml`, manual trigger) runs the same checks plus a gitleaks history scan.

## Tech stack

| Layer | Tools |
| --- | --- |
| Backend | Python 3.13, Django 5.2, Django REST Framework, Celery, Redis, PostgreSQL 17 |
| AI | DeepSeek and OpenAI HTTP APIs, Anthropic SDK, optional llama.cpp + Qwen3.5, optional EasyOCR / PaddleOCR |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, TanStack Query, Vitest |
| Infra | Docker Compose, Caddy (cloud bundle), Node HTTPS gateway for local OAuth callbacks |

## Project structure

```
backend/
  apps/integrations/   OAuth, token storage, sync; providers/{google,microsoft,slack,zoom}
  apps/inbox/          EventEnvelope -> RawItem ingestion, attachments
  apps/ai/             engine selection, router, providers/ (deepseek, openai, anthropic, qwen, ocr)
  apps/work/           tasks, evidence, calendar, duplicates, review
  apps/accounts/ audit/  auth, preferences, audit events
  tests/               pytest suite (PostgreSQL)
frontend/src/          React app: tasks, calendar, connections, import, preferences, manual
google-api-spike/  outlook-api-spike/  slack-api-spike/   standalone Node OAuth/API prototypes
scripts/               launchers, local HTTPS gateway
deploy/taskflow-cloud/ small single-host cloud bundle (API engines only, resource-capped)
docs/                  architecture, data flow, integration notes, evaluations, edge cases
```

Every source is normalised into an `EventEnvelope` and stored as a `RawItem` before extraction; one message
can produce several tasks, each with `TaskEvidence` pointing back to the source. More detail:
[docs/architecture.md](docs/architecture.md), [docs/data-flow.md](docs/data-flow.md),
[docs/full-reference.md](docs/full-reference.md).

## My role

This was a team capstone project; I built most of the system and my teammates mainly worked on testing.
My parts:

- Data-source integration and API work: three standalone prototypes (`google-api-spike`, `outlook-api-spike`,
  `slack-api-spike`), then read-only Outlook, Slack and Zoom connectors in the main app (OAuth 2.0 + PKCE),
  including the local HTTPS gateway and the unified OAuth callback needed by Slack.
- The DeepSeek extraction adapter: message content kept apart from instructions to resist prompt injection, and
  every task required to quote its source verbatim.
- Email filtering, quoted-history removal and automatic retry of failed extractions.
- UI rework: day/night themes, English/Chinese switch, review queue.
- Switching between DeepSeek / GPT / Claude per user, and the optional in-app download of a local model.
- Fixing a security issue where look-alike meeting links were treated as genuine ones.

I designed and split the work, implemented much of it with AI coding agents, and reviewed and tested each change.

## Acknowledgements

Thanks to my teammates in the COMP5703 capstone group, who mainly worked on testing.

Fonts: the UI prefers MiSans if it is installed locally and otherwise falls back to Microsoft YaHei / PingFang SC / system fonts; no font files are redistributed.

## License

[MIT](LICENSE) for the project code. Third-party assets keep their own licenses.
