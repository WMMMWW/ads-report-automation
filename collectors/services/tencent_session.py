from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

from django.conf import settings

from .browser import cdp_url, start_chrome
from .local_env import configured


ACCOUNT_LIST_PATH = "/tap/v1/account_daily_report/account_list"


@dataclass
class TencentApiState:
    g_tk: str
    trace_id: str
    trans_id: str
    user_id: int
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "g_tk": self.g_tk,
            "trace_id": self.trace_id,
            "g_trans_id": self.trans_id,
            "user_id": self.user_id,
            "source": self.source,
        }


def _get_context(browser: Any) -> Any:
    if not browser.contexts:
        raise RuntimeError("没有找到 Chrome 上下文。")
    return browser.contexts[0]


def _first_page(context: Any) -> Any:
    return context.pages[0] if context.pages else context.new_page()


def save_api_state(state: dict[str, Any]) -> None:
    settings.TENCENT_ADS_API_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    settings.TENCENT_ADS_API_STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_api_state() -> dict[str, Any]:
    if not settings.TENCENT_ADS_API_STATE_FILE.exists():
        return {}

    try:
        return json.loads(
            settings.TENCENT_ADS_API_STATE_FILE.read_text(encoding="utf-8")
        )
    except json.JSONDecodeError:
        return {}


def _query_value(url: str, name: str) -> str:
    return (parse_qs(urlparse(url).query).get(name) or [""])[0]


def _hash_token(value: str) -> str:
    hash_value = 5381
    for char in value:
        hash_value += (hash_value << 5) + ord(char)
    return str(hash_value & 0x7FFFFFFF)


def _cookie_value(context: Any, names: tuple[str, ...]) -> str:
    cookies = context.cookies([
        "https://ad.qq.com",
        "https://e.qq.com",
        "https://sso.e.qq.com",
        "https://qq.com",
    ])
    for cookie in cookies:
        if cookie.get("name") in names and cookie.get("value"):
            return cookie["value"]
    return ""


def _discover_user_id_from_page(page: Any) -> int | None:
    candidates = []

    try:
        candidates.append(page.url)
    except Exception:
        pass

    try:
        keys = page.evaluate("() => Object.keys(window.localStorage)")
        candidates.extend(keys)
    except Exception:
        pass

    for value in candidates:
        for pattern in (
            r"ams_cm_fe_kv_(\d+)",
            r"/worktable/(\d+)/",
            r"[?&]user_id=(\d+)",
        ):
            match = re.search(pattern, value)
            if match:
                return int(match.group(1))
    return None


def _find_or_open_tencent_page(context: Any) -> Any:
    for page in reversed(context.pages):
        try:
            host = (urlparse(page.url).hostname or "").lower()
        except Exception:
            continue
        if host == "ad.qq.com" or host.endswith(".ad.qq.com"):
            return page

    page = _first_page(context)
    try:
        page.goto("https://ad.qq.com/cm/account", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1500)
    except Exception:
        pass
    return page


def capture_tencent_account_request(context: Any, page: Any, timeout_seconds: float = 8) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def on_request(request: Any) -> None:
        if ACCOUNT_LIST_PATH not in request.url or captured:
            return
        params = parse_qs(urlparse(request.url).query)
        post_data = request.post_data_json if request.post_data else {}
        captured.update({
            "g_tk": (params.get("g_tk") or [""])[0],
            "trace_id": (params.get("trace_id") or [""])[0] or request.headers.get("x-trace-id", ""),
            "g_trans_id": (params.get("g_trans_id") or [""])[0] or request.headers.get("x-trans-id", ""),
            "user_id": post_data.get("user_id"),
            "captured_at": int(time.time()),
            "source": "playwright_request",
        })

    page.on("request", on_request)
    try:
        try:
            page.reload(wait_until="domcontentloaded", timeout=30_000)
        except Exception:
            page.goto("https://ad.qq.com/cm/account", wait_until="domcontentloaded", timeout=30_000)

        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline and not captured:
            page.wait_for_timeout(250)
    finally:
        try:
            page.remove_listener("request", on_request)
        except Exception:
            pass

    if captured.get("g_tk") and captured.get("user_id"):
        save_api_state(captured)

    return captured


def resolve_tencent_api_state(context: Any) -> TencentApiState:
    page = _find_or_open_tencent_page(context)
    stored = load_api_state()
    captured = capture_tencent_account_request(context, page, timeout_seconds=4)

    g_tk = (
        captured.get("g_tk")
        or configured("TENCENT_ADS_G_TK")
        or stored.get("g_tk")
        or _query_value(page.url, "g_tk")
    )
    if not g_tk:
        skey = _cookie_value(context, ("p_skey", "skey"))
        if skey:
            g_tk = _hash_token(skey)

    trace_id = (
        captured.get("trace_id")
        or configured("TENCENT_ADS_TRACE_ID")
        or stored.get("trace_id")
        or uuid.uuid4().hex
    )
    trans_id = (
        captured.get("g_trans_id")
        or configured("TENCENT_ADS_TRANS_ID")
        or stored.get("g_trans_id")
        or trace_id
    )

    configured_user = configured("TENCENT_ADS_USER_ID")
    user_id = (
        captured.get("user_id")
        or (int(configured_user) if configured_user else None)
        or stored.get("user_id")
        or _discover_user_id_from_page(page)
    )

    if not g_tk or not user_id:
        raise RuntimeError(
            "无法从当前腾讯广告登录态推导 g_tk 或 user_id。"
            "请先运行 py manage.py collect_login_states --site tencent_ads --keep-open，"
            "扫码后停留在腾讯广告账号页再查询。"
        )

    return TencentApiState(
        g_tk=str(g_tk),
        trace_id=str(trace_id),
        trans_id=str(trans_id),
        user_id=int(user_id),
        source=captured.get("source") or stored.get("source") or "context",
    )


def with_tencent_context(callback):
    from playwright.sync_api import sync_playwright

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)
        return callback(context)
