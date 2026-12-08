import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

from crm.tls import configure_system_ca

configure_system_ca()

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
PRODUCTION = os.environ.get("DJANGO_PRODUCTION", "0") == "1"
if PRODUCTION and DEBUG:
    raise ImproperlyConfigured("Produção exige DJANGO_DEBUG=0.")
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("Defina DJANGO_SECRET_KEY com pelo menos 50 caracteres aleatórios.")

ALLOWED_HOSTS = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if host.strip()]
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
if PRODUCTION and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Configure hosts explícitos para produção.")
CSRF_TRUSTED_ORIGINS = [origin.strip() for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()]
if RENDER_EXTERNAL_HOSTNAME:
    CSRF_TRUSTED_ORIGINS.append("https://" + RENDER_EXTERNAL_HOSTNAME)
if PRODUCTION and any(not origin.startswith("https://") for origin in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured("Origens CSRF de produção precisam usar HTTPS.")
# Render termina TLS no proxy. Fora dele, não confie no cabeçalho enviado pelo cliente.
if os.environ.get("RENDER") == "true":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "crm.apps.CrmConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if PRODUCTION:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "crm_request_cache"}}
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "crm.context.brand_links",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql",
    "NAME": os.environ.get("MYSQL_DATABASE", "mais_mulher"),
    "USER": os.environ.get("MYSQL_USER", "mais_mulher"),
    "PASSWORD": os.environ.get("MYSQL_PASSWORD", ""),
    "HOST": os.environ.get("MYSQL_HOST", "127.0.0.1"),
    "PORT": os.environ.get("MYSQL_PORT", "3306"),
    "OPTIONS": {
        "charset": "utf8mb4",
        "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        "isolation_level": "read committed",
    },
}}
DATABASES["default"]["CONN_MAX_AGE"] = 60 if PRODUCTION else 0
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DATABASES["default"]["OPTIONS"]["connect_timeout"] = 5
MYSQL_SSL_CA = os.environ.get("MYSQL_SSL_CA", "").strip()
if MYSQL_SSL_CA:
    if not Path(MYSQL_SSL_CA).is_file():
        raise ImproperlyConfigured("O certificado CA do MySQL não está disponível.")
    DATABASES["default"]["OPTIONS"]["ssl"] = {"ca": MYSQL_SSL_CA}
    DATABASES["default"]["OPTIONS"]["ssl_mode"] = "VERIFY_IDENTITY"
postgres_url = os.environ.get("DATABASE_URL", "").strip()
if postgres_url:
    try:
        parts = urlsplit(postgres_url)
        options = parse_qs(parts.query)
        if (parts.scheme not in {"postgres", "postgresql"} or not parts.hostname or not parts.username
                or not parts.password or not parts.path.strip("/") or parts.fragment or options.keys() - {"sslmode"}):
            raise ValueError
        sslmode, = options.get("sslmode", ["require"])
        if sslmode not in {"require", "verify-ca", "verify-full"}:
            raise ValueError
        DATABASES["default"].update(
            ENGINE="django.db.backends.postgresql", NAME=unquote(parts.path.lstrip("/")),
            USER=unquote(parts.username), PASSWORD=unquote(parts.password),
            HOST=parts.hostname, PORT=parts.port or 5432,
            OPTIONS={"connect_timeout": 5, "sslmode": sslmode},
        )
    except ValueError:
        raise ImproperlyConfigured("Configure DATABASE_URL com uma URL PostgreSQL válida e TLS.") from None
elif not DEBUG and not DATABASES["default"]["PASSWORD"]:
    raise ImproperlyConfigured("Defina MYSQL_PASSWORD ou DATABASE_URL para executar fora do desenvolvimento.")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Maceio"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

MAIS_MULHER_INSTAGRAM_URL = "https://www.instagram.com/maismulhercosmeticos_br/"
MAIS_MULHER_STORE_URL = "https://www.maismulhercosmeticos.com.br/"
WHATSAPP_ENABLE_SEND = os.environ.get("WHATSAPP_ENABLE_SEND", "0") == "1"
WHATSAPP_SIMULATION_ONLY = os.environ.get("WHATSAPP_SIMULATION_ONLY", "0") == "1"
WHATSAPP_DISPATCH_INTERVAL_SECONDS = max(60, int(os.environ.get("WHATSAPP_DISPATCH_INTERVAL_SECONDS", "60")))
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_DISPLAY_NUMBER = os.environ.get("WHATSAPP_DISPLAY_NUMBER", "")
WHATSAPP_ACCESS_TOKEN = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_API_VERSION = os.environ.get("WHATSAPP_API_VERSION", "v27.0")
EVOLUTION_TEST_ENABLED = os.environ.get("EVOLUTION_TEST_ENABLED", "0") == "1"
EVOLUTION_HOSTED_PAIRING_ENABLED = os.environ.get("EVOLUTION_HOSTED_PAIRING_ENABLED", "0") == "1"
EVOLUTION_HOSTED_MANUAL_SEND_ENABLED = os.environ.get("EVOLUTION_HOSTED_MANUAL_SEND_ENABLED", "0") == "1"
EVOLUTION_MANUAL_QUEUE_ENABLED = os.environ.get("EVOLUTION_MANUAL_QUEUE_ENABLED", "0") == "1"
EVOLUTION_ALLOW_FAILED_MANUAL_RETRY = os.environ.get("EVOLUTION_ALLOW_FAILED_MANUAL_RETRY", "0") == "1"
EVOLUTION_API_URL = os.environ.get("EVOLUTION_API_URL", "").strip()
EVOLUTION_API_KEY = os.environ.get("EVOLUTION_API_KEY", "").strip()
EVOLUTION_INSTANCE = os.environ.get("EVOLUTION_INSTANCE", "").strip()
WHATSAPP_SENDER_NUMBER = os.environ.get("WHATSAPP_SENDER_NUMBER", "").strip()
EVOLUTION_TEST_NUMBERS = {
    number.strip() for number in os.environ.get("EVOLUTION_TEST_NUMBERS", "").split(",") if number.strip()
}

# A hospedagem inicial é de homologação: nenhuma variável isolada libera envios.
WHATSAPP_LOCAL_TOOLS_ALLOWED = DEBUG and not PRODUCTION
if PRODUCTION:
    EVOLUTION_TEST_ENABLED = False
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
