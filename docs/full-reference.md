# TaskFlow – full reference notes

This is the original, detailed project README kept for reference (configuration, engines, data model, local commands). Some sections are historical stage notes. Start with the top-level [README](../README.md).

TaskFlow is a local-first task extraction and calendar app. It accepts normalized mock events and read-only Gmail, Outlook, Slack, and Zoom sources, stores evidence in PostgreSQL, and uses Qwen3.5 as the default local text extractor through the AI boundary. Mock, GLiNER, and optional DeepSeek providers remain available for testing, compatibility, and comparison.

## Phase 1 Scope

Included:

- Django modular monolith with DRF APIs.
- Username/password registration, CSRF-protected session login/logout, and user-scoped business APIs.
- PostgreSQL models and migrations for connections, raw items, tasks, evidence, calendar events, AI runs, and audit events.
- Celery and Redis wiring.
- Mock EventEnvelope ingestion, Qwen3.5 local task extraction, deterministic mock extraction, optional GLiNER compatibility, EasyOCR/PaddleOCR hybrid image recognition, and optional DeepSeek API task extraction.
- React/Vite/Tailwind frontend with task, calendar, import, connection, and preference views, day/night themes, and an extraction engine panel on Connections.
- Gmail read-only OAuth/PKCE, encrypted token storage/refresh/revocation, incremental sync and per-account states; a real account has synced 38 messages.
- Main-app Outlook mail, Slack channel polling, and Zoom scheduled meetings plus available cloud transcripts, with shared encrypted credentials and user-isolated ingestion. See [multi-source setup and limitations](multi-source-integration.md).
- Standalone Google, Slack, and Outlook API spikes, separate from the integrated app.
- Docker Compose for `frontend`, `backend`, `postgres`, `redis`, `celery-worker`, and `celery-beat`; the local model and local OCR are optional add-ons installed from the app.

Not included:

- Google Calendar, Microsoft Calendar, Teams, Slack direct messages, or audio/video processing in the main app.
- Completed four-provider live acceptance or public application approval; configuration and simulated tests do not establish these.
- Public webhooks or Slack Socket Mode listeners.
- Cloud LLM APIs other than DeepSeek (for example Gemini or OpenAI).
- Production privacy, cloud storage, mobile apps, production deployment/CD, billing, or enterprise RBAC.

## Development Baseline and Checks

Basic CI is configured in `.github/workflows/baseline.yml`, using the isolated
PostgreSQL environment in `compose.ci.yml`.

See [duplicate resolution and connection identity](duplicates-and-connections.md)
for merge direction, evidence/audit behavior, concurrency safeguards, migrations
and the Stage 5 identity model. Stage 6 Gmail implementation, secure configuration,
failure/recovery behavior and the pending live acceptance checklist are documented
in [Gmail integration](gmail-integration.md).

Stage 6 verification on 2026-10-05 passed 320 backend tests and 49 frontend
tests, plus dependency, migration, lint, type and build checks. That historical
run simulated provider HTTP and preceded the live account checks below.

The latest recorded full backend run on 2026-10-06 passed 594 tests (PostgreSQL). The frontend
passed 118 tests, lint, typecheck and its production build; the recorded HTTPS proxy run passed 2
tests. Automated provider HTTP was simulated. All four real connections were
observed authorized/connected together with successful latest sync runs. Gmail's
38 messages finished processing: 19 processed, 19 ignored, none failed or pending.
Microsoft and Slack live sync succeeded with no recent content returned; Slack
may still have channel pages to visit. Zoom authorization and public PKCE refresh
succeeded, but no upcoming meetings or recordings/transcripts were returned.
Real content extraction for these empty sources remains unverified. See
[the current integration guide](multi-source-integration.md) for supported
data, credentials, same-origin callbacks, transcript limits, and pending live acceptance.

A historical extraction experiment on 28 synthetic messages compares the mock rules,
local GLiNER and DeepSeek and predates the Qwen3.5 integration; see [local models vs DeepSeek](evaluations/extraction-2026-10-06/README.md)
for the results and their limits.

## Requirements

- Docker Compose for the full local stack.
- Python 3.13 for local backend commands.
- Node 24 and npm for local frontend commands.

## Environment

Copy `.env.example` to `.env` when you want to override local defaults:

```powershell
Copy-Item .env.example .env
```

Only placeholders belong in `.env.example`. Do not commit real secrets. Django secret, database password, Redis URL, CORS origins, and AI provider settings all come from environment variables.

### Choosing the extraction engine

Each user picks the engine on **Connections → Change engine or API key**. The default is an API engine:

- **DeepSeek** (`deepseek-flash`), **OpenAI GPT** (`gpt-5-mini`; `gpt-5`, `gpt-5-nano` also offered) or **Claude**
  (`claude-opus-5-5`; `claude-sonnet-5-5`, `claude-haiku-5-5` also offered). The user pastes their own key; it is
  stored encrypted with `SOURCE_TOKEN_ENCRYPTION_KEYS`, bound to that user, never returned by the API, and only
  used for that user's messages. **Check key** makes a free models-list call to confirm it works.
- A key in the server environment (`DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`) is used for users who
  have not added their own. Leave these empty on a shared server so nobody spends the operator's credit.
- Each provider has its own API format, so only these three are supported; other providers need code under
  `apps/ai/providers/`. All three share one system prompt, content fence, strict output validation and
  verbatim-evidence grounding (`apps/ai/providers/llm_common.py`).
- A user who has not chosen anything uses the server default `AI_TEXT_PROVIDER` (default `deepseek`). With no key
  available, imports fail with "add an API key" and retry automatically once one is added.

**Local model (optional).** Qwen3.5 is not part of the Docker images and nothing is downloaded at startup. On the
**Local (private)** tab, **Install Qwen3.5** downloads the official llama.cpp CPU build (release b12001, x64 or ARM64)
and `Qwen3.5-4B-Q4_K_M.gguf` (about 2.8 GB, from `unsloth/Qwen3.5-4B-GGUF` at a pinned commit), checks both against
their SHA-256, unpacks them into the `addons` volume and test-runs the model, with a progress bar for each step
(`apps/ai/local_model_addon.py`). Nothing else has to be installed. **Use for text** switches to it. For each message
the worker starts llama.cpp's server on a loopback port, asks it once with thinking disabled, and stops it, so no
memory is held while idle (`apps/ai/providers/llama_runtime.py`); expect about 30-60 seconds a message on a laptop CPU
and about 4 GB of memory. Set `AI_LOCAL_MODEL_ENABLED=false` to hide the option (the cloud deploy does).

### Qwen3.5 task extraction

- Apple Silicon macOS uses MLX with `mlx-community/Qwen3.5-4B-MLX-4bit`.
- Docker, Windows, and Linux use the llama.cpp add-on with `Qwen3.5-4B-Q4_K_M.gguf`.
- `AI_QWEN_BACKEND=auto` selects MLX on Apple Silicon and llama.cpp elsewhere.
- Qwen extracts actionable tasks, explicit assignees, deadline expressions, and explicit priority signals.
- Existing deterministic time parsing, timezone handling, and review logic continue to handle uncertain time information.
- No external Qwen API or additional model training is required.

Qwen backend hardening for issue #29 preserves verbatim per-task evidence and
uses it for deterministic deadline/meeting parsing. Invalid output is recorded
as a failure, temporary Ollama errors use bounded recovery, and the engine panel
checks service/model availability. Local validation on 13 October 2026 passed
693 backend and 125 frontend tests, plus synthetic live-Ollama import checks.
See [Qwen backend reliability](qwen-backend-reliability.md) for the contract,
reproduction checks and remaining limits.

### DeepSeek task extraction

The DeepSeek key is never committed. Use your own DeepSeek API key: save it at the repository root as `DeepSeek-api.txt` (gitignored), then run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/use-deepseek.ps1
docker compose up -d --build
```

The script writes `AI_TEXT_PROVIDER=deepseek` and the key into your local `.env` without printing it. Connections shows which engine is active and its recent usage (runs, cache hit rate, tokens and estimated cost), with a Reset button that restarts the statistics without deleting data.

How DeepSeek is used:

- Model `deepseek-flash` in JSON mode with thinking disabled and temperature 0, a balance of cost and accuracy.
- The model decides what counts as a task and works out dates and times; the backend converts its wall-clock times to instants in the planning timezone (DST-safe). The rule-based email filter is skipped for LLM providers such as DeepSeek and Qwen3.5, while non-LLM providers such as GLiNER and mock continue to use it.
- The system prompt is byte-identical on every call so DeepSeek's prefix cache always hits it; each message's content goes in the user message. Message bodies are unique, so the overall cache hit rate stays modest.
- Message content is treated as untrusted: it is wrapped in a fence derived from the content hash, output is strictly validated, each task's evidence must quote the message verbatim, and messages that try to instruct the model have their confidence capped.
- Users can switch engines on Connections without restarting anything; `AI_TEXT_PROVIDER` only sets the default.

## Run Locally

Two steps on Windows and macOS:

1. Install Docker Desktop from <https://www.docker.com/products/docker-desktop/> (Windows AMD64, or Mac with
   Apple silicon / Intel chip), open it once and wait for "Engine running".
2. Double-click the start file in the TaskFlow folder:
   - Windows: `Start-TaskFlow.cmd` (`Stop-TaskFlow.cmd` stops it).
   - macOS: `Start-TaskFlow.command` (`Stop-TaskFlow.command` stops it). If macOS says it cannot verify the
     file, right-click it, choose **Open**, then **Open** again; this is needed only the first time.

Both scripts do the same steps (`scripts/start-taskflow.ps1` and `scripts/start-taskflow.sh`): open Docker
Desktop if needed, create the local secrets in `.env` once (`DJANGO_SECRET_KEY`, `SOURCE_TOKEN_ENCRYPTION_KEYS`;
never change the encryption key afterwards, or saved API keys and account tokens can no longer be read), stop
with a clear message when another TaskFlow copy or program holds ports 5173, 8000, 5432 or 6379, build and start
the stack with up to three attempts, wait for the backend and web app, then open <http://127.0.0.1:5173/>. The
first run downloads and builds everything (about 5-10 minutes). Later starts reuse the images and take seconds;
the script rebuilds only when files under `backend/` or `frontend/` have changed since the last successful build
(recorded in `logs/built-version.txt`). Progress and errors are logged to `logs/start-taskflow.log`. Stopping
keeps the data and any installed local add-ons.

Command line:

```powershell
docker compose up --build
```

The backend container waits for PostgreSQL, then runs:

```sh
python manage.py migrate --noinput
```

Celery worker and beat do not run migrations.

Automatic external-source sync defaults to every 60 seconds; manual sync is also
available, subject to provider limits and active-run checks. UI status requests
every 2–3 seconds only query the local app. Each external sync can make multiple
HTTP requests for pages or content; Slack history uses stricter pacing.

The Compose Celery worker defaults to 2 processes (`CELERY_WORKER_CONCURRENCY`)
with BLAS/OpenMP threads limited to 2, a `6g` memory ceiling
(`CELERY_WORKER_MEMORY_LIMIT`), and 4 CPUs (`CELERY_WORKER_CPUS`). This replaces
host-derived 32-process concurrency that exhausted local memory. Docker recovered
and rebuilt successfully; all six containers were running, with PostgreSQL and
Redis healthy. The two-process worker was observed around 3.43 GiB; actual memory
use depends on the workload.

The frontend first requires sign-in or account creation. New accounts start empty;
previous demo data remains attached to its original account and is not shared.
Startup no longer seeds demo records by default. For explicit test-only seeding,
run `docker compose exec backend python manage.py seed_demo` (or set `SEED_DEMO=1`).
Newly seeded demo users have an unusable password; existing users are not modified.

The frontend sends `/api` requests through Vite's same-origin proxy, including
session cookies and CSRF tokens. `localhost` and `127.0.0.1` have separate browser
cookies, so the app redirects `127.0.0.1` to `localhost` before loading; ports 5173
and 5174 on `localhost` share one login. Health and session bootstrap are
public; business endpoints require login. See [authentication and isolation checks](user-isolation.md).

Slack OAuth requires HTTPS. An optional [local HTTPS gateway](local-https.md)
serves the existing app at `https://localhost:5174`, and every callback defaults to
that origin. Start-TaskFlow starts the gateway and opens it once the certificate
from the manual exists. When a connection requires another configured local origin,
the app first opens that origin and asks you to press authorization there,
preserving the OAuth session and state checks. A certificate covering the numeric loopback address
also allows consistent use of `https://127.0.0.1:5174`.

Import processing now exposes persisted status, failure history and retry controls.
Queue delivery is recoverable through Celery Beat or an explicit recovery command.
Task mutations refresh the task board, calendar, Day List and import results.
See [processing and feedback recovery](processing-feedback.md) for the state
model, authenticated endpoints, test results and remaining limitations.

Task deletion offers an eight-second Undo notification at the bottom of the app.
Consecutive deletions stack independently; hovering or keyboard focus pauses each
timer, and notifications survive page navigation. Undo restores the task's original
state and schedule across the board, Day List and Important page. See
[task deletion and undo](task-deletion-undo.md) for behavior and verification.

Time parsing has a fixed before/after evaluation set, per-item time assignment,
explicit deadline/window/date distinctions and review messages for uncertain times.
Manual `.ics` reading bypasses the model and does not automatically update or cancel
existing tasks. See [time correctness and evaluation results](time-correctness.md).
Handled and open edge cases for every user story are listed in [edge cases](edge-cases.md).
The historical rule set passes 32/32 fixed cases, while the historical local GLiNER pipeline passes 17/32. These results predate the Qwen3.5 integration, measure different components, and are not a claim of general email extraction accuracy.

The Docker stack defaults to the API engines: each user picks DeepSeek, OpenAI GPT or Claude on Connections and
brings their own key; images go to that engine too. Two local add-ons are optional and are installed from the same
page, never built into the images:

- Local model (Qwen3.5 on llama.cpp): Connections > Switch engine > Local (private) > Install Qwen3.5.
- Local OCR (EasyOCR + PaddleOCR, CPU-only PyTorch): the same tab > Install local OCR. It downloads about 0.5 GB of
  packages (`backend/requirements-ocr.txt`) plus models.

Both install into the `addons` volume with the same rules (`apps/ai/addons.py`): each step is shown with a progress
bar, downloads are hash-checked and resume after a dropped connection, every install goes into a new folder that is
switched on only after its self-test passes, and a failed install deletes everything it downloaded, so installing
again starts clean. "Remove" deletes it all.
  The cloud deploy has no OCR.

To force the deterministic mock extractor instead:

```powershell
$env:AI_TEXT_PROVIDER="mock"; $env:AI_VISION_PROVIDER="placeholder"; docker compose up --build
```

Pages:

- <http://127.0.0.1:5173/tasks>
- <http://127.0.0.1:5173/calendar>
- <http://127.0.0.1:5173/connections>

Standalone provider spikes:

- `google-api-spike`: Gmail and Google Calendar, port 5050. See [google-api-spike/README.md](../google-api-spike/README.md).
- `slack-api-spike`: Slack OAuth v2, conversations, and recent messages, port 5051. See [slack-api-spike/README.md](../slack-api-spike/README.md).
- `outlook-api-spike`: Microsoft OAuth/MSAL, Outlook mail, and Microsoft Calendar, port 5052. See [outlook-api-spike/README.md](../outlook-api-spike/README.md).

Backend:

- <http://127.0.0.1:8000/api/health/>
- <http://127.0.0.1:8000/api/v1/tasks/>

## Data Model Notes

- `RawItem(connection, event_id)` is the primary idempotency key.
- `content_hash` is indexed but not unique, so separate events with identical content are preserved.
- One `RawItem` may produce many tasks through `ExtractionResult.tasks`.
- `TaskEvidence(task, raw_item)` prevents duplicate evidence rows for the same task/source pair.
- `Task.due_at` is an exact instant; `Task.due_date` is a civil date with no time. A task uses one or the other.
- The first visit suggests the browser's time zone. The confirmed IANA time zone remains fixed until the user changes it in Preferences.
- Changing the time zone changes where existing timed tasks appear on the calendar, not their stored instants. Date-only tasks keep their date. Existing weekly rest rules are archived and must be set again.
- Unzoned source text is interpreted in the saved time zone. The local extractor handles several explicit named zones and common English/Chinese date orders; unclear zones and daylight-saving gaps/folds are marked for review rather than guessed. This is not general natural-language time understanding.
- Recognized structured calendar start and end fields take priority over times mentioned in message text. Zoom meeting polling supplies these fields; Google and Microsoft calendar API polling remain outside the current main-app adapters.

## Local Commands

Backend:

```powershell
pip install -r backend\requirements.txt -r backend\requirements-sources.txt
.\.venv\Scripts\python.exe backend\manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py seed_demo
.\.venv\Scripts\python.exe backend\manage.py seed_showcase --user-id ID   # sample Gmail/Outlook/Slack/Zoom messages for a real account, extracted by the configured engine; --remove deletes them
.\.venv\Scripts\python.exe -m pytest backend
```

Local AI dependencies:

Apple Silicon native Qwen3.5 uses `requirements-qwen.txt`. Docker, Windows, and Linux use the llama.cpp add-on installed from the app and need no additional Qwen Python packages.

```powershell
pip install -r backend\requirements-qwen.txt
pip install -r backend\requirements-ocr.txt
```

OCR defaults to the hybrid provider, combining EasyOCR and PaddleOCR. English content can use EasyOCR, while Chinese or mixed-language content can use PaddleOCR with PP-OCRv5 through ONNX Runtime.

```text
AI_VISION_PROVIDER=hybrid_ocr
AI_PADDLEOCR_MODEL=PP-OCRv5
AI_PADDLEOCR_ENGINE=onnxruntime
```

GLiNER remains available only as an optional compatibility provider:

```powershell
pip install -r backend\requirements-gliner.txt
```

Frontend:

```powershell
cd frontend
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
```

## Mock Event Example

Use an existing `connection_id` from `GET /api/v1/connections/`.
The example also requires an authenticated session and its CSRF token; anonymous
requests are rejected. See the authentication guide for session setup.

```powershell
Invoke-RestMethod -Method Post http://localhost:8000/api/v1/mock/events/ `
  -ContentType "application/json" `
  -Body '{
    "event_id": "manual-mock-001",
    "provider": "gmail",
    "connection_id": 1,
    "event_type": "message",
    "external_id": "manual-mock-001",
    "conversation_id": "manual-thread",
    "occurred_at": "2026-09-01T08:00:00Z",
    "author": {"email": "lead@example.local"},
    "recipients": [{"email": "demo@example.local"}],
    "subject": "Urgent launch checklist due 2026-09-03T10:00:00+00:00",
    "text": "Please prepare the launch checklist by 2026-09-03T10:00:00+00:00. This is urgent.",
    "attachments": [],
    "permalink": "https://example.local/manual-mock-001",
    "raw_payload": {"demo": true}
  }'
```

## Automatic task priority and email filtering

Task APIs compute priority at read time so existing tasks move between lanes as deadlines approach. Explicit AI urgency wins, then an explicit low-importance assessment keeps a task Normal. Otherwise: no deadline or more than 72 hours remaining is Normal; more than 24 and at most 72 hours is High; at most 24 hours (including overdue) is Urgent. A date-only deadline ends at the next midnight in the user's planning timezone. Scheduled tasks without a deadline use their start time. Completed/dismissed tasks use their completion/update time rather than continuing to escalate. Default Normal is not treated as an explicit low-importance assessment.

Tasks, calendar and import detail refresh local status every minute. Editing a schedule does not save its computed priority as a permanent urgency flag. With local providers, AI importance comes from explicit language signals; with DeepSeek, the model's own importance judgment is used.

Email filtering is a rule-based gate in `ModelRouter`, after the source is saved and before a non-LLM extractor is invoked. It applies to providers such as GLiNER and mock; LLM providers such as Qwen3.5 and DeepSeek receive the message and judge relevance themselves. Filtered content is never sent to the extraction provider. Clear promotions, bulk digests, verification codes and account security notifications do not create tasks; bills and personal assignments remain eligible. Original email records are retained, and filtered imports show the reason. Filtering uses conservative signals and may leave ambiguous mail for review. Existing untouched, unfinished AI tasks can be reversibly dismissed with `python manage.py dismiss_filtered_email_tasks --user-id ID` (preview) and `--apply`; modified/completed tasks and mixed-source evidence are protected.

## Troubleshooting

- If `docker` is not recognized, install Docker Desktop and restart the shell.
- If `npm` is blocked by PowerShell policy, use `npm.cmd`.
- If backend commands hang while PostgreSQL is unavailable, set `POSTGRES_CONNECT_TIMEOUT=5`.
- If CORS fails, confirm `CORS_ALLOWED_ORIGINS` includes the frontend origin.
- Development uploads are local-only, limited by `UPLOAD_MAX_BYTES` and `UPLOAD_ALLOWED_MIME_TYPES`; this is not a production storage design.

## Stop Services

Double-click on Windows:

```text
Stop-TaskFlow.cmd
```

Command line:

```powershell
docker compose down
```

This stops containers without deleting the named PostgreSQL volume.
