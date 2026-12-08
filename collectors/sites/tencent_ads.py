from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from collectors.services.pages import find_latest_page_for_domains
from collectors.services.tencent_session import capture_tencent_account_request
from collectors.site_registry import SiteConfig


TARGET_URL = "https://sso.e.qq.com/login/hub?sso_redirect_uri=https%3A%2F%2Fad.qq.com%2Fcm%2Faccount%3Flist_params%3D%257B%2522account_source%2522%253A%2522GDT_PLATFROM%2522%252C%2522filter_empty_data%2522%253A1%252C%2522data_version%2522%253A%2522VERSION_ALL%2522%252C%2522keyAccount%2522%253Afalse%252C%2522dateRange%2522%253A%255B%25222026-08-01%2522%252C%25222026-08-01%2522%255D%252C%2522caliberType%2522%253A%2522REPORT_TIME%2522%252C%2522comments%2522%253A%255B%2522%25E7%2599%25BE%25E5%25B9%25B4%25E5%25B0%259A%25E6%25B0%258F%2522%255D%252C%2522page%2522%253A1%252C%2522page_size%2522%253A20%252C%2522order%2522%253A%257B%2522field%2522%253A%2522view_count%2522%252C%2522type%2522%253A%2522DESC%2522%257D%257D&service_tag=89"


def is_tencent_target_page(page: Any) -> bool:
    try:
        parsed = urlparse(page.url)
        host = (parsed.hostname or "").lower()
        lower_url = page.url.lower()
    except Exception:
        return False

    return (
        host == "ad.qq.com"
        or host.endswith(".ad.qq.com")
    ) and "/login" not in lower_url


def has_visible_tencent_qr(page: Any) -> bool:
    try:
        instruction = page.get_by_text("使用微信扫一扫登录", exact=False)
        if instruction.count() > 0 and instruction.first.is_visible():
            return True
    except Exception:
        pass

    try:
        quick_login = page.get_by_text("快速安全登录", exact=False)
        if quick_login.count() == 0 or not quick_login.first.is_visible():
            return False
    except Exception:
        return False

    try:
        return bool(
            page.evaluate(
                """
                () => {
                  const width = window.innerWidth;
                  const height = window.innerHeight;

                  const nodes = Array.from(
                    document.querySelectorAll(
                      'img, canvas, svg, [class*="qrcode"], [class*="qr-code"], [id*="qrcode"]'
                    )
                  );

                  return nodes.some((node) => {
                    const rect = node.getBoundingClientRect();
                    const style = getComputedStyle(node);

                    if (
                      style.display === "none" ||
                      style.visibility === "hidden" ||
                      Number(style.opacity || "1") === 0
                    ) {
                      return false;
                    }

                    const squareLike =
                      rect.width >= 90 &&
                      rect.width <= 300 &&
                      rect.height >= 90 &&
                      rect.height <= 300 &&
                      Math.abs(rect.width - rect.height) <= 45;

                    const centerX = rect.left + rect.width / 2;
                    const centerY = rect.top + rect.height / 2;

                    const nearPageCenter =
                      centerX >= width * 0.30 &&
                      centerX <= width * 0.70 &&
                      centerY >= height * 0.20 &&
                      centerY <= height * 0.72;

                    return squareLike && nearPageCenter;
                  });
                }
                """
            )
        )
    except Exception:
        return False


def find_tencent_page(context: Any, fallback: Any) -> Any:
    pages = list(context.pages)

    for candidate in reversed(pages):
        try:
            if is_tencent_target_page(candidate):
                return candidate
        except Exception:
            continue

    return find_latest_page_for_domains(
        context,
        domain_keywords=("ad.qq.com", "e.qq.com", "qq.com"),
        fallback=fallback,
    )


def wait_for_manual_login(
    context: Any,
    login_page: Any,
    timeout_seconds: float = 300,
) -> tuple[Any, str]:
    deadline = time.monotonic() + timeout_seconds
    qr_seen = False
    qr_absent_since = None
    initial_url = login_page.url

    print(
        "\n已打开腾讯广告登录页，请在浏览器中手动扫码登录。"
        "\n检测到页面跳转或二维码稳定消失后，将自动抓取登录态。"
    )

    while time.monotonic() < deadline:
        current_page = find_tencent_page(context, login_page)

        try:
            if is_tencent_target_page(current_page):
                current_page.wait_for_timeout(1800)
                return (
                    find_tencent_page(context, current_page),
                    "redirected_to_ad_qq",
                )
        except Exception:
            pass

        try:
            current_url = current_page.url
        except Exception:
            current_url = ""

        qr_visible = has_visible_tencent_qr(current_page)

        if qr_visible:
            qr_seen = True
            qr_absent_since = None
        elif qr_seen:
            if qr_absent_since is None:
                qr_absent_since = time.monotonic()
            elif time.monotonic() - qr_absent_since >= 2.0:
                current_page.wait_for_timeout(1800)
                return find_tencent_page(context, current_page), "qr_disappeared"

        if (
            current_url
            and current_url != initial_url
            and "sso.e.qq.com/login/hub" not in current_url.lower()
            and not qr_visible
        ):
            current_page.wait_for_timeout(1800)
            return find_tencent_page(context, current_page), "sso_url_changed"

        time.sleep(0.35)

    return find_tencent_page(context, login_page), "timeout"


def run_login(context: Any, page: Any, _config: SiteConfig) -> dict[str, Any]:
    try:
        page.goto(
            TARGET_URL,
            wait_until="domcontentloaded",
            timeout=45_000,
        )
    except Exception:
        pass

    page.bring_to_front()
    final_page, trigger_reason = wait_for_manual_login(
        context,
        page,
        timeout_seconds=300,
    )
    final_page.bring_to_front()

    print(f"\n腾讯广告登录态采集触发原因：{trigger_reason}")
    api_state = capture_tencent_account_request(
        context,
        final_page,
        timeout_seconds=8,
    )
    return {
        "page": final_page,
        "extra": {
            "trigger_reason": trigger_reason,
            "api_state_captured": bool(api_state),
            "api_state_source": api_state.get("source", ""),
        },
    }


CONFIG = SiteConfig(
    key="tencent_ads",
    display_name="腾讯广告",
    start_url=TARGET_URL,
    output_filename="login_state_tencent_ads.json",
    domain_keywords=("qq.com", "e.qq.com", "ad.qq.com"),
    success_url_keywords=("ad.qq.com/cm/", "ad.qq.com/"),
    login_url_keywords=("sso.e.qq.com/login", "/login/"),
    login_handler=run_login,
)
