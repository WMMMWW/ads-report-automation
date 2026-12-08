from __future__ import annotations

import os
from pathlib import Path

from django.conf import settings


def load_local_env() -> None:
    candidates = [
        settings.BASE_DIR / ".env",
        settings.BASE_DIR.parent / "TencentAdsDashboard" / ".env",
    ]

    for env_path in candidates:
        if not env_path.exists():
            continue

        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def configured(name: str, default: str = "") -> str:
    load_local_env()
    return os.environ.get(name, default).strip()


def configured_path(name: str, default: Path) -> Path:
    value = configured(name)
    return Path(value).resolve() if value else default
