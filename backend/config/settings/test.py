from .base import *  # noqa: F401,F403

DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CELERY_TASK_ALWAYS_EAGER = True
AI_TEXT_PROVIDER = "mock"
AI_TEXT_MODEL = "mock-text-extractor-v1"
AI_VISION_PROVIDER = "placeholder"
DEEPSEEK_API_KEY = OPENAI_API_KEY = ANTHROPIC_API_KEY = ""  # Tests mock every API; they never spend credit.
DATABASES["default"]["NAME"] = env("POSTGRES_TEST_DB", "tasks_test")  # noqa: F405

# Tests never inherit operator OAuth credentials from the development environment.
GOOGLE_OAUTH_CLIENT_ID = GOOGLE_OAUTH_CLIENT_SECRET = ""
MICROSOFT_OAUTH_CLIENT_ID = MICROSOFT_OAUTH_CLIENT_SECRET = ""
MICROSOFT_OAUTH_TENANT_ID = "common"
SLACK_CLIENT_ID = SLACK_CLIENT_SECRET = ""
ZOOM_OAUTH_CLIENT_ID = ZOOM_OAUTH_CLIENT_SECRET = ""
SOURCE_TOKEN_ENCRYPTION_KEYS = []
