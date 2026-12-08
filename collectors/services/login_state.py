from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from django.conf import settings

from collectors.site_registry import SiteConfig


def is_locator_visible(locator: Any) -> bool:
    try:
        return locator.count() > 0 and locator.first.is_visible()
    except Exception:
        return False


def has_yixikeji_auth_storage(page: Any) -> bool:
    """Check Yixikeji auth presence without returning or logging its values."""
    try:
        return bool(
            page.evaluate(
                """
                () => Boolean(
                  window.localStorage.getItem("token") &&
                  window.localStorage.getItem("code")
                )
                """
            )
        )
    except Exception:
        return False


def storage_key_summary(page: Any) -> dict:
    try:
        return page.evaluate(
            """
            () => {
              const summarize = (storage) => {
                const result = [];
                for (let i = 0; i < storage.length; i++) {
                  const key = storage.key(i);
                  const value = storage.getItem(key) || "";
                  result.push({
                    key,
                    value_length: value.length
                  });
                }
                return result;
              };

              return {
                localStorage: summarize(window.localStorage),
                sessionStorage: summarize(window.sessionStorage)
              };
            }
            """
        )
    except Exception as exc:
        return {
            "localStorage": [],
            "sessionStorage": [],
            "storage_read_error": str(exc),
        }


def cookie_summary(context: Any, domain_keywords: tuple[str, ...]) -> list[dict]:
    result = []

    for cookie in context.cookies():
        domain = cookie.get("domain") or ""
        if not any(keyword in domain for keyword in domain_keywords):
            continue

        result.append(
            {
                "name": cookie.get("name"),
                "domain": domain,
                "path": cookie.get("path"),
                "expires": cookie.get("expires"),
                "httpOnly": cookie.get("httpOnly"),
                "secure": cookie.get("secure"),
                "sameSite": cookie.get("sameSite"),
                "value_length": len(cookie.get("value") or ""),
            }
        )

    return result


def collect_site_login_state(
    context: Any,
    page: Any,
    config: SiteConfig,
) -> dict:
    current_url = page.url
    parsed = urlparse(current_url)
    lower_url = current_url.lower()

    password_visible = is_locator_visible(page.locator('input[type="password"]'))

    visible_login_controls = []
    login_control_selectors = [
        'button:has-text("登录")',
        '[role="button"]:has-text("登录")',
        'input[type="submit"]',
        'button[type="submit"]',
        'text=/扫码登录|账号登录|QQ登录|微信登录/i',
    ]

    for selector in login_control_selectors:
        try:
            if is_locator_visible(page.locator(selector)):
                visible_login_controls.append(selector)
        except Exception:
            continue

    success_url_match = any(
        keyword.lower() in lower_url for keyword in config.success_url_keywords
    )
    login_url_match = any(
        keyword.lower() in lower_url for keyword in config.login_url_keywords
    )

    yixikeji_auth_storage = (
        config.key in {"yixikeji", "yixikeji_xinquxian"}
        and has_yixikeji_auth_storage(page)
    )

    logged_in = bool(
        not password_visible
        and not login_url_match
        and (success_url_match or yixikeji_auth_storage)
    )

    return {
        "site_key": config.key,
        "site_name": config.display_name,
        "logged_in": logged_in,
        "current_url": current_url,
        "host": parsed.hostname,
        "page_title": page.title(),
        "password_input_visible": password_visible,
        "visible_login_controls": visible_login_controls,
        "auth_storage_present": yixikeji_auth_storage,
        "cookies": cookie_summary(context, config.domain_keywords),
        "storage": storage_key_summary(page),
    }


def output_site_login_state(
    context: Any,
    page: Any,
    config: SiteConfig,
    extra: dict[str, Any] | None = None,
) -> dict:
    page.wait_for_timeout(1200)

    state = collect_site_login_state(context, page, config)
    if extra:
        state.update(extra)

    print(f"\n================ {config.display_name} 登录态摘要 ================")
    print(json.dumps(state, ensure_ascii=False, indent=2))
    print("=" * 58)

    output_path = settings.LOGIN_STATE_DIR / config.output_filename
    output_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"摘要已保存：{output_path}")

    return state


def read_login_state_files() -> dict[str, Any]:
    from collectors.site_registry import get_site_registry

    states = {}
    for key, config in get_site_registry().items():
        path = settings.LOGIN_STATE_DIR / config.output_filename
        if not path.exists():
            states[key] = {
                "exists": False,
                "path": str(path),
            }
            continue

        try:
            states[key] = {
                "exists": True,
                "path": str(path),
                "state": json.loads(path.read_text(encoding="utf-8")),
            }
        except json.JSONDecodeError as exc:
            states[key] = {
                "exists": True,
                "path": str(path),
                "error": str(exc),
            }

    return states
