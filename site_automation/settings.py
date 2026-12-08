from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def _load_local_env() -> None:
    for env_path in (BASE_DIR / ".env", BASE_DIR.parent / "TencentAdsDashboard" / ".env"):
        if not env_path.exists():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


_load_local_env()

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "local-dev-only-website-automation-secret-key",
)
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get(
    "DJANGO_ALLOWED_HOSTS",
    "127.0.0.1,localhost",
).split(",")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "collectors",
]

MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "site_automation.urls"
WSGI_APPLICATION = "site_automation.wsgi.application"
ASGI_APPLICATION = "site_automation.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [],
        },
    }
]

LOGIN_STATE_DIR = Path(
    os.environ.get("LOGIN_STATE_DIR", str(BASE_DIR))
).resolve()
TENCENT_ADS_API_STATE_FILE = Path(
    os.environ.get(
        "TENCENT_ADS_API_STATE_FILE",
        str(LOGIN_STATE_DIR / "tencent_ads_api_state.json"),
    )
).resolve()
CHROME_CDP_HOST = os.environ.get("CHROME_CDP_HOST", "127.0.0.1")
CHROME_CDP_PORT = int(os.environ.get("CHROME_CDP_PORT", "9222"))
CHROME_PROFILE_DIR = Path(
    os.environ.get("CHROME_PROFILE_DIR", r"C:\pw-cdp-profile")
).resolve()

YIXIKEJI_USERNAME = os.environ.get("YIXIKEJI_USERNAME", "")
YIXIKEJI_PASSWORD = os.environ.get("YIXIKEJI_PASSWORD", "")
YIXIKEJI_XINQUXIAN_USERNAME = os.environ.get("YIXIKEJI_XINQUXIAN_USERNAME", "")
YIXIKEJI_XINQUXIAN_PASSWORD = os.environ.get("YIXIKEJI_XINQUXIAN_PASSWORD", "")

TENCENT_ADS_USER_ID = os.environ.get("TENCENT_ADS_USER_ID", "")
TENCENT_ADS_G_TK = os.environ.get("TENCENT_ADS_G_TK", "")
TENCENT_ADS_TRACE_ID = os.environ.get("TENCENT_ADS_TRACE_ID", "")
TENCENT_ADS_TRANS_ID = os.environ.get("TENCENT_ADS_TRANS_ID", "")

CAO_QINGHUA_JDS_ACCOUNT_IDS = os.environ.get(
    "CAO_QINGHUA_JDS_ACCOUNT_IDS",
    "85629878,85629879,85629874,85629875",
)

YIXI_SHOP_ID = os.environ.get("YIXI_SHOP_ID", "")
YIXI_RONGFA_SHOP_ID = os.environ.get("YIXI_RONGFA_SHOP_ID", "")

OTP_BRIDGE_URL = os.environ.get("OTP_BRIDGE_URL", "http://127.0.0.1:8787")
OTP_BRIDGE_PUBLIC_URL = os.environ.get("OTP_BRIDGE_PUBLIC_URL", "http://100.79.90.70:8787")
