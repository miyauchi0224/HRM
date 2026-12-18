from pathlib import Path
from decouple import config, Csv
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('DJANGO_SECRET_KEY')
DEBUG = config('DJANGO_DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('DJANGO_ALLOWED_HOSTS', default='localhost', cast=Csv())

DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'drf_spectacular',
    # 'simple_history',  # pip install django-simple-history 後に有効化
]

LOCAL_APPS = [
    'apps.common',
    'apps.accounts',
    'apps.employees',
    'apps.attendance',
    'apps.leave',
    'apps.mbo',
    'apps.salary',
    'apps.expense',
    'apps.skills',
    'apps.notifications',
    'apps.todo',
    'apps.intra',
    'apps.approval',
    'apps.chat',
    'apps.recruitment',
    'apps.assets',
    'apps.evaluation',
    'apps.learning',
    'apps.analytics',
    'apps.ai_assistant',
    'apps.onboarding',
    'apps.documents',
    'apps.stress_check',
    'apps.calendar_sync',
    'apps.compliance',
    'apps.finance',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # 'simple_history.middleware.HistoryRequestMiddleware',  # pip install django-simple-history 後に有効化
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # 操作者の特定（AuditLog 用）と API 操作ログ（AccessLog）の記録
    'apps.common.middleware.RequestLogMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='hrm'),
        'USER': config('DB_USER', default='hrm_admin'),
        'PASSWORD': config('DB_PASSWORD', default=''),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5432'),
    }
}

AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'ja'
TIME_ZONE = 'Asia/Tokyo'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ── REST Framework ──────────────────────────────────────────────
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_PAGINATION_CLASS': 'config.pagination.StandardPagination',
    'PAGE_SIZE': 20,
}

# ── JWT 設定 ─────────────────────────────────────────────────────
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=1),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
}

# ── ログイン連続失敗時のアカウントロック（apps/common/lockout.py） ──
LOGIN_LOCK_MAX_FAILURES   = config('LOGIN_LOCK_MAX_FAILURES', default=10, cast=int)    # この回数連続で失敗したらロック
LOGIN_LOCK_WINDOW_MINUTES = config('LOGIN_LOCK_WINDOW_MINUTES', default=15, cast=int)  # 「連続」とみなす時間幅（分）
LOGIN_LOCK_MINUTES        = config('LOGIN_LOCK_MINUTES', default=30, cast=int)         # ロックする時間（分）

# ── CORS ─────────────────────────────────────────────────────────
CORS_ALLOWED_ORIGINS = config('CORS_ALLOWED_ORIGINS', default='http://localhost:3000', cast=Csv())
CORS_ALLOW_CREDENTIALS = True

# ── AWS ──────────────────────────────────────────────────────────
AWS_REGION = config('AWS_REGION', default='ap-northeast-1')
S3_STORAGE_BUCKET = config('S3_STORAGE_BUCKET', default='')
S3_TEMPLATE_BUCKET = config('S3_TEMPLATE_BUCKET', default='')
BEDROCK_MODEL_ID = config('BEDROCK_MODEL_ID', default='anthropic.claude-sonnet-4-5-20250929-v1:0')
ANTHROPIC_API_KEY = config('ANTHROPIC_API_KEY', default='')

# ── API ドキュメント (drf-spectacular) ───────────────────────────
SPECTACULAR_SETTINGS = {
    'TITLE': 'HRM API',
    'DESCRIPTION': '人事管理システム API',
    'VERSION': '1.0.0',
}

# ── OAuth 設定（Microsoft / Google） ──────────────────────────────
MICROSOFT_CLIENT_ID = config('MICROSOFT_CLIENT_ID', default='')
MICROSOFT_CLIENT_SECRET = config('MICROSOFT_CLIENT_SECRET', default='')
GOOGLE_CLIENT_ID = config('GOOGLE_CLIENT_ID', default='')
GOOGLE_CLIENT_SECRET = config('GOOGLE_CLIENT_SECRET', default='')
