import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "apps.accounts",
    "apps.integrations",
    "apps.inbox",
    "apps.work",
    "apps.ai",
    "apps.audit",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.PrivateApiResponseMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "tasks"),
        "USER": env("POSTGRES_USER", "tasks"),
        "PASSWORD": env("POSTGRES_PASSWORD", "tasks_dev_password"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "OPTIONS": {"connect_timeout": int(env("POSTGRES_CONNECT_TIMEOUT", "5"))},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.BusinessSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_RATES": {"auth_attempt": "20/min", "source_authorize": "10/min", "source_sync": "20/min"},
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
}

CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173",
)
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", ",".join(CORS_ALLOWED_ORIGINS))
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", not DEBUG)
# Cloud deploy: TLS ends at Caddy. Trust its scheme header, and take the client IP from
# X-Forwarded-For past the proxy hops it adds, so login throttling is per client, not per proxy.
if env_bool("DJANGO_BEHIND_HTTPS_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    REST_FRAMEWORK["NUM_PROXIES"] = int(env("DJANGO_NUM_PROXIES", "2"))

CELERY_BROKER_URL = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_TIMEOUT = 3
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_TRANSPORT_OPTIONS = {"socket_connect_timeout": 3, "socket_timeout": 3}
IMPORT_PROCESSING_LEASE_SECONDS = 1200
IMPORT_QUEUE_STALE_SECONDS = 300
CELERY_BEAT_SCHEDULE = {
    "recover-import-delivery": {"task": "apps.inbox.tasks.recover_import_delivery", "schedule": 30.0},
    "recover-source-syncs": {"task": "apps.integrations.tasks.recover_source_syncs", "schedule": 30.0},
}

AI_TEXT_PROVIDER = env("AI_TEXT_PROVIDER", "deepseek")
AI_TEXT_MODEL = env("AI_TEXT_MODEL", "mock-text-extractor-v1")
AI_GLINER_MODEL = env("AI_GLINER_MODEL", "urchade/gliner_small-v2.1")
AI_GLINER_DEVICE = env("AI_GLINER_DEVICE", "cpu")
AI_GLINER_THRESHOLD = float(env("AI_GLINER_THRESHOLD", "0.4"))
AI_QWEN_BACKEND = env("AI_QWEN_BACKEND", "auto").lower()

AI_QWEN_MLX_MODEL = env(
    "AI_QWEN_MLX_MODEL",
    env("AI_QWEN_MODEL", "mlx-community/Qwen3.5-4B-MLX-4bit"),
)

# The local model add-on (Qwen3.5 on llama.cpp, installed from the app; see apps.ai.local_model_addon).
LOCAL_MODEL_DIR = env("LOCAL_MODEL_DIR", str(BASE_DIR / ".local-model"))
AI_LOCAL_MODEL_THREADS = int(env("AI_LOCAL_MODEL_THREADS", "4"))
AI_LOCAL_MODEL_CONTEXT = int(env("AI_LOCAL_MODEL_CONTEXT", "8192"))

AI_QWEN_MAX_TOKENS = int(env("AI_QWEN_MAX_TOKENS", "500"))
AI_QWEN_TEMPERATURE = float(env("AI_QWEN_TEMPERATURE", "0.0"))
AI_VISION_PROVIDER = env("AI_VISION_PROVIDER", "placeholder")
AI_VISION_MODEL = env("AI_VISION_MODEL", "easyocr-en")
AI_EASYOCR_LANGS = env_list("AI_EASYOCR_LANGS", "en")
AI_EASYOCR_GPU = env_bool("AI_EASYOCR_GPU", False)
AI_EASYOCR_THRESHOLD = float(env("AI_EASYOCR_THRESHOLD", "0.3"))
AI_DEEPSEEK_MODEL = env("AI_DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_API_KEY = env("DEEPSEEK_API_KEY", "").strip()
AI_OPENAI_MODEL = env("AI_OPENAI_MODEL", "gpt-5-mini")
OPENAI_API_KEY = env("OPENAI_API_KEY", "").strip()
AI_ANTHROPIC_MODEL = env("AI_ANTHROPIC_MODEL", "claude-opus-5-5")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", "").strip()
# The local model is optional: users install it from Connections > Local (off in the cloud deploy).
AI_LOCAL_MODEL_ENABLED = env_bool("AI_LOCAL_MODEL_ENABLED", True)

AI_PADDLEOCR_LANG = env("AI_PADDLEOCR_LANG", "ch")
AI_PADDLEOCR_MODEL = env("AI_PADDLEOCR_MODEL", "PP-OCRv5")
AI_PADDLEOCR_DEVICE = env("AI_PADDLEOCR_DEVICE", "cpu")
AI_PADDLEOCR_ENGINE = env("AI_PADDLEOCR_ENGINE", "onnxruntime")
# Where the optional local OCR add-on is installed from the app (a Docker volume in local deploys).
OCR_ADDON_DIR = env("OCR_ADDON_DIR", str(BASE_DIR / ".ocr-addon"))
AI_PADDLEOCR_THRESHOLD = float(env("AI_PADDLEOCR_THRESHOLD", "0.3"))
AI_HYBRID_OCR_ENGLISH_THRESHOLD = float(env("AI_HYBRID_OCR_ENGLISH_THRESHOLD", "0.65"))

MEDIA_ROOT = env("MEDIA_ROOT", str(BASE_DIR / "media"))
# Bounded attachment fetch/upload: each PDF/image attachment counts against this ceiling.
ATTACHMENT_MAX_BYTES = int(env("ATTACHMENT_MAX_BYTES", str(8 * 1024 * 1024)))

DEMO_USERNAME = env("DEMO_USERNAME", "demo")
UPLOAD_MAX_BYTES = int(env("UPLOAD_MAX_BYTES", "10485760"))
UPLOAD_ALLOWED_MIME_TYPES = env_list(
    "UPLOAD_ALLOWED_MIME_TYPES",
    "image/png,image/jpeg,application/pdf,text/plain",
)

GOOGLE_OAUTH_CLIENT_ID = env("GOOGLE_OAUTH_CLIENT_ID", "")
GOOGLE_OAUTH_CLIENT_SECRET = env("GOOGLE_OAUTH_CLIENT_SECRET", "")
SOURCE_TOKEN_ENCRYPTION_KEYS = env_list("SOURCE_TOKEN_ENCRYPTION_KEYS")
SOURCE_OAUTH_REDIRECT_URI = env("SOURCE_OAUTH_REDIRECT_URI", "https://localhost:5174/api/v1/oauth/gmail/callback/")
SOURCE_SYNC_INTERVAL_SECONDS = max(60, int(env("SOURCE_SYNC_INTERVAL_SECONDS", "60")))
SOURCE_SYNC_PAGES_PER_RUN = max(1, min(10, int(env("SOURCE_SYNC_PAGES_PER_RUN", "5"))))
GMAIL_INITIAL_SYNC_DAYS = max(1, min(30, int(env("GMAIL_INITIAL_SYNC_DAYS", "7"))))
MICROSOFT_OAUTH_CLIENT_ID = env("MICROSOFT_OAUTH_CLIENT_ID", "")
MICROSOFT_OAUTH_CLIENT_SECRET = env("MICROSOFT_OAUTH_CLIENT_SECRET", "")
SLACK_CLIENT_ID = env("SLACK_CLIENT_ID", "")
SLACK_CLIENT_SECRET = env("SLACK_CLIENT_SECRET", "")
ZOOM_CLIENT_ID = env("ZOOM_CLIENT_ID", "")
ZOOM_CLIENT_SECRET = env("ZOOM_CLIENT_SECRET", "")

# Each provider callback is independently registered; preserve Gmail's original name.
MICROSOFT_OAUTH_TENANT_ID = env("MICROSOFT_OAUTH_TENANT_ID", "common")
OUTLOOK_OAUTH_REDIRECT_URI = env("OUTLOOK_OAUTH_REDIRECT_URI", "https://localhost:5174/api/v1/oauth/outlook/callback/")
SLACK_OAUTH_REDIRECT_URI = env("SLACK_OAUTH_REDIRECT_URI", "https://localhost:5174/api/v1/oauth/slack/callback/")
ZOOM_OAUTH_CLIENT_ID = env("ZOOM_OAUTH_CLIENT_ID", ZOOM_CLIENT_ID)
ZOOM_OAUTH_CLIENT_SECRET = env("ZOOM_OAUTH_CLIENT_SECRET", ZOOM_CLIENT_SECRET)
# Unset or blank: a public (PKCE) client exactly when no Client Secret is configured, so a
# confidential app set up with ID + secret (the manual) works without a separate flag.
ZOOM_OAUTH_PUBLIC_CLIENT = (env_bool("ZOOM_OAUTH_PUBLIC_CLIENT") if env("ZOOM_OAUTH_PUBLIC_CLIENT", "").strip()
                            else not ZOOM_OAUTH_CLIENT_SECRET)
ZOOM_OAUTH_REDIRECT_URI = env("ZOOM_OAUTH_REDIRECT_URI", "https://localhost:5174/api/v1/oauth/zoom/callback/")
SOURCE_INITIAL_SYNC_DAYS = max(1, min(30, int(env("SOURCE_INITIAL_SYNC_DAYS", "7"))))

LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "filters": {"oauth_query": {"()": "apps.integrations.logging.OAuthQueryFilter"}},
    "handlers": {"source_console": {"class": "logging.StreamHandler", "filters": ["oauth_query"]}},
    "loggers": {
        "django.server": {"handlers": ["source_console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["source_console"], "level": "WARNING", "propagate": False},
        "requests_oauthlib": {"handlers": [], "level": "CRITICAL", "propagate": False},
        "oauthlib": {"handlers": [], "level": "CRITICAL", "propagate": False},
    },
}
