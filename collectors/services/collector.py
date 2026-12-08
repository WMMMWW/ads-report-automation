from __future__ import annotations

import json
from typing import Any, Sequence
from urllib.parse import urlparse

from .browser import cdp_url, start_chrome
from .login_state import output_site_login_state
from .pages import find_latest_page_for_domains
from collectors.site_registry import get_site_registry, resolve_sites


def _get_context(browser: Any) -> Any:
    if not browser.contexts:
        raise RuntimeError("没有找到 Chrome 上下文。")

    return browser.contexts[0]


def _first_page(context: Any) -> Any:
    return context.pages[0] if context.pages else context.new_page()


def collect_login_states(
    site_keys: Sequence[str] | None = None,
    keep_open: bool = False,
) -> list[dict[str, Any]]:
    from playwright.sync_api import sync_playwright

    start_chrome()
    configs = resolve_sites(site_keys)
    results = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)

        for index, config in enumerate(configs):
            page = _first_page(context) if index == 0 else context.new_page()
            login_result = config.login_handler(context, page, config)
            final_page = login_result.get("page", page)
            extra = login_result.get("extra")
            state = output_site_login_state(
                context,
                final_page,
                config,
                extra=extra,
            )
            results.append(state)

        if keep_open:
            input("\n登录态摘要已输出。检查完页面后按回车结束脚本：")

    return results


def invoke_site_action(site_key: str, action_key: str) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    registry = get_site_registry()
    if site_key not in registry:
        raise KeyError(f"未知站点：{site_key}")

    config = registry[site_key]
    if action_key not in config.actions:
        raise KeyError(f"{config.display_name} 未配置动作：{action_key}")

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)
        page = find_latest_page_for_domains(
            context,
            config.domain_keywords,
            _first_page(context),
        )
        return config.actions[action_key](context, page, config)


def request_with_site_session(
    site_key: str,
    *,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    data: Any = None,
    json_body: Any = None,
    timeout: int = 30_000,
    max_body_chars: int = 20_000,
) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    registry = get_site_registry()
    if site_key not in registry:
        raise KeyError(f"未知站点：{site_key}")

    config = registry[site_key]
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if not any(keyword in host for keyword in config.domain_keywords):
        raise ValueError(
            f"接口域名 {host} 不在 {config.display_name} 的允许域名内。"
        )

    request_headers = dict(headers or {})
    request_data = data
    if json_body is not None:
        request_headers.setdefault("content-type", "application/json")
        request_data = json.dumps(json_body, ensure_ascii=False)

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)

        if site_key == "yixikeji":
            from collectors.sites.yixikeji import ensure_logged_in, find_yixikeji_page

            ensure_logged_in(context, find_yixikeji_page(context, _first_page(context)))

        response = context.request.fetch(
            url,
            method=method.upper(),
            headers=request_headers or None,
            params=params,
            data=request_data,
            timeout=timeout,
        )

        body_text = response.text()
        body_json = None
        try:
            body_json = response.json()
        except Exception:
            pass

        return {
            "site_key": site_key,
            "status": response.status,
            "ok": response.ok,
            "url": response.url,
            "headers": response.headers,
            "body_json": body_json,
            "body_text": body_text[:max_body_chars],
            "body_truncated": len(body_text) > max_body_chars,
        }
