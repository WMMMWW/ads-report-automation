from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from collectors.services.oceanengine_reports import (
    OCEANENGINE_CURL_FILE,
    OCEANENGINE_DEFAULT_EBP_ID,
    OCEANENGINE_QIQI_CURL_FILE,
    OCEANENGINE_QIQI_EBP_ID,
)
from collectors.site_registry import SiteConfig


TARGET_URL = (
    "https://business.oceanengine.com/ebp/account-manage/ecp/bidding/universe/account"
    f"?ebpid={OCEANENGINE_DEFAULT_EBP_ID}"
)
QIQI_TARGET_URL = (
    "https://business.oceanengine.com/ebp/account-manage/ecp/bidding/universe/account"
    f"?ebpid={OCEANENGINE_QIQI_EBP_ID}"
)
API_PATH = "/api/ebp/promotion/ecp/get_roi2_account_list"


def is_oceanengine_page(page: Any) -> bool:
    try:
        host = (urlparse(page.url).hostname or "").lower()
    except Exception:
        return False
    return "oceanengine.com" in host


def find_oceanengine_page(context: Any, fallback: Any) -> Any:
    for page in reversed(context.pages):
        try:
            if is_oceanengine_page(page):
                return page
        except Exception:
            continue
    return fallback


def _cookie_header(context: Any) -> str:
    parts = []
    for cookie in context.cookies():
        domain = cookie.get("domain") or ""
        if "oceanengine.com" not in domain:
            continue
        name = cookie.get("name") or ""
        value = cookie.get("value") or ""
        if name:
            parts.append(f"{name}={value}")
    return "; ".join(parts)


def _windows_curl_quote(value: str) -> str:
    return value.replace("^", "^^").replace('"', '^\\^"')


def _curl_line(kind: str, value: str) -> str:
    return f'  {kind} ^"{_windows_curl_quote(value)}^" ^'


def _request_to_curl(context: Any, request: Any) -> str:
    headers = request.all_headers()
    body = request.post_data or "{}"
    cookie = headers.get("cookie") or _cookie_header(context)
    header_names = [
        "accept",
        "accept-language",
        "cache-control",
        "content-type",
        "origin",
        "pragma",
        "referer",
        "user-agent",
        "x-csrftoken",
    ]
    lines = [f'curl ^"{_windows_curl_quote(request.url)}^" ^']
    for name in header_names:
        value = headers.get(name)
        if value:
            lines.append(_curl_line("-H", f"{name}: {value}"))
    if cookie:
        lines.append(_curl_line("-b", cookie))
    lines.append(f'  --data-raw ^"{_windows_curl_quote(body)}^"')
    return "\n".join(lines)


def _is_target_request(request: Any, expected_ebp_id: str) -> bool:
    try:
        parsed = urlparse(request.url)
    except Exception:
        return False
    query = parse_qs(parsed.query)
    return (
        request.method.upper() == "POST"
        and "business.oceanengine.com" in (parsed.hostname or "")
        and API_PATH in parsed.path
        and (query.get("ebpid") or [""])[0] == expected_ebp_id
    )


def capture_oceanengine_curl(
    context: Any,
    page: Any,
    *,
    target_url: str,
    output_file: Any,
    display_name: str,
    ebp_id: str,
    timeout_seconds: float = 180,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def on_request(request: Any) -> None:
        if captured or not _is_target_request(request, ebp_id):
            return
        try:
            curl_text = _request_to_curl(context, request)
        except Exception as exc:
            captured["error"] = str(exc)
            return
        output_file.write_text(curl_text, encoding="utf-8")
        captured.update(
            {
                "url": request.url,
                "method": request.method,
                "post_data_length": len(request.post_data or ""),
                "output_path": str(output_file),
            }
        )

    context.on("request", on_request)
    try:
        page.goto(target_url, wait_until="domcontentloaded", timeout=45_000)
    except Exception:
        pass
    page.bring_to_front()

    deadline = time.monotonic() + timeout_seconds
    last_reload_at = 0.0
    print(f"\n已打开巨量引擎（{display_name}）页面，请完成登录。检测到接口请求后会自动保存登录态。")
    while time.monotonic() < deadline:
        if captured:
            if captured.get("error"):
                raise RuntimeError(f"巨量引擎登录态采集失败：{captured['error']}")
            return captured

        page = find_oceanengine_page(context, page)
        try:
            current_url = page.url or ""
            lower_url = current_url.lower()
            on_login_page = "login" in lower_url or "sso" in lower_url
            if is_oceanengine_page(page) and not on_login_page and time.monotonic() - last_reload_at > 20:
                if API_PATH not in current_url:
                    page.reload(wait_until="domcontentloaded", timeout=30_000)
                last_reload_at = time.monotonic()
        except Exception:
            pass
        time.sleep(0.5)

    raise RuntimeError(f"等待巨量引擎（{display_name}）接口请求超时，请确认已登录并能打开对应账户页面。")


def _capture_options(config: SiteConfig) -> tuple[str, Any, str, str]:
    if config.key == "oceanengine_qiqi":
        return QIQI_TARGET_URL, OCEANENGINE_QIQI_CURL_FILE, "起起/肠胃宁", OCEANENGINE_QIQI_EBP_ID
    return TARGET_URL, OCEANENGINE_CURL_FILE, "广州自营/熊宝堂", OCEANENGINE_DEFAULT_EBP_ID


def run_login(context: Any, page: Any, _config: SiteConfig) -> dict[str, Any]:
    page = find_oceanengine_page(context, page)
    target_url, output_file, display_name, ebp_id = _capture_options(_config)
    api_state = capture_oceanengine_curl(
        context,
        page,
        target_url=target_url,
        output_file=output_file,
        display_name=display_name,
        ebp_id=ebp_id,
    )
    return {
        "page": find_oceanengine_page(context, page),
        "extra": {
            "api_state_captured": True,
            "api_state_source": api_state.get("url", ""),
            "oceanengine_curl_file": api_state.get("output_path", str(output_file)),
        },
    }


CONFIG = SiteConfig(
    key="oceanengine",
    display_name="巨量引擎",
    start_url=TARGET_URL,
    output_filename="login_state_oceanengine.json",
    domain_keywords=("oceanengine.com",),
    success_url_keywords=("business.oceanengine.com/",),
    login_url_keywords=("login", "sso"),
    login_handler=run_login,
)

QIQI_CONFIG = SiteConfig(
    key="oceanengine_qiqi",
    display_name="巨量引擎（起起/肠胃宁）",
    start_url=QIQI_TARGET_URL,
    output_filename="login_state_oceanengine_qiqi.json",
    domain_keywords=("oceanengine.com",),
    success_url_keywords=("business.oceanengine.com/",),
    login_url_keywords=("login", "sso"),
    login_handler=run_login,
)
