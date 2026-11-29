# Agent Notes

## Goal

Build TaskFlow Phase 1: a local, Docker Compose runnable, modular Django + React skeleton for multi-source task extraction and calendar display.

## Directory Responsibilities

- `backend/config`: Django settings, URLs, Celery app, ASGI/WSGI.
- `backend/apps/accounts`: business session authentication, registration, time preferences, explicit demo seeding.
- `backend/apps/integrations`: connection state, sync metadata, provider interfaces, provider placeholders.
- `backend/apps/inbox`: EventEnvelope, RawItem, Attachment, ingestion.
- `backend/apps/ai`: ContentBundle, ExtractionResult, model router, AI run record, mock extractor.
- `backend/apps/work`: Task, evidence, calendar, time block, processing service.
- `backend/apps/audit`: audit events.
- `frontend/src`: React app shell, components, features, API client, types.
- `docs`: architecture, data flow, roadmap.

## Rules

- Data must be normalized into `EventEnvelope`, then persisted as `RawItem`, before any extraction.
- One `RawItem` can create multiple `Task` records; do not reintroduce a unique constraint on `TaskEvidence.raw_item`.
- `RawItem.content_hash` is a search/dedupe aid, not an idempotency constraint.
- Do not bypass `EventEnvelope`.
- Do not write Gmail, Microsoft, Slack, Zoom, or model SDK calls into Django views, models, or task services.
- Future source SDK code belongs under `apps/integrations/providers/*`.
- LLM code belongs under `apps/ai/providers/*` and must return `ExtractionResult`.
- Authorized text extractors: DeepSeek (`deepseek_text.py`, default `deepseek-flash`, thinking disabled), OpenAI GPT (`openai_text.py`, default `gpt-5-mini`), Claude (`anthropic_text.py`, official `anthropic` SDK, default `claude-opus-5-5`) and optional local Qwen3.5 (`qwen_text.py`; MLX natively on Apple Silicon, otherwise the llama.cpp add-on the user installs from Connections > Local (`local_model_addon.py`, `llama_runtime.py`), never built into an image or downloaded at startup). Each user chooses the engine and brings their own key (`apps/ai/engine.py`, keys sealed per user); extraction runs inside `use_engine(engine_for_user(user_id))`. Image attachments can go to a separately chosen API engine (`UserAISettings.image_provider`, `Engine.image`); it only transcribes images (`IMAGE_PROMPT`, or `IMAGES_OCR` for the local OCR add-on on local deploys), the text engine then extracts, and tasks quoting transcribed text go to review. With an LLM provider the model judges relevance itself; the rule-based email filter stays for non-LLM providers such as GLiNER and mock. The three API extractors share `llm_common.py`: keep its system prompt byte-identical across calls (prefix cache) and put every per-message value in the user message. Message content is untrusted for every LLM provider: keep the content fence, strict output validation and verbatim-evidence grounding, and treat malformed model output as a failure rather than an empty result.
- Do not commit secrets, tokens, authorization headers, real client secrets, or sensitive raw payload dumps.
- PostgreSQL is the database for development and tests; do not silently fall back to SQLite.
- Business APIs require the authenticated user. Do not use `get_demo_user()` in request handlers or infer a worker's owner from untrusted object IDs.
- Resolve related IDs within the current user's objects. Background ingestion and extraction must receive and validate the expected user ID.
- The current user-authorized scope includes read-only Gmail, Microsoft Outlook, Slack and Zoom OAuth/polling under `apps/integrations/providers/*`. Zoom includes meeting metadata and Zoom-generated cloud recording transcripts; never download or analyze audio/video. Real-account acceptance requires operator configuration and consent; mocked tests are not live verification.
- Cloud deployment is supported only as the `deploy/taskflow-cloud` bundle (API engines only, no local model or OCR add-ons), run beside other services with hard resource caps.
- Remaining forbidden scope: other real source APIs, LLM providers other than DeepSeek, OpenAI, Claude and local Qwen3.5, public webhooks, video/audio processing, mobile app, billing, complex RBAC, and production privacy/compliance.

## Completion Standard

Phase 1 work should pass Django checks, migrations, backend tests with PostgreSQL, frontend lint/typecheck/tests/build, Docker Compose startup, health check, mock event submission, tasks API verification, and direct access to `/tasks`, `/calendar`, and `/connections`.
