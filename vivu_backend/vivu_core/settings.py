"""
Django settings for Vi Vu project.
Minimal production-ready configuration with PostgreSQL by default.
"""

import os
from pathlib import Path
from datetime import timedelta
from dotenv import load_dotenv

# Build paths
BASE_DIR = Path(__file__).resolve().parent.parent  # vivu_backend/
PROJECT_ROOT = BASE_DIR.parent  # TRAVEL_PLANNER/
FRONTEND_DIR = PROJECT_ROOT / 'vivu_frontend'  # vivu_frontend/

# Add backend directories to Python path for imports
import sys
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Load environment variables from .env file
# Try loading with UTF-8 first, fallback to other encodings if needed
try:
    load_dotenv(PROJECT_ROOT / '.env', encoding='utf-8-sig')  # Load from project root
except (UnicodeDecodeError, Exception):
    # If UTF-8 fails, try with error handling
    try:
        load_dotenv(PROJECT_ROOT / '.env', encoding='latin-1')
    except Exception:
        pass  # Continue if .env can't be loaded

try:
    load_dotenv(BASE_DIR / '.env', encoding='utf-8-sig')  # Also try vivu_backend/.env (fallback)
except (UnicodeDecodeError, Exception):
    try:
        load_dotenv(BASE_DIR / '.env', encoding='latin-1')
    except Exception:
        pass

# Security
DEBUG = os.getenv('DEBUG', 'False') == 'True'
TOOL_TIMEOUT_SECONDS = 5
ASSISTANT_LLM_TIMEOUT_SECONDS = float(os.getenv('ASSISTANT_LLM_TIMEOUT_SECONDS', '15'))
PLANNER_LLM_TIMEOUT_SECONDS = float(os.getenv('PLANNER_LLM_TIMEOUT_SECONDS', '25'))
PLANNER_LLM_TOTAL_BUDGET_SECONDS = float(os.getenv('PLANNER_LLM_TOTAL_BUDGET_SECONDS', '24.0'))
PLANNER_DEFAULT_MAX_DAYS = max(1, int(os.getenv('PLANNER_DEFAULT_MAX_DAYS', '7')))
PLANNER_HARD_MAX_DAYS = max(PLANNER_DEFAULT_MAX_DAYS, int(os.getenv('PLANNER_HARD_MAX_DAYS', '14')))
TEST_RUNNER = 'vivu_core.test_runner.OfflineDiscoverRunner'
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', '')
if not SECRET_KEY or SECRET_KEY in {'your_django_secret_key_here', 'change_me_in_production'}:
    if DEBUG:
        SECRET_KEY = 'django-insecure-dev-key-CHANGE-IN-PRODUCTION'
    else:
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured('Set DJANGO_SECRET_KEY before starting with DEBUG=False.')
# Allowed hosts: include LAN IP by default for local network access
# Django 4.0+ supports wildcard patterns starting with dot (.*) or asterisk (*)
allowed_hosts_default = 'localhost,127.0.0.1,192.168.1.3,testserver'
if DEBUG:
    # In debug mode, allow all ngrok domains
    allowed_hosts_default += ',.ngrok-free.app,.ngrok.io'
ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', allowed_hosts_default).split(',')
SECURE_SSL_REDIRECT = os.getenv('DJANGO_SECURE_SSL_REDIRECT', 'False') == 'True'
SESSION_COOKIE_SECURE = os.getenv('DJANGO_SESSION_COOKIE_SECURE', 'False') == 'True'
CSRF_COOKIE_SECURE = os.getenv('DJANGO_CSRF_COOKIE_SECURE', 'False') == 'True'
SECURE_HSTS_SECONDS = int(os.getenv('DJANGO_SECURE_HSTS_SECONDS', '0'))
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
GEOAPIFY_API_KEY = os.getenv('GEOAPIFY_API_KEY', '').strip()

# CSRF Trusted Origins (required for POST/CSRF over HTTPS domains like ngrok)
# Note: Django supports wildcard patterns for CSRF_TRUSTED_ORIGINS
CSRF_TRUSTED_ORIGINS = os.getenv(
    'CSRF_TRUSTED_ORIGINS',
    'https://*.ngrok-free.app,https://*.ngrok.io,http://localhost:8000,http://127.0.0.1:8000'
).split(',')

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Third-party
    'rest_framework',
    'rest_framework_simplejwt',
    'corsheaders',
    'drf_spectacular',
    
    # Local apps
    'apps.users',
    'apps.places',
    'apps.itineraries',
    'apps.analytics',
    'apps.api',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'vivu_core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
            FRONTEND_DIR / 'templates',  # Frontend templates
            BASE_DIR / 'templates',  # Backend templates (admin, etc.) - keep for admin
        ],
        'APP_DIRS': True,  # Also search in app templates directories
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'vivu_core.context_processors.map_config',
            ],
        },
    },
]

WSGI_APPLICATION = 'vivu_core.wsgi.application'

# Database - PostgreSQL by default, SQLite only for controlled migration utilities.
DATABASE_ENGINE = os.getenv('DATABASE_ENGINE', 'django.db.backends.postgresql')
SQLITE_DB_PATH = os.getenv('SQLITE_DB_PATH', str(BASE_DIR / 'vivudb.sqlite3'))

if DATABASE_ENGINE == 'django.db.backends.sqlite3':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': SQLITE_DB_PATH,
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DATABASE_NAME', os.getenv('POSTGRES_DB', 'vivu')),
            'USER': os.getenv('DATABASE_USER', os.getenv('POSTGRES_USER', 'vivu')),
            'PASSWORD': os.getenv('DATABASE_PASSWORD', os.getenv('POSTGRES_PASSWORD', '')),
            'HOST': os.getenv('DATABASE_HOST', 'localhost'),
            'PORT': os.getenv('DATABASE_PORT', '5432'),
            'CONN_MAX_AGE': int(os.getenv('DATABASE_CONN_MAX_AGE', '60')),
            'OPTIONS': {
                'client_encoding': 'UTF8',
            },
        }
    }

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 6},
    },
]

# Custom user model
AUTH_USER_MODEL = 'users.NguoiDung'

# Internationalization
LANGUAGE_CODE = 'vi'
TIME_ZONE = 'Asia/Ho_Chi_Minh'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATIC_ROOT = PROJECT_ROOT / 'staticfiles'
STATIC_ROOT.mkdir(parents=True, exist_ok=True)
STATICFILES_DIRS = [
    FRONTEND_DIR / 'static',
]
STATICFILES_STORAGE = os.getenv(
    'DJANGO_STATICFILES_STORAGE',
    'whitenoise.storage.CompressedManifestStaticFilesStorage',
)

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Auth redirects
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

# REST Framework configuration will be set after Redis check
# (See bottom of file for REST_FRAMEWORK settings)

# JWT Settings
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=2),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': False,
}

# CORS
# Allow all origins in development for ngrok testing
CORS_ALLOW_ALL_ORIGINS = os.getenv('CORS_ALLOW_ALL_ORIGINS', 'True') == 'True' if DEBUG else False
if not CORS_ALLOW_ALL_ORIGINS:
    CORS_ALLOWED_ORIGINS = os.getenv(
        'CORS_ALLOWED_ORIGINS',
        'http://localhost:3000,http://localhost:8501,https://*.ngrok-free.app,https://*.ngrok.io'
    ).split(',')
CORS_ALLOW_CREDENTIALS = True

# API Documentation
SPECTACULAR_SETTINGS = {
    'TITLE': 'Vi Vu API',
    'DESCRIPTION': 'Vietnamese Travel Planning Platform API',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
}

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': os.getenv('DJANGO_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'apps': {
            'handlers': ['console'],
            'level': 'DEBUG',
            'propagate': False,
        },
    },
}

# AI/ML Integration (Optional - for future use)
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY', '')
GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')  # Default to openai/gpt-oss-120b for Groq (with prefix)
# OpenAI default model
MODEL = os.getenv('MODEL', 'gpt-4o-mini')  # Default to gpt-4o-mini for OpenAI
LANGCHAIN_API_KEY = os.getenv('LANGCHAIN_API_KEY', '')
GOOGLE_API_KEY = os.getenv('GOOGLE_API_KEY', os.getenv('GOOGLE_MAPS_API_KEY', ''))
GOOGLE_MAPS_API_KEY = GOOGLE_API_KEY
CHROMA_PERSIST_DIRECTORY = os.getenv(
    'CHROMA_PERSIST_DIRECTORY',
    str(BASE_DIR / 'vector_db'),
)

# OpenRouteService API - For geocoding and routing
OPENROUTE_API_KEY = os.getenv('OPENROUTE_API_KEY', '')

# VietMap API - For geocoding and routing (preferred for Vietnam addresses)
# Get API key at: https://maps.vietmap.vn/ or contact: maps.info@vietmap.vn
VIETMAP_API_KEY = os.getenv('VIETMAP_API_KEY', '')

# Travelpayouts API (Optional - for flight and hotel prices)
TRAVELPAYOUTS_TOKEN = os.getenv('TRAVELPAYOUTS_TOKEN', '')

# FlightAPI.io (Optional - for flight prices)
FLIGHTAPI_KEY = os.getenv('FLIGHTAPI_KEY', '')

# OpenSky Network API (Optional - for flight tracking)
# OAuth2 Credentials (Preferred - Recommended)
OPENSKY_CLIENT_ID = os.getenv('OPENSKY_CLIENT_ID', '')
OPENSKY_CLIENT_SECRET = os.getenv('OPENSKY_CLIENT_SECRET', '')
# Basic Auth Credentials (Fallback)
OPENSKY_USERNAME = os.getenv('OPENSKY_USERNAME', '')
OPENSKY_PASSWORD = os.getenv('OPENSKY_PASSWORD', '')

# Tavily API (Optional - for web search and data enrichment)
TAVILY_API_KEY = os.getenv('TAVILY_API_KEY', '')

# SerpAPI (Optional - for Google Flights, Hotels, Restaurants search)
SERPAPI_API_KEY = os.getenv('SERPAPI_API_KEY', '')

# Search Quota & Live Search Guardrails
TAVILY_DAILY_CAP = int(os.getenv('TAVILY_DAILY_CAP', '25'))
SERPAPI_DAILY_CAP = int(os.getenv('SERPAPI_DAILY_CAP', '6'))
SERPAPI_RESERVED_PRICING_CALLS = int(os.getenv('SERPAPI_RESERVED_PRICING_CALLS', '2'))
VIVU_DISABLE_LIVE_SEARCH = os.getenv('VIVU_DISABLE_LIVE_SEARCH', '').strip() == '1'

# Vector DB (Optional - for RAG)
VECTOR_DB_PATH = CHROMA_PERSIST_DIRECTORY
CHROMA_EMBEDDING_MODEL = os.getenv('CHROMA_EMBEDDING_MODEL', 'intfloat/multilingual-e5-small')
QDRANT_URL = os.getenv('QDRANT_URL', '').strip()
QDRANT_API_KEY = os.getenv('QDRANT_API_KEY', '').strip()
QDRANT_COLLECTION = os.getenv('QDRANT_COLLECTION', 'vietnam_places_e5_small').strip() or 'vietnam_places_e5_small'

# Redis Cache Configuration
# Redis is used for caching API results and session storage
# If Redis is not available, Django will fallback to in-memory cache
REDIS_URL = os.getenv('REDIS_URL', '').strip()
REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')
REDIS_PORT = int(os.getenv('REDIS_PORT', 6379))
REDIS_DB = int(os.getenv('REDIS_DB', 0))
REDIS_PASSWORD = os.getenv('REDIS_PASSWORD', None)

# Django Cache Configuration
import logging
logger = logging.getLogger(__name__)

redis_url = REDIS_URL
redis_available = False
if REDIS_URL and os.getenv("VIVU_OFFLINE_TESTS") != "1":
    try:
        import django_redis
        import redis

        test_client = redis.from_url(
            REDIS_URL,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        test_client.ping()
        redis_available = True
        test_client.close()
        logger.info("✅ Redis server is available via REDIS_URL")
    except Exception as e:
        logger.warning(f"⚠️  Redis server not available ({e}), using in-memory cache")
        redis_available = False

if redis_available:
    try:
        import django_redis
        
        CACHES = {
            'default': {
                'BACKEND': 'django_redis.cache.RedisCache',
                'LOCATION': redis_url,
                'OPTIONS': {
                    'CLIENT_CLASS': 'django_redis.client.DefaultClient',
                    # Ignore connection exceptions (like memcached behavior)
                    # Cache operations will fail silently if Redis is unavailable
                    'IGNORE_EXCEPTIONS': True,
                    # Connection pool settings
                    'CONNECTION_POOL_KWARGS': {
                        'max_connections': 50,
                        'retry_on_timeout': True,
                        'socket_connect_timeout': 5,
                        'socket_timeout': 5,
                    },
                    # Socket timeouts (alternative to CONNECTION_POOL_KWARGS)
                    'SOCKET_CONNECT_TIMEOUT': 5,  # seconds
                    'SOCKET_TIMEOUT': 5,  # seconds
                },
                'KEY_PREFIX': 'vivu',
                'TIMEOUT': 3600,  # Default timeout: 1 hour
            }
        }
        
        # Global setting to log ignored exceptions (optional)
        DJANGO_REDIS_LOG_IGNORED_EXCEPTIONS = True
        
        logger.info(f"✅ django-redis configured: {redis_url}")
        logger.info("   IGNORE_EXCEPTIONS=True: Cache will fail gracefully if Redis is unavailable")
    except ImportError:
        # Fallback to Django's built-in RedisCache (Django 4.0+)
        CACHES = {
            'default': {
                'BACKEND': 'django.core.cache.backends.redis.RedisCache',
                'LOCATION': redis_url,
                'KEY_PREFIX': 'vivu',
                'TIMEOUT': 3600,
            }
        }
        logger.info("Using Django built-in RedisCache (django-redis not available)")
else:
    # Use in-memory cache when Redis is not available
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'vivu-cache',
            'KEY_PREFIX': 'vivu',
            'TIMEOUT': 3600,
        }
    }
    logger.info("⚠️  Using in-memory cache (Redis not available)")
    logger.info("   To enable Redis cache, install and start Redis server")
    logger.info("   See REDIS_SETUP.md for installation instructions")

# REST Framework configuration (after Redis check)
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticatedOrReadOnly',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    # Enable throttling if Redis is available (throttling requires cache backend)
    'DEFAULT_THROTTLE_CLASSES': [] if not redis_available else [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle'
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100/hour',
        'user': '1000/hour'
    },
    'SEARCH_PARAM': 'q',
}
