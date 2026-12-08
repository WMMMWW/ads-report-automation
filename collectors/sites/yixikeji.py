from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from django.conf import settings

from collectors.services.elements import first_visible
from collectors.services.slider import (
    drag_aliyun_slider_to_end,
    find_aliyun_slider,
)
from collectors.site_registry import SiteConfig


TARGET_URL = "https://ad.yixikeji.cn/#/login/index"
STORE_URL = "https://ad.yixikeji.cn/#/store"

USERNAME_SELECTORS = [
    'input[placeholder*="账号"]',
    'input[placeholder*="手机"]',
    'input[placeholder*="用户名"]',
    'input[autocomplete="username"]',
    'input[type="text"]',
]

PASSWORD_SELECTORS = [
    'input[placeholder*="密码"]',
    'input[autocomplete="current-password"]',
    'input[type="password"]',
]

LOGIN_SELECTORS = [
    'button:has-text("登录")',
    '[role="button"]:has-text("登录")',
    '.el-button:has-text("登录")',
    'button[type="submit"]',
    'input[type="submit"]',
]

ACTIVE_ACCOUNT_KEY = ""

_DETACHED_NAVIGATION_MARKERS = (
    "frame has been detached",
    "navigating frame was detached",
    "target page, context or browser has been closed",
    "page has been closed",
    "net::err_aborted",
)


def _is_detached_navigation_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _DETACHED_NAVIGATION_MARKERS)


def safe_yixikeji_goto(
    context: Any,
    page: Any,
    url: str,
    *,
    timeout: int = 30_000,
    attempts: int = 3,
) -> Any:
    """Navigate the Yixikeji SPA without waiting on a frame it may replace."""
    current_page = page
    last_error: Exception | None = None

    for attempt in range(attempts):
        try:
            if current_page is None or current_page.is_closed():
                current_page = context.new_page()

            # The login SPA can rebuild its iframe after commit. Waiting for
            # domcontentloaded inside page.goto() races with that replacement.
            current_page.goto(url, wait_until="commit", timeout=timeout)
            try:
                current_page.wait_for_load_state(
                    "domcontentloaded", timeout=min(timeout, 5_000)
                )
            except Exception as exc:
                if _is_detached_navigation_error(exc):
                    raise
                # A committed hash-route page may never emit a second load
                # event; the committed document is sufficient for the SPA.
            current_page.wait_for_timeout(800)
            return current_page
        except Exception as exc:
            last_error = exc
            if not _is_detached_navigation_error(exc) or attempt >= attempts - 1:
                raise

            try:
                if current_page is not None and not current_page.is_closed():
                    current_page.close()
            except Exception:
                pass
            current_page = context.new_page()
            time.sleep(0.4 * (attempt + 1))

    raise last_error or RuntimeError("聚好麦页面导航失败。")


def _clear_yixikeji_session(context: Any, page: Any) -> None:
    """Clear only the Yixi session before a login or account switch."""
    try:
        page.evaluate(
            "() => { window.localStorage.clear(); window.sessionStorage.clear(); }"
        )
    except Exception:
        pass
    try:
        context.clear_cookies(domain="ad.yixikeji.cn")
    except Exception:
        pass


def _config_for_account(account_key: str) -> SiteConfig:
    if account_key in {"xinquxian", "yixikeji_xinquxian"}:
        return XINQUXIAN_CONFIG
    return CONFIG


def find_yixikeji_page(context: Any, fallback: Any | None = None) -> Any:
    for page in reversed(context.pages):
        try:
            if "/shop/shopDataCenter/" in page.url:
                return page
        except Exception:
            continue

    for page in reversed(context.pages):
        try:
            host = urlparse(page.url).hostname or ""
        except Exception:
            continue

        if "yixikeji.cn" in host:
            return page

    return fallback or context.new_page()


def read_auth_storage(page: Any) -> dict[str, str]:
    try:
        return page.evaluate(
            """
            () => ({
              token: window.localStorage.getItem("token") || "",
              code: window.localStorage.getItem("code") || ""
            })
            """
        )
    except Exception:
        return {"token": "", "code": ""}


def has_auth_storage(page: Any) -> bool:
    values = read_auth_storage(page)
    return bool(values.get("token") and values.get("code"))


def is_login_form_visible(page: Any) -> bool:
    try:
        password = page.locator('input[type="password"]')
        return password.count() > 0 and password.first.is_visible()
    except Exception:
        return False


def is_store_selection_visible(page: Any) -> bool:
    try:
        return page.get_by_text("请选择进入商户", exact=False).count() > 0
    except Exception:
        return False


def wait_for_auth_storage(page: Any, timeout_seconds: float = 20) -> bool:
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        if has_auth_storage(page) and not is_login_form_visible(page):
            return True
        if is_store_selection_visible(page):
            page.wait_for_timeout(1000)
            if has_auth_storage(page):
                return True
        page.wait_for_timeout(500)

    return False


def ensure_logged_in(
    context: Any,
    page: Any | None = None,
    account_key: str = "yixikeji",
) -> Any:
    global ACTIVE_ACCOUNT_KEY
    config = _config_for_account(account_key)
    page = page or find_yixikeji_page(context)

    switching_account = bool(
        ACTIVE_ACCOUNT_KEY and ACTIVE_ACCOUNT_KEY != account_key
    )
    if switching_account:
        print(
            f"\n聚好麦账号从 {ACTIVE_ACCOUNT_KEY} 切换到 {account_key}，自动重新登录。"
        )
        _clear_yixikeji_session(context, page)
        ACTIVE_ACCOUNT_KEY = ""

    try:
        if "yixikeji.cn" not in (urlparse(page.url).hostname or ""):
            page = safe_yixikeji_goto(context, page, STORE_URL)
    except Exception:
        page = safe_yixikeji_goto(context, page, STORE_URL)

    # ACTIVE_ACCOUNT_KEY is process-local and is empty after each web request
    # or worker restart. A page with valid storage is still reusable in that
    # case; only an explicitly different active account should force a reset.
    if (
        has_auth_storage(page)
        and not is_login_form_visible(page)
        and (not ACTIVE_ACCOUNT_KEY or ACTIVE_ACCOUNT_KEY == account_key)
    ):
        ACTIVE_ACCOUNT_KEY = account_key
        return page

    print(f"\n未检测到聚好麦账号 {account_key} 的登录态，自动重新登录...")
    login_result = run_login(context, page, config)
    page = login_result.get("page", page)

    if not wait_for_auth_storage(page, timeout_seconds=75):
        raise RuntimeError("聚好麦自动登录后仍未检测到 token/code。")

    ACTIVE_ACCOUNT_KEY = account_key
    return page


def fill_and_submit(page: Any, username: str, password: str) -> None:
    username_input = first_visible(page.main_frame, USERNAME_SELECTORS)
    password_input = first_visible(page.main_frame, PASSWORD_SELECTORS)
    login_button = first_visible(page.main_frame, LOGIN_SELECTORS)

    username_input.fill(username)
    password_input.fill(password)
    login_button.click(force=True)


def run_login(context: Any, page: Any, config: SiteConfig) -> dict[str, Any]:
    page = safe_yixikeji_goto(context, page, TARGET_URL)
    page.wait_for_timeout(400)

    force_relogin = config.key in {"yixikeji", "yixikeji_xinquxian"}
    if not force_relogin and has_auth_storage(page) and not is_login_form_visible(page):
        return {"page": page}

    if force_relogin:
        _clear_yixikeji_session(context, page)
        page = safe_yixikeji_goto(context, page, TARGET_URL)
        page.wait_for_timeout(400)

    if config.key == "yixikeji_xinquxian":
        username = settings.YIXIKEJI_XINQUXIAN_USERNAME
        password = settings.YIXIKEJI_XINQUXIAN_PASSWORD
    else:
        username = settings.YIXIKEJI_USERNAME
        password = settings.YIXIKEJI_PASSWORD
    if not username or not password:
        account_name = "新曲线聚好麦" if config.key == "yixikeji_xinquxian" else "聚好麦"
        raise RuntimeError(
            f"{account_name}登录凭据未配置，请在项目本机 .env 中设置对应的 YIXIKEJI_* 变量。"
        )
    fill_and_submit(page, username, password)
    page.wait_for_timeout(1_000)

    max_retries = 3
    for attempt in range(max_retries):
        try:
            print(f"\n第 {attempt + 1} 次尝试滑动验证...")
            handle, track = find_aliyun_slider(page)
            success = drag_aliyun_slider_to_end(page, handle, track, debug=True)

            if success:
                page.wait_for_timeout(2_000)
                try:
                    handle_check = page.locator("#aliyunCaptcha-sliding-slider")
                    if (
                        handle_check.count() == 0
                        or not handle_check.first.is_visible()
                    ):
                        break
                except Exception:
                    print("可能验证通过（无法检测滑块状态）")
                    break
            else:
                print(f"第 {attempt + 1} 次滑动失败，准备重试...")
                page.wait_for_timeout(1_500)

        except Exception as exc:
            print(f"第 {attempt + 1} 次滑动出错: {exc}")
            if attempt < max_retries - 1:
                print("准备重试...")
                page.wait_for_timeout(2_000)
            else:
                print("已达到最大重试次数")

    wait_for_auth_storage(page, timeout_seconds=45)

    return {"page": page}


CONFIG = SiteConfig(
    key="yixikeji",
    display_name="聚好麦（通用）",
    start_url=TARGET_URL,
    output_filename="login_state_yixikeji.json",
    domain_keywords=("yixikeji.cn",),
    success_url_keywords=("#/store", "#/shop/"),
    login_url_keywords=("#/login",),
    login_handler=run_login,
)

XINQUXIAN_CONFIG = SiteConfig(
    key="yixikeji_xinquxian",
    display_name="聚好麦（新曲线）",
    start_url=TARGET_URL,
    output_filename="login_state_yixikeji_xinquxian.json",
    domain_keywords=("yixikeji.cn",),
    success_url_keywords=("#/store", "#/shop/"),
    login_url_keywords=("#/login",),
    login_handler=run_login,
)
