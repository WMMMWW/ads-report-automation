from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


def find_latest_page_for_domains(
    context: Any,
    domain_keywords: tuple[str, ...],
    fallback: Any,
) -> Any:
    for candidate in reversed(context.pages):
        try:
            host = urlparse(candidate.url).hostname or ""
        except Exception:
            continue

        if any(keyword in host for keyword in domain_keywords):
            return candidate

    return fallback
