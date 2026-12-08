from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings

from .browser import cdp_url, start_chrome


ORDER_LIST_URL = (
    "https://fxg.jinritemai.com/ffa/morder/order/list"
    "?btm_ppre=a0.b0.c0.d0"
    "&btm_pre=a2427.b76571.c902327.d871297"
    "&btm_show_id=0fe1d9f3-74f6-4f9f-9887-ad9855f0056d"
)
ORDER_EXPORT_URL = (
    "https://fxg.jinritemai.com/ffa/morder/order/export"
    "?btm_ppre=a2427.b76571.c902327.d871297"
    "&btm_pre=a2427.b7311.c0.d0"
)
DEFAULT_STORES = [
    "国鹊堂专营店",
    "熊宝堂官方旗舰店",
    "国鹊堂医药专营店",
    "普安医药专营店",
]
STORE_FILE_PREFIXES = {
    "国鹊堂医药专营店": "gqtyy",
    "国鹊堂专营店": "gqt",
    "熊宝堂官方旗舰店": "xbt",
    "熊宝堂专营店": "xbt",
    "普安医药专营店": "pa",
    "普安专营店": "pa",
}
OTP_DOWNLOAD_VERIFY_SITE = "douyin_shop"
OTP_EXPORT_PASSWORD_SITE = "douyin_mall"
OTP_SITE = OTP_DOWNLOAD_VERIFY_SITE
RECENT_EXPORTS: dict[str, dict[str, Any]] = {}
EXPORT_OPERATOR_KEYWORD = "陈宇豪"
EXPORT_RECORD_MAX_AGE_SECONDS = 300
EXPORT_RECORD_REFRESH_INTERVAL_MS = 10_000


class DouyinMallFileError(RuntimeError):
    pass


@dataclass(frozen=True)
class OtpWaitTask:
    request_id: str
    site: str
    requested_at: int
    expires_at: int


def otp_bridge_url() -> str:
    return getattr(settings, "OTP_BRIDGE_URL", "http://127.0.0.1:8787").rstrip("/")


def otp_bridge_public_url() -> str:
    return getattr(settings, "OTP_BRIDGE_PUBLIC_URL", otp_bridge_url()).rstrip("/")


def download_dir() -> Path:
    configured = getattr(settings, "DOUYIN_MALL_DOWNLOAD_DIR", "")
    if configured:
        return Path(configured)
    return Path.home() / "Desktop" / "表"


def zip_name_for_store(store_name: str | None, suggested_filename: str = "") -> str:
    prefix = STORE_FILE_PREFIXES.get(store_name or "")
    if not prefix:
        prefix = Path(suggested_filename).stem or f"douyin_order_{int(time.time())}"
    return f"{prefix}.zip"


def unzip_password_txt_path() -> Path:
    return download_dir() / "抖音商城解压码.txt"


def write_unzip_password_txt(store_name: str | None, password: str, downloaded_file: str | None = None) -> Path:
    if not password:
        return unzip_password_txt_path()
    target = unzip_password_txt_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    store = store_name or "未知店铺"
    now_text = time.strftime("%Y-%m-%d %H:%M:%S")
    entries: dict[str, dict[str, str]] = {}
    if target.exists():
        for line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[0] and parts[0] != "店铺":
                entries[parts[0]] = {
                    "password": parts[1],
                    "updated_at": parts[2],
                    "file": parts[3] if len(parts) > 3 else "",
                }
    entries[store] = {
        "password": password,
        "updated_at": now_text,
        "file": downloaded_file or entries.get(store, {}).get("file", ""),
    }
    lines = [
        "店铺\t解压码\t更新时间\t文件",
        *[
            f"{name}\t{item['password']}\t{item['updated_at']}\t{item['file']}"
            for name, item in entries.items()
        ],
    ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def _save_zip_download(download: Any, store_name: str | None) -> str:
    target_dir = download_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / zip_name_for_store(store_name, download.suggested_filename)
    temp = target.with_name(f".{target.stem}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        download.save_as(str(temp))
        if not temp.exists() or temp.stat().st_size <= 0:
            raise DouyinMallFileError(f"下载文件为空，已拒绝覆盖：{target.name}")
        if target.exists():
            target.unlink()
        temp.replace(target)
        return str(target)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def _json_request(method: str, url: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    data = None
    headers = {"accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["content-type"] = "application/json"
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise DouyinMallFileError(f"OTP 服务返回 HTTP {exc.code}：{detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise DouyinMallFileError(f"无法连接 OTP 服务：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise DouyinMallFileError("OTP 服务返回不是 JSON。") from exc


def register_otp_wait(valid_seconds: int = 300, *, site: str = OTP_DOWNLOAD_VERIFY_SITE) -> OtpWaitTask:
    now = int(time.time())
    request_id = f"{site.replace('_', '-')}-{uuid.uuid4().hex[:12]}"
    payload = _json_request(
        "POST",
        f"{otp_bridge_url()}/api/otp/request",
        {
            "request_id": request_id,
            "site": site,
            "requested_at": now,
            "valid_seconds": valid_seconds,
        },
    )
    return OtpWaitTask(
        request_id=payload["request_id"],
        site=payload["site"],
        requested_at=int(payload["requested_at"]),
        expires_at=int(payload["expires_at"]),
    )


def consume_otp(request_id: str, *, site: str = OTP_DOWNLOAD_VERIFY_SITE) -> str:
    payload = _json_request(
        "POST",
        f"{otp_bridge_url()}/api/otp/consume",
        {"request_id": request_id, "site": site},
    )
    code = str(payload.get("code") or "")
    if not code:
        raise DouyinMallFileError("OTP 服务未返回验证码。")
    return code


def wait_consume_otp(
    request_id: str,
    timeout_seconds: int = 360,
    retry_interval_seconds: int = 60,
    on_retry: Any | None = None,
    site: str = OTP_DOWNLOAD_VERIFY_SITE,
) -> str:
    deadline = time.monotonic() + timeout_seconds
    next_retry_at = time.monotonic() + retry_interval_seconds
    last_error = ""
    while time.monotonic() < deadline:
        try:
            return consume_otp(request_id, site=site)
        except DouyinMallFileError as exc:
            last_error = str(exc)
            if "otp_not_found" not in last_error and "HTTP 404" not in last_error:
                raise
        if on_retry and time.monotonic() >= next_retry_at:
            try:
                on_retry()
            except Exception as exc:
                last_error = f"重发验证码失败：{exc}"
            next_retry_at = time.monotonic() + retry_interval_seconds
        time.sleep(2)
    raise DouyinMallFileError(f"等待验证码超时：{last_error or request_id}")


def _get_context(browser: Any) -> Any:
    if not browser.contexts:
        return browser.new_context()
    return browser.contexts[0]


def _find_or_new_fxg_page(context: Any) -> Any:
    for page in reversed(context.pages):
        try:
            if "fxg.jinritemai.com" in (page.url or ""):
                return page
        except Exception:
            continue
    return context.new_page()


def _open_page(url: str, store_name: str | None = None) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)
        page = _find_or_new_fxg_page(context)
        page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1200)
        switch_message = ""
        if store_name:
            switch_message = _try_switch_store(page, store_name)
            page.wait_for_timeout(2200)
            if "fxg.jinritemai.com/ffa/morder/order/" in url and "/ffa/morder/order/" not in page.url:
                _click_order_management_if_home(page)
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                page.wait_for_timeout(1600)
        return {
            "url": page.url,
            "title": page.title(),
            "store": store_name or "",
            "switch_message": switch_message,
        }


def open_order_list(store_name: str) -> dict[str, Any]:
    return _open_page(ORDER_LIST_URL, store_name)


def open_order_export(store_name: str) -> dict[str, Any]:
    return prepare_yesterday_order_export(store_name)


def _prepare_yesterday_order_export_on_page(page: Any, store_name: str, target_date: date | None = None) -> dict[str, Any]:
    target_date = target_date or (date.today() - timedelta(days=1))
    _dismiss_overlays(page)
    page.goto(ORDER_LIST_URL, wait_until="domcontentloaded", timeout=30_000)
    page.wait_for_timeout(1400)
    switch_message = _try_switch_store(page, store_name)
    page.wait_for_timeout(1200)
    if "/ffa/mshop/homepage/" in (page.url or ""):
        _click_order_management_if_home(page)
    if "/ffa/morder/order/list" not in (page.url or ""):
        page.goto(ORDER_LIST_URL, wait_until="domcontentloaded", timeout=30_000)
    page.wait_for_timeout(1800)
    _click_return_old_version_if_present(page)
    actual_store = _wait_for_current_store(page, store_name, timeout_seconds=15)
    if actual_store != store_name:
        raise DouyinMallFileError(f"店铺未切换成功：期望“{store_name}”，当前“{actual_store or '未知'}”。")
    _select_order_date_and_query(page, target_date)
    export_started_at = int(time.time())
    clicked_export_order = _click_export_order(page)
    clicked_drawer_export = False
    if clicked_export_order:
        clicked_drawer_export = _click_drawer_export(page)
    if clicked_drawer_export:
        RECENT_EXPORTS[store_name] = {
            "target_date": target_date.isoformat(),
            "not_before_epoch": export_started_at,
            "operator_keyword": EXPORT_OPERATOR_KEYWORD,
            "max_age_seconds": EXPORT_RECORD_MAX_AGE_SECONDS,
        }
    return {
        "url": page.url,
        "title": page.title(),
        "store": store_name,
        "actual_store": actual_store,
        "target_date": target_date.isoformat(),
        "switch_message": switch_message,
        "clicked_export_order": clicked_export_order,
        "clicked_drawer_export": clicked_drawer_export,
        "export_started_at": export_started_at,
    }


def prepare_yesterday_order_export(store_name: str, target_date: date | None = None) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)
        page = _find_or_new_fxg_page(context)
        return _prepare_yesterday_order_export_on_page(page, store_name, target_date)


def _visible_text_count(page: Any, text: str) -> int:
    try:
        return page.get_by_text(text, exact=True).count()
    except Exception:
        return 0


def _current_store_name(page: Any) -> str:
    store = page.evaluate(
        """
        (stores) => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const clean = (text) => String(text || '').replace(/\\s+/g, '').trim();
          const candidates = Array.from(document.querySelectorAll('button,a,span,div'))
            .filter(visible)
            .map((el) => ({ el, rect: el.getBoundingClientRect(), text: clean(el.innerText || el.textContent) }))
            .filter((item) => item.text && item.rect.top >= 0 && item.rect.top < 130 && item.rect.left > window.innerWidth * 0.45)
            .filter((item) => item.rect.width * item.rect.height < 80000)
            .sort((a, b) => (a.rect.width * a.rect.height) - (b.rect.width * b.rect.height));
          for (const item of candidates) {
            for (const store of stores) {
              if (item.text.includes(clean(store))) return store;
            }
          }

          const exactNodes = Array.from(document.querySelectorAll('button,a,span,div'))
            .filter(visible)
            .map((el) => ({ el, rect: el.getBoundingClientRect(), text: clean(el.innerText || el.textContent) }))
            .filter((item) => item.text && item.text.length <= 40)
            .sort((a, b) => (a.rect.width * a.rect.height) - (b.rect.width * b.rect.height));
          for (const item of exactNodes) {
            for (const store of stores) {
              if (item.text === clean(store)) return store;
            }
          }
          return '';
        }
        """,
        DEFAULT_STORES,
    )
    if store:
        return str(store).strip()
    try:
        locator = page.locator('[class*="userName"]').first
        if locator.count() > 0:
            return locator.inner_text(timeout=1000).strip()
    except Exception:
        pass
    return ""


def _click_order_management_if_home(page: Any) -> str:
    if "/ffa/mshop/homepage/" not in (page.url or ""):
        return ""
    try:
        locator = page.get_by_text("订单管理", exact=True)
        for index in range(locator.count()):
            item = locator.nth(index)
            if item.is_visible() and item.is_enabled():
                item.click(timeout=3000, force=True)
                page.wait_for_timeout(1200)
                return "已从首页点击订单管理。"
    except Exception:
        return ""
    return ""


def _try_switch_store(page: Any, store_name: str) -> str:
    if store_name not in DEFAULT_STORES:
        raise DouyinMallFileError(f"未知店铺：{store_name}")

    _dismiss_overlays(page)
    current_name = _safe_current_store_name(page)
    if current_name == store_name:
        return f"页面已出现店铺“{store_name}”。"

    if not current_name:
        return "未识别到当前店铺位置，请在右上角手动切换店铺。"

    try:
        if not _click_current_store_menu(page, current_name):
            page.get_by_text(current_name, exact=True).first.click(timeout=3000, force=True)
        page.wait_for_timeout(800)
        clicked_switch = _click_switch_store_entry(page)
        if not clicked_switch:
            clicked_switch = _click_exact_visible_text(page, "切换组织/店铺")
        if not clicked_switch:
            switch = page.get_by_text("切换组织/店铺", exact=True)
            if switch.count() > 0:
                switch.first.click(timeout=3000, force=True)
        page.wait_for_timeout(1000)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if _click_store_card(page, store_name):
                confirmed = _wait_for_current_store(page, store_name, timeout_seconds=18)
                if confirmed == store_name:
                    return f"已从“{current_name}”切换到“{store_name}”。"
                return f"已点击“{store_name}”，但页面仍未确认切换完成，当前识别为“{confirmed or '未知'}”。"
            page.wait_for_timeout(500)
    except Exception as exc:
        return f"自动切换店铺未完成，请手动切换到“{store_name}”：{exc}"

    return f"已打开店铺菜单，但未找到“{store_name}”，请手动切换。"


def _safe_current_store_name(page: Any) -> str:
    try:
        return _current_store_name(page)
    except Exception:
        return ""


def _wait_for_current_store(page: Any, store_name: str, timeout_seconds: int = 12) -> str:
    deadline = time.monotonic() + timeout_seconds
    last_seen = ""
    while time.monotonic() < deadline:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=1500)
        except Exception:
            pass
        current = _safe_current_store_name(page)
        if current:
            last_seen = current
        if current == store_name:
            return current
        page.wait_for_timeout(500)
    return last_seen


def _dismiss_overlays(page: Any) -> None:
    for _ in range(3):
        try:
            clicked_close = page.evaluate(
                """
                () => {
                  const visible = (el) => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.visibility !== 'hidden'
                      && style.display !== 'none'
                      && rect.width > 0
                      && rect.height > 0
                      && rect.bottom > 0
                      && rect.right > 0;
                  };
                  const selectors = [
                    '.auxo-drawer-close',
                    '.auxo-modal-close',
                    '[aria-label="Close"]',
                    '[class*="drawer"] [class*="close"]',
                    '[class*="modal"] [class*="close"]'
                  ];
                  for (const selector of selectors) {
                    const nodes = Array.from(document.querySelectorAll(selector)).filter(visible);
                    if (!nodes.length) continue;
                    const node = nodes[nodes.length - 1];
                    const rect = node.getBoundingClientRect();
                    for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
                      node.dispatchEvent(new MouseEvent(type, {
                        bubbles: true,
                        cancelable: true,
                        clientX: rect.left + rect.width / 2,
                        clientY: rect.top + rect.height / 2,
                      }));
                    }
                    return true;
                  }
                  return false;
                }
                """
            )
            if clicked_close:
                page.wait_for_timeout(500)
                continue
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        except Exception:
            break


def _click_return_old_version_if_present(page: Any) -> bool:
    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0
              && rect.top < window.innerHeight
              && rect.left < window.innerWidth;
          };
          const nodes = Array.from(document.querySelectorAll('button,a,span,div'))
            .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '返回旧版')
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return ar.top - br.top || br.left - ar.left;
            });
          if (!nodes.length) return false;
          const target = nodes[0].closest('button,a') || nodes[0];
          const rect = target.getBoundingClientRect();
          for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
            target.dispatchEvent(new MouseEvent(type, {
              bubbles: true,
              cancelable: true,
              clientX: rect.left + rect.width / 2,
              clientY: rect.top + rect.height / 2,
            }));
          }
          return true;
        }
        """
    )
    if clicked:
        page.wait_for_timeout(1600)
    return bool(clicked)


def _click_current_store_menu(page: Any, current_name: str) -> bool:
    clicked = page.evaluate(
        """
        (currentName) => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const clean = (text) => String(text || '').replace(/\\s+/g, '').trim();
          const candidates = Array.from(document.querySelectorAll('[class*="headerShopName"], [class*="rightBar"]'))
            .filter((el) => visible(el) && clean(el.innerText || el.textContent).includes(clean(currentName)))
            .map((el) => ({ el, rect: el.getBoundingClientRect() }))
            .filter((item) => item.rect.top >= 0 && item.rect.top < 90)
            .sort((a, b) => b.rect.right - a.rect.right);

          const icon = Array.from(document.querySelectorAll('use[href="#icon-shouqi"]'))
            .map((el) => el.closest('[class*="headerShopName"]') || el.parentElement)
            .filter((el) => el && visible(el))
            .map((el) => ({ el, rect: el.getBoundingClientRect() }))
            .filter((item) => item.rect.top >= 0 && item.rect.top < 90)
            .sort((a, b) => b.rect.right - a.rect.right)[0];

          const target = (icon && icon.el) || (candidates[0] && candidates[0].el);
          if (!target) return false;
          const rect = target.getBoundingClientRect();
          for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
            target.dispatchEvent(new MouseEvent(type, {
              bubbles: true,
              cancelable: true,
              clientX: rect.left + rect.width / 2,
              clientY: rect.top + rect.height / 2,
            }));
          }
          return true;
        }
        """,
        current_name,
    )
    if clicked:
        page.wait_for_timeout(800)
        return True

    selectors = [
        '[class*="headerShopName"]',
        '[class*="userName"]',
        '[class*="rightBar"]',
    ]
    for selector in selectors:
        locator = page.locator(selector).filter(has_text=current_name)
        for index in range(locator.count()):
            item = locator.nth(index)
            try:
                if not item.is_visible():
                    continue
                box = item.bounding_box(timeout=2000)
                if not box or box["y"] > 130 or box["x"] < 900:
                    continue
                page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.wait_for_timeout(800)
                return True
            except Exception:
                continue
    return False


def _click_switch_store_entry(page: Any) -> bool:
    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0
              && rect.top < window.innerHeight
              && rect.left < window.innerWidth;
          };
          const nodes = Array.from(document.querySelectorAll('[class*="descriptions"], [class*="descHeader"], [class*="descTitle"], button,a,div,span'))
            .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '切换组织/店铺')
            .map((el) => el.closest('[class*="descriptions"]') || el.closest('button,a') || el)
            .filter((el, index, all) => all.indexOf(el) === index && visible(el))
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return br.right - ar.right || ar.top - br.top;
            });
          if (!nodes.length) return false;
          const target = nodes[0];
          target.scrollIntoView({ block: 'center', inline: 'center' });
          const rect = target.getBoundingClientRect();
          const x = rect.left + rect.width / 2;
          const y = rect.top + rect.height / 2;
          for (const type of ['pointerover', 'mouseover', 'pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
            const event = type.startsWith('pointer')
              ? new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, pointerType: 'mouse' })
              : new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
            target.dispatchEvent(event);
          }
          return true;
        }
        """
    )
    if clicked:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                if page.locator('.auxo-modal-wrap, [role="dialog"], [class*="modal"]').filter(has_text="请选择店铺").count() > 0:
                    return True
            except Exception:
                pass
            page.wait_for_timeout(300)

    selectors = [
        '[class*="descriptions"]',
        '[class*="descTitle"]',
        'div',
    ]
    for selector in selectors:
        locator = page.locator(selector).filter(has_text="切换组织/店铺")
        for index in range(locator.count()):
            item = locator.nth(index)
            try:
                if not item.is_visible():
                    continue
                box = item.bounding_box(timeout=2000)
                if not box or box["x"] < 900 or box["y"] > 500 or box["width"] < 20 or box["height"] < 10:
                    continue
                page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.wait_for_timeout(1000)
                return True
            except Exception:
                continue
    return False


def _click_exact_visible_text(page: Any, text: str) -> bool:
    return bool(
        page.evaluate(
            """
            (text) => {
              const visible = (el) => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.visibility !== 'hidden'
                  && style.display !== 'none'
                  && rect.width > 0
                  && rect.height > 0
                  && rect.right > 0
                  && rect.left < window.innerWidth
                  && rect.bottom > -500
                  && rect.top < window.innerHeight;
              };
              const candidates = Array.from(document.querySelectorAll('button,a,div,span'))
                .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === text)
                .sort((a, b) => {
                  const ar = a.getBoundingClientRect();
                  const br = b.getBoundingClientRect();
                  return (ar.width * ar.height) - (br.width * br.height);
                });
              if (!candidates.length) return false;
              const target = candidates[0];
              target.scrollIntoView({ block: 'center', inline: 'center' });
              target.click();
              return true;
            }
            """,
            text,
        )
    )


def _click_store_card(page: Any, store_name: str) -> bool:
    clicked = page.evaluate(
        """
        (storeName) => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const exact = (text) => (text || '').replace(/\\s+/g, '').includes(storeName.replace(/\\s+/g, ''));
          const modal = Array.from(document.querySelectorAll('.auxo-modal-wrap, [class*="modal"], [role="dialog"]'))
            .filter((el) => visible(el) && /请选择店铺/.test(el.textContent || ''))
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return (ar.width * ar.height) - (br.width * br.height);
            })[0];
          const root = modal || document.body;
          const scrollables = [root, ...Array.from(root.querySelectorAll('div'))]
            .filter((el) => {
              const style = window.getComputedStyle(el);
              return (el.scrollHeight || 0) > (el.clientHeight || 0) + 20
                && /auto|scroll/.test(`${style.overflow}${style.overflowY}${style.overflowX}`);
            });
          const findRoleItems = () => Array.from(root.querySelectorAll('[class*="roleItem"]'))
            .filter((el) => visible(el) && exact(el.textContent));
          for (const scroller of scrollables) {
            const maxTop = Math.max(0, (scroller.scrollHeight || 0) - (scroller.clientHeight || 0));
            for (const top of [0, maxTop / 3, maxTop * 2 / 3, maxTop]) {
              scroller.scrollTop = top;
              const found = findRoleItems();
              if (found.length) break;
            }
            if (findRoleItems().length) break;
          }
          const roleItems = Array.from(root.querySelectorAll('[class*="roleItem"]'))
            .filter((el) => visible(el) && exact(el.textContent));
          for (const item of roleItems) {
            const name = item.querySelector('[class*="introName"]');
            if (name && !exact(name.textContent)) continue;
            const rect = item.getBoundingClientRect();
            for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
              item.dispatchEvent(new MouseEvent(type, {
                bubbles: true,
                cancelable: true,
                clientX: rect.left + rect.width / 2,
                clientY: rect.top + rect.height / 2,
              }));
            }
            return true;
          }

          const nodes = Array.from(root.querySelectorAll('div,span,p'))
            .filter((el) => {
              if (!visible(el)) return false;
              const text = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, '');
              return exact(text) && text.length <= 80;
            })
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return (ar.width * ar.height) - (br.width * br.height);
            });

          for (const node of nodes) {
            let target = null;
            let current = node;
            for (let depth = 0; current && depth < 8; depth += 1, current = current.parentElement) {
              if (!visible(current) || !exact(current.textContent)) continue;
              const rect = current.getBoundingClientRect();
              const className = String(current.className || '');
              if (/roleItem|shopItem|storeItem|accountItem|item|card/i.test(className) && rect.width >= 120 && rect.height >= 30) {
                target = current;
                break;
              }
              if (!target && rect.width >= 160 && rect.height >= 40 && rect.height <= 180) {
                target = current;
              }
            }
            target = target || node;
            const rect = target.getBoundingClientRect();
            target.scrollIntoView({ block: 'center', inline: 'center' });
            const x = rect.left + Math.min(Math.max(rect.width / 2, 20), rect.width - 10);
            const y = rect.top + Math.min(Math.max(rect.height / 2, 15), rect.height - 8);
            for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
              target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y }));
            }
            return true;
          }
          return false;
        }
        """,
        store_name,
    )
    if clicked:
        return True

    target = page.get_by_text(store_name, exact=True)
    for index in range(target.count()):
        item = target.nth(index)
        try:
            if item.is_visible() and item.is_enabled():
                item.click(timeout=5000, force=True)
                return True
        except Exception:
            continue
    return False


def _select_order_date_and_query(page: Any, target_date: date) -> None:
    _ensure_order_time_filter(page)
    if not _open_visible_order_date_picker(page):
        raise DouyinMallFileError("未找到下单时间筛选框。")

    iso_date = target_date.isoformat()
    _click_visible_date_cell(page, iso_date)
    page.wait_for_timeout(300)
    _click_visible_date_cell(page, iso_date)
    page.wait_for_timeout(300)
    _click_datepicker_ok_if_present(page)
    page.wait_for_timeout(500)

    if not _click_visible_button(page, "查询"):
        raise DouyinMallFileError("已选择下单时间，但未找到查询按钮。")
    page.wait_for_timeout(2500)


def _ensure_order_time_filter(page: Any) -> None:
    changed = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const clean = (text) => String(text || '').replace(/\\s+/g, '').trim();
          const timeLabels = ['承诺发货时间', '支付时间', '发货时间', '订单完成时间', '下单时间'];
          const wrappers = Array.from(document.querySelectorAll('[class*="label-wrapper"], .auxo-label-wrapper'))
            .filter(visible)
            .map((el) => ({ el, rect: el.getBoundingClientRect(), text: clean(el.innerText || el.textContent || '') }))
            .filter((item) => {
              if (!item.text || item.rect.top < 250 || item.rect.top > 1000) return false;
              if (item.rect.width < 80 || item.rect.width > 1300) return false;
              return timeLabels.some((label) => item.text.startsWith(label) || item.text === label);
            })
            .sort((a, b) => a.rect.top - b.rect.top || a.rect.left - b.rect.left);
          const current = wrappers.find((item) => item.text.startsWith('下单时间'));
          if (current) return false;
          const candidate = wrappers[0];
          if (!candidate) return false;
          const target = candidate.el.querySelector('[class*="select"], [class*="Select"], [class*="selector"], [class*="Selector"]')
            || candidate.el.closest('[class*="select"], [class*="Select"], [class*="trigger"], [class*="Trigger"]')
            || candidate.el;
          target.scrollIntoView({ block: 'center', inline: 'center' });
          target.click();
          return true;
        }
        """
    )
    if not changed:
        return
    page.wait_for_timeout(500)
    page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const candidates = Array.from(document.querySelectorAll('li,div,span'))
            .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '下单时间')
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return (ar.width * ar.height) - (br.width * br.height);
            });
          if (!candidates.length) return false;
          const target = candidates[0].closest('[role="option"], li, [class*="option"], [class*="Option"]') || candidates[0];
          target.scrollIntoView({ block: 'center', inline: 'center' });
          target.click();
          return true;
        }
        """
    )
    page.wait_for_timeout(500)


def _open_visible_order_date_picker(page: Any) -> bool:
    label_wrapper = page.locator('[class*="label-wrapper"]').filter(has_text="下单时间")
    for index in range(label_wrapper.count()):
        item = label_wrapper.nth(index)
        try:
            if not item.is_visible():
                continue
            box = item.bounding_box(timeout=2000)
            if not box or box["y"] < 250 or box["y"] > 900 or box["width"] < 200:
                continue
            picker = item.locator('[class*="picker"], [class*="Picker"]').first
            if picker.count() > 0 and picker.is_visible():
                picker_box = picker.bounding_box(timeout=2000)
                if picker_box:
                    page.mouse.click(picker_box["x"] + 25, picker_box["y"] + picker_box["height"] / 2)
                    page.wait_for_timeout(500)
                    return True
            inputs = item.locator("input")
            if inputs.count() > 0 and inputs.first.is_visible():
                input_box = inputs.first.bounding_box(timeout=2000)
                if input_box:
                    page.mouse.click(input_box["x"] + input_box["width"] / 2, input_box["y"] + input_box["height"] / 2)
                    page.wait_for_timeout(500)
                    return True
        except Exception:
            continue

    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const clean = (text) => String(text || '').replace(/\\s+/g, '').trim();
          const labels = Array.from(document.querySelectorAll('span,div,label'))
            .filter((el) => visible(el) && clean(el.innerText || el.textContent).includes('下单时间'))
            .map((el) => ({ el, rect: el.getBoundingClientRect() }))
            .sort((a, b) => a.rect.top - b.rect.top || a.rect.left - b.rect.left);
          for (const item of labels) {
            const rowTop = item.rect.top - 25;
            const rowBottom = item.rect.bottom + 45;
            const inputs = Array.from(document.querySelectorAll('input[placeholder*="开始"], input[placeholder*="请选择"], input'))
              .filter(visible)
              .map((el) => ({ el, rect: el.getBoundingClientRect() }))
              .filter((input) => input.rect.top >= rowTop && input.rect.bottom <= rowBottom && input.rect.left > item.rect.left)
              .sort((a, b) => a.rect.left - b.rect.left);
            if (!inputs.length) continue;
            const targetInput = inputs[0].el;
            const target = targetInput.closest('[class*="picker"], [class*="Picker"]') || targetInput;
            target.scrollIntoView({ block: 'center', inline: 'center' });
            target.click();
            return true;
          }
          return false;
        }
        """
    )
    if clicked:
        page.wait_for_timeout(500)
        return True

    start_inputs = page.locator('input[placeholder="开始时间"]')
    for index in range(start_inputs.count()):
        item = start_inputs.nth(index)
        try:
            if item.is_visible():
                handle = item.element_handle(timeout=3000)
                if handle:
                    page.evaluate(
                        """
                        (input) => {
                          const target = input.closest('[class*="picker"], [class*="Picker"]') || input;
                          target.scrollIntoView({ block: 'center', inline: 'center' });
                          target.click();
                        }
                        """,
                        handle,
                    )
                page.wait_for_timeout(500)
                return True
        except Exception:
            continue

    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0;
          };
          const click = (el) => {
            el.scrollIntoView({ block: 'center', inline: 'center' });
            el.click();
            return true;
          };
          const inputs = Array.from(document.querySelectorAll('input')).filter(visible);
          const byHint = inputs.filter((el) => /下单|开始|结束|日期|时间/.test(`${el.placeholder || ''}${el.value || ''}`));
          if (byHint.length > 0) return click(byHint[byHint.length - 1]);

          const labels = Array.from(document.querySelectorAll('span,div,label')).filter((el) => visible(el) && /下单时间/.test(el.textContent || ''));
          for (const label of labels) {
            const container = label.closest('div');
            const input = container && Array.from(container.querySelectorAll('input')).find(visible);
            if (input) return click(input);
          }

          const ranges = Array.from(document.querySelectorAll('[class*="picker"], [class*="Picker"]')).filter(visible);
          if (ranges.length > 0) return click(ranges[ranges.length - 1]);
          return false;
        }
        """
    )
    page.wait_for_timeout(500)
    return bool(clicked)


def _click_visible_date_cell(page: Any, iso_date: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        clicked = page.evaluate(
            """
            (isoDate) => {
              const visible = (el) => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.visibility !== 'hidden'
                  && style.display !== 'none'
                  && Number(style.opacity || 1) > 0.05
                  && rect.width > 0
                  && rect.height > 0
                  && rect.right > 0
                  && rect.left < window.innerWidth
                  && rect.bottom > -500
                  && rect.top < window.innerHeight;
              };
              const disabled = (el) => String(el.className || '').includes('disabled');
              const panels = Array.from(document.querySelectorAll('.auxo-picker-dropdown, [class*="picker-dropdown"], [class*="PickerDropdown"]'))
                .filter(visible)
                .sort((a, b) => {
                  const ar = a.getBoundingClientRect();
                  const br = b.getBoundingClientRect();
                  return (br.width * br.height) - (ar.width * ar.height);
                });
              const roots = panels.length ? panels : [document.body];
              const exactCells = roots.flatMap((root) => Array.from(root.querySelectorAll(`td[title="${isoDate}"]`)))
                .filter((el) => visible(el) && !disabled(el));
              const exact = exactCells.find((el) => visible(el.querySelector('.auxo-picker-cell-inner') || el));
              if (exact) {
                const target = exact.querySelector('.auxo-picker-cell-inner') || exact;
                const rect = target.getBoundingClientRect();
                for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
                  target.dispatchEvent(new MouseEvent(type, {
                    bubbles: true,
                    cancelable: true,
                    clientX: rect.left + rect.width / 2,
                    clientY: rect.top + rect.height / 2,
                  }));
                }
                return true;
              }

              const day = String(Number(isoDate.slice(8, 10)));
              const candidates = roots.flatMap((root) => Array.from(root.querySelectorAll('.auxo-picker-cell-inner')))
                .filter((el) => visible(el) && (el.textContent || '').trim() === day)
                .filter((el) => {
                  const cell = el.closest('td');
                  return cell && !disabled(cell);
                })
                .sort((a, b) => {
                  const ar = a.getBoundingClientRect();
                  const br = b.getBoundingClientRect();
                  return ar.x - br.x || ar.y - br.y;
                });
              if (candidates.length > 0) {
                const target = candidates[0];
                const rect = target.getBoundingClientRect();
                for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
                  target.dispatchEvent(new MouseEvent(type, {
                    bubbles: true,
                    cancelable: true,
                    clientX: rect.left + rect.width / 2,
                    clientY: rect.top + rect.height / 2,
                  }));
                }
                return true;
              }
              return false;
            }
            """,
            iso_date,
        )
        if clicked:
            return
        page.wait_for_timeout(250)
    raise DouyinMallFileError(f"未在日期面板中找到 {iso_date}。")


def _click_datepicker_ok_if_present(page: Any) -> bool:
    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && Number(style.opacity || 1) > 0.05
              && rect.width > 0
              && rect.height > 0
              && rect.right > 0
              && rect.left < window.innerWidth
              && rect.bottom > -500
              && rect.top < window.innerHeight;
          };
          const panels = Array.from(document.querySelectorAll('.auxo-picker-dropdown, [class*="picker-dropdown"], [class*="PickerDropdown"]'))
            .filter(visible)
            .sort((a, b) => b.getBoundingClientRect().zIndex - a.getBoundingClientRect().zIndex);
          const roots = panels.length ? panels : [document.body];
          for (const root of roots) {
            const candidates = Array.from(root.querySelectorAll('button,span,div'))
              .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '确定')
              .sort((a, b) => {
                const ar = a.getBoundingClientRect();
                const br = b.getBoundingClientRect();
                return br.y - ar.y || br.x - ar.x;
              });
            for (const candidate of candidates) {
              const button = candidate.closest('button') || candidate;
              if (!visible(button)) continue;
              const rect = button.getBoundingClientRect();
              for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
                button.dispatchEvent(new MouseEvent(type, {
                  bubbles: true,
                  cancelable: true,
                  clientX: rect.left + rect.width / 2,
                  clientY: rect.top + rect.height / 2,
                }));
              }
              return true;
            }
          }
          return false;
        }
        """
    )
    if clicked:
        page.wait_for_timeout(500)
        return True

    for text in ("确定", "确认"):
        locator = page.get_by_text(text, exact=True)
        for index in range(locator.count()):
            item = locator.nth(index)
            try:
                if item.is_visible() and item.is_enabled():
                    item.click(timeout=2000)
                    page.wait_for_timeout(300)
                    return True
            except Exception:
                continue
    return False


def _click_visible_button(page: Any, text: str) -> bool:
    candidates = [
        page.get_by_role("button", name=text, exact=True),
        page.get_by_text(text, exact=True),
    ]
    for locator in candidates:
        for index in range(locator.count()):
            item = locator.nth(index)
            try:
                if item.is_visible() and item.is_enabled():
                    item.click(timeout=4000, force=True)
                    return True
            except Exception:
                continue
    return False


def _click_export_order(page: Any) -> bool:
    for text in ("导出订单", "订单导出"):
        if _click_visible_button(page, text):
            page.wait_for_timeout(1400)
            return True
    return False


def _click_drawer_export(page: Any) -> bool:
    for text in ("导出", "确认导出"):
        locator = page.get_by_role("button", name=text, exact=True)
        for index in range(locator.count() - 1, -1, -1):
            item = locator.nth(index)
            try:
                if item.is_visible() and item.is_enabled():
                    item.click(timeout=4000, force=True)
                    page.wait_for_timeout(1200)
                    _click_first_confirm_button(page)
                    page.wait_for_timeout(1600)
                    return True
            except Exception:
                continue
    return False


def fill_download_otp_and_confirm(request_id: str, store_name: str | None = None) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)
        page = _find_or_new_fxg_page(context)
        export_meta = RECENT_EXPORTS.get(store_name or "", {})
        password_task = register_otp_wait(valid_seconds=300, site=OTP_EXPORT_PASSWORD_SITE)
        password_code = ""
        password_resend_count = 0
        prepared_export: dict[str, Any] | None = None

        def wait_export_password(timeout_seconds: int = 75) -> str:
            nonlocal password_code, password_resend_count
            if password_code:
                return password_code

            def resend_password() -> None:
                nonlocal password_resend_count
                if _click_encrypted_notice_resend(page):
                    password_resend_count += 1

            try:
                password_code = wait_consume_otp(
                    password_task.request_id,
                    timeout_seconds=timeout_seconds,
                    retry_interval_seconds=60,
                    on_retry=resend_password,
                    site=OTP_EXPORT_PASSWORD_SITE,
                )
                return password_code
            except DouyinMallFileError:
                return ""

        clicked_report_download = False
        direct_downloaded_file = None
        encrypted_notice_downloaded = None
        if not store_name:
            raise DouyinMallFileError("自动填验证码前缺少店铺名称，无法先按昨天下单时间发起导出。")
        prepared_export = _prepare_yesterday_order_export_on_page(page, store_name)
        if not prepared_export.get("clicked_export_order") or not prepared_export.get("clicked_drawer_export"):
            RECENT_EXPORTS[store_name] = {
                "target_date": prepared_export.get("target_date") or (date.today() - timedelta(days=1)).isoformat(),
                "not_before_epoch": prepared_export.get("export_started_at") or int(time.time()),
                "operator_keyword": EXPORT_OPERATOR_KEYWORD,
                "max_age_seconds": EXPORT_RECORD_MAX_AGE_SECONDS,
                "prepare_warning": "未检测到导出按钮完整点击成功，改用导出记录严格匹配。",
            }
        export_meta = RECENT_EXPORTS.get(store_name or "", {})

        _ensure_export_page_store(page, store_name)
        try:
            page.reload(wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_timeout(1200)
        except Exception:
            page.wait_for_timeout(1200)
        clicked_report_download, direct_downloaded_file = _click_report_download_and_capture(
            page,
            store_name,
            timeout_ms=8_000,
        )
        if direct_downloaded_file:
            password_code = wait_export_password(timeout_seconds=25)
            write_unzip_password_txt(store_name, password_code, direct_downloaded_file)
            return {
                "url": page.url,
                "title": page.title(),
                "filled": False,
                "clicked_confirm": True,
                "clicked_report_download": clicked_report_download,
                "clicked_get_code": False,
                "downloaded_file": direct_downloaded_file,
                "download_dir": str(download_dir()),
                "code_masked": "",
                "resend_count": 0,
                "unzip_password": password_code,
                "unzip_password_masked": _mask_code(password_code),
                "unzip_password_resend_count": password_resend_count,
                "notice_type": "direct_download",
                "prepared_export": prepared_export,
            }
        if _has_encrypted_file_notice(page):
            password_code = wait_export_password()
            clicked, encrypted_notice_downloaded = _click_encrypted_file_received_and_capture(page, store_name)
            write_unzip_password_txt(store_name, password_code, encrypted_notice_downloaded)
            return {
                "url": page.url,
                "title": page.title(),
                "filled": False,
                "clicked_confirm": clicked,
                "clicked_report_download": clicked_report_download,
                "clicked_get_code": False,
                "downloaded_file": encrypted_notice_downloaded,
                "download_dir": str(download_dir()),
                "code_masked": "",
                "resend_count": 0,
                "unzip_password": password_code,
                "unzip_password_masked": _mask_code(password_code),
                "unzip_password_resend_count": password_resend_count,
                "notice_type": "encrypted_file_password_sent",
                "prepared_export": prepared_export,
            }
        clicked_get_code = _click_get_otp_button(page)
        resend_count = 0

        def resend_code() -> None:
            nonlocal resend_count
            if not _has_download_otp_modal(page):
                _click_latest_report_download_for_export(page, export_meta)
            if _has_encrypted_file_notice(page):
                return
            if _click_get_otp_button(page):
                resend_count += 1

        wait_result = _wait_for_otp_or_encrypted_notice(
            page,
            request_id,
            store_name,
            on_retry=resend_code,
            on_encrypted_notice=wait_export_password,
        )
        if wait_result["notice_type"] == "encrypted_file_password_sent":
            password_code = wait_result.get("unzip_password") or ""
            write_unzip_password_txt(store_name, password_code, wait_result["downloaded_file"])
            return {
                "url": page.url,
                "title": page.title(),
                "filled": False,
                "clicked_confirm": wait_result["clicked_confirm"],
                "clicked_report_download": clicked_report_download,
                "clicked_get_code": clicked_get_code,
                "downloaded_file": wait_result["downloaded_file"],
                "download_dir": str(download_dir()),
                "code_masked": _mask_code(wait_result["code"]),
                "resend_count": resend_count,
                "unzip_password": password_code,
                "unzip_password_masked": _mask_code(password_code),
                "unzip_password_resend_count": password_resend_count,
                "notice_type": "encrypted_file_password_sent",
                "prepared_export": prepared_export,
            }
        code = wait_result["code"]
        filled = _fill_visible_otp_input(page, code)
        clicked, downloaded_file = _click_confirm_and_capture_download(
            page,
            store_name,
            on_encrypted_notice=wait_export_password,
        )
        if downloaded_file:
            password_code = wait_export_password()
        write_unzip_password_txt(store_name, password_code, downloaded_file)
        return {
            "url": page.url,
            "title": page.title(),
            "filled": filled,
            "clicked_confirm": clicked,
            "clicked_report_download": clicked_report_download,
            "clicked_get_code": clicked_get_code,
            "downloaded_file": downloaded_file,
            "download_dir": str(download_dir()),
            "code_masked": _mask_code(code),
            "resend_count": resend_count,
            "unzip_password": password_code,
            "unzip_password_masked": _mask_code(password_code),
            "unzip_password_resend_count": password_resend_count,
            "prepared_export": prepared_export,
        }


def _wait_for_otp_or_encrypted_notice(
    page: Any,
    request_id: str,
    store_name: str | None = None,
    timeout_seconds: int = 360,
    retry_interval_seconds: int = 60,
    on_retry: Any | None = None,
    on_encrypted_notice: Any | None = None,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    next_retry_at = time.monotonic() + retry_interval_seconds
    last_error = ""
    while time.monotonic() < deadline:
        if _has_encrypted_file_notice(page):
            unzip_password = on_encrypted_notice() if on_encrypted_notice else ""
            clicked, downloaded_file = _click_encrypted_file_received_and_capture(page, store_name)
            return {
                "code": "",
                "unzip_password": unzip_password,
                "notice_type": "encrypted_file_password_sent",
                "clicked_confirm": clicked,
                "downloaded_file": downloaded_file,
            }
        try:
            return {
                "code": consume_otp(request_id, site=OTP_DOWNLOAD_VERIFY_SITE),
                "notice_type": "",
                "clicked_confirm": False,
                "downloaded_file": None,
            }
        except DouyinMallFileError as exc:
            last_error = str(exc)
            if "otp_not_found" not in last_error and "HTTP 404" not in last_error:
                raise
        if on_retry and time.monotonic() >= next_retry_at:
            try:
                on_retry()
            except Exception as exc:
                last_error = f"重发验证码失败：{exc}"
            next_retry_at = time.monotonic() + retry_interval_seconds
        time.sleep(2)
    raise DouyinMallFileError(f"等待验证码超时：{last_error or request_id}")


def _has_encrypted_file_notice(page: Any) -> bool:
    try:
        return bool(
            page.evaluate(
                """
                () => {
                  const visible = (el) => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.visibility !== 'hidden'
                      && style.display !== 'none'
                      && rect.width > 0
                      && rect.height > 0
                      && rect.bottom > 0
                      && rect.right > 0
                      && rect.top < window.innerHeight
                      && rect.left < window.innerWidth;
                  };
                  return Array.from(document.querySelectorAll('.auxo-modal-wrap, [role="dialog"], [class*="modal"]'))
                    .some((root) => visible(root) && /导出文件已加密|解密密码已发送|已收到/.test(root.innerText || root.textContent || ''));
                }
                """
            )
        )
    except Exception:
        return False


def _has_download_otp_modal(page: Any) -> bool:
    try:
        return bool(
            page.evaluate(
                """
                () => {
                  const visible = (el) => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.visibility !== 'hidden'
                      && style.display !== 'none'
                      && rect.width > 0
                      && rect.height > 0
                      && rect.bottom > 0
                      && rect.right > 0
                      && rect.top < window.innerHeight
                      && rect.left < window.innerWidth;
                  };
                  return Array.from(document.querySelectorAll('.auxo-modal-wrap, [role="dialog"], [class*="modal"]'))
                    .some((root) => visible(root) && /下载验证|验证码将发送|获取验证码/.test(root.innerText || root.textContent || ''));
                }
                """
            )
        )
    except Exception:
        return False


def _ensure_export_page_store(page: Any, store_name: str | None) -> str:
    if not store_name:
        return ""
    if store_name not in DEFAULT_STORES:
        raise DouyinMallFileError(f"未知店铺：{store_name}")

    _dismiss_overlays(page)
    current = _safe_current_store_name(page)
    if current != store_name:
        page.goto(ORDER_LIST_URL, wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1400)
        _try_switch_store(page, store_name)
        page.wait_for_timeout(1600)
        if "/ffa/mshop/homepage/" in (page.url or ""):
            _click_order_management_if_home(page)
            page.wait_for_timeout(1000)

    page.goto(ORDER_EXPORT_URL, wait_until="domcontentloaded", timeout=30_000)
    page.wait_for_timeout(1400)

    actual_store = _wait_for_current_store(page, store_name, timeout_seconds=18)
    if actual_store != store_name:
        raise DouyinMallFileError(f"下载前店铺未切换成功：期望“{store_name}”，当前“{actual_store or '未知'}”。")
    return actual_store


def _click_encrypted_notice_resend(page: Any) -> bool:
    point = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0
              && rect.top < window.innerHeight
              && rect.left < window.innerWidth;
          };
          const roots = Array.from(document.querySelectorAll('.auxo-modal-wrap, [role="dialog"], [class*="modal"]'))
            .filter((root) => visible(root) && /导出文件已加密|解密密码已发送/.test(root.innerText || root.textContent || ''));
          const canSend = (text) => /^(重新发送|重新获取|发送密码|获取密码)$/.test(String(text || '').trim());
          for (const root of roots) {
            const candidates = Array.from(root.querySelectorAll('button,span,div,a'))
              .filter((el) => visible(el) && canSend(el.innerText || el.textContent || ''))
              .map((el) => el.closest('button,a') || el)
              .filter((el, index, all) => all.indexOf(el) === index && visible(el))
              .sort((a, b) => {
                const ar = a.getBoundingClientRect();
                const br = b.getBoundingClientRect();
                return (ar.width * ar.height) - (br.width * br.height);
              });
            if (!candidates.length) continue;
            const target = candidates[0];
            target.scrollIntoView({ block: 'center', inline: 'center' });
            const rect = target.getBoundingClientRect();
            return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
          }
          return null;
        }
        """
    )
    if not point:
        return False
    page.mouse.move(point["x"], point["y"])
    page.mouse.click(point["x"], point["y"])
    page.wait_for_timeout(1000)
    return True


def _click_latest_report_download_for_export(page: Any, export_meta: dict[str, Any] | None = None) -> bool:
    export_meta = export_meta or {}
    target_date = None
    if export_meta.get("target_date"):
        try:
            target_date = date.fromisoformat(str(export_meta["target_date"]))
        except ValueError:
            target_date = None
    max_age_seconds = export_meta.get("max_age_seconds", EXPORT_RECORD_MAX_AGE_SECONDS)
    try:
        max_age_seconds = int(max_age_seconds)
    except (TypeError, ValueError):
        max_age_seconds = EXPORT_RECORD_MAX_AGE_SECONDS
    return _click_latest_report_download(
        page,
        target_date=target_date,
        not_before_epoch=export_meta.get("not_before_epoch"),
        operator_keyword=str(export_meta.get("operator_keyword") or EXPORT_OPERATOR_KEYWORD),
        max_age_seconds=max_age_seconds,
    )


def _click_latest_report_download(
    page: Any,
    target_date: date | None = None,
    not_before_epoch: int | float | None = None,
    operator_keyword: str = EXPORT_OPERATOR_KEYWORD,
    max_age_seconds: int = EXPORT_RECORD_MAX_AGE_SECONDS,
) -> bool:
    target_date = target_date or (date.today() - timedelta(days=1))
    date_text = target_date.strftime("%Y/%m/%d")
    range_start_text = f"{date_text} 00:00:00"
    range_end_text = f"{date_text} 23:59:59"
    not_before_ms = int(float(not_before_epoch) * 1000) if not_before_epoch else 0
    max_age_ms = max(1, int(max_age_seconds)) * 1000
    deadline = time.monotonic() + (180 if not_before_ms else 90)
    while time.monotonic() < deadline:
        point = page.evaluate(
            """
            ({ dateText, rangeStartText, rangeEndText, notBeforeMs, operatorKeyword, maxAgeMs }) => {
              const visible = (el) => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.visibility !== 'hidden'
                  && style.display !== 'none'
                  && rect.width > 0
                  && rect.height > 0
                  && rect.bottom > 0
                  && rect.right > 0
                  && rect.top < window.innerHeight
                  && rect.left < window.innerWidth;
              };
              const parseGeneratedAt = (text) => {
                const match = text.match(/生成时间\\s*(\\d{4})\\/(\\d{2})\\/(\\d{2})\\s+(\\d{2}):(\\d{2}):(\\d{2})/);
                if (!match) return 0;
                const [, y, m, d, hh, mm, ss] = match;
                return new Date(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss)).getTime();
              };
              const compact = (text) => String(text || '').replace(/\\s+/g, '');
              const inRecentWindow = (generatedAt) => {
                if (!generatedAt) return false;
                const now = Date.now();
                return generatedAt <= now + 60000
                  && now - generatedAt <= maxAgeMs
                  && (!notBeforeMs || generatedAt >= notBeforeMs - 120000);
              };
              const isOrderExport = (text, generatedAt) => {
                const normalized = compact(text);
                const normalizedStart = compact(rangeStartText);
                const normalizedEnd = compact(rangeEndText);
                return text.includes('下载报表')
                  && /自定义报表-订单维度|订单维度/.test(text)
                  && !/标准报表/.test(text)
                  && (!operatorKeyword || text.includes(operatorKeyword))
                  && text.includes(dateText)
                  && normalized.includes('下单时间')
                  && normalized.includes(normalizedStart)
                  && normalized.includes(normalizedEnd)
                  && inRecentWindow(generatedAt);
              };
              const allRoots = Array.from(document.querySelectorAll('[class*="RecordCard"], [class*="record"], [class*="Record"], div'))
                .filter(visible)
                .map((el) => {
                  const rect = el.getBoundingClientRect();
                  const text = el.innerText || el.textContent || '';
                  return { el, rect, text, generatedAt: parseGeneratedAt(text), area: rect.width * rect.height };
                })
                .filter((item) => item.area > 8000 && item.area < window.innerWidth * window.innerHeight * 0.6)
                .filter((item) => isOrderExport(item.text, item.generatedAt));
              const roots = allRoots
                .sort((a, b) => {
                  if (b.generatedAt !== a.generatedAt) return b.generatedAt - a.generatedAt;
                  return a.rect.top - b.rect.top || a.area - b.area;
                });
              for (const item of roots) {
                const root = item.el;
                const buttons = Array.from(root.querySelectorAll('button,a,span,div'))
                  .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '下载报表')
                  .map((el) => el.closest('button,a') || el)
                  .filter((el, index, all) => all.indexOf(el) === index && visible(el))
                  .sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    return br.right - ar.right || ar.top - br.top;
                  });
                if (!buttons.length) continue;
                const target = buttons[0];
                const rect = target.getBoundingClientRect();
                target.scrollIntoView({ block: 'center', inline: 'center' });
                const updated = target.getBoundingClientRect();
                return {
                  x: updated.left + updated.width / 2,
                  y: updated.top + updated.height / 2,
                  generatedAt: item.generatedAt,
                };
              }
              return null;
            }
            """,
            {
                "dateText": date_text,
                "rangeStartText": range_start_text,
                "rangeEndText": range_end_text,
                "notBeforeMs": not_before_ms,
                "operatorKeyword": operator_keyword,
                "maxAgeMs": max_age_ms,
            },
        )
        if point:
            page.mouse.move(point["x"], point["y"])
            page.mouse.click(point["x"], point["y"])
            page.wait_for_timeout(1500)
            return True
        try:
            page.reload(wait_until="domcontentloaded", timeout=30_000)
        except Exception:
            page.wait_for_timeout(EXPORT_RECORD_REFRESH_INTERVAL_MS)
            continue
        page.wait_for_timeout(EXPORT_RECORD_REFRESH_INTERVAL_MS)
    return False


def _click_get_otp_button(page: Any) -> bool:
    point = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0
              && rect.top < window.innerHeight
              && rect.left < window.innerWidth;
          };
          const modalRoots = Array.from(document.querySelectorAll('.auxo-modal-wrap, [role="dialog"], [class*="modal"]'))
            .filter((el) => visible(el) && /下载验证|验证码将发送|获取验证码|重新发送/.test(el.innerText || el.textContent || ''));
          const roots = modalRoots.length ? modalRoots : [document.body];
          const canSend = (text) => /^(获取验证码|重新获取|发送验证码|重新发送)$/.test(String(text || '').trim());
          const selectors = [
            '.input-suffix-verify',
            '[class*="input-suffix-verify"]',
            '[class*="verify"]',
          ];
          for (const root of roots) {
            for (const selector of selectors) {
              const candidates = Array.from(root.querySelectorAll(selector))
                .filter((el) => visible(el) && canSend(el.textContent || ''));
              for (const candidate of candidates) {
                candidate.scrollIntoView({ block: 'center', inline: 'center' });
                const rect = candidate.getBoundingClientRect();
                return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
              }
            }
          }

          const textCandidates = roots.flatMap((root) => Array.from(root.querySelectorAll('button,span,div,a')))
            .filter((el) => visible(el) && canSend(el.innerText || el.textContent || ''))
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return (ar.width * ar.height) - (br.width * br.height);
            });
          if (!textCandidates.length) return null;
          const target = textCandidates[0].closest('button') || textCandidates[0];
          target.scrollIntoView({ block: 'center', inline: 'center' });
          const rect = target.getBoundingClientRect();
          return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
        }
        """
    )
    if point:
        page.mouse.move(point["x"], point["y"])
        page.mouse.click(point["x"], point["y"])
        page.wait_for_timeout(800)
        return True
    return False


def _click_encrypted_file_received_and_capture(page: Any, store_name: str | None = None) -> tuple[bool, str | None]:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    point = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0
              && rect.top < window.innerHeight
              && rect.left < window.innerWidth;
          };
          const roots = Array.from(document.querySelectorAll('.auxo-modal-wrap, [role="dialog"], [class*="modal"]'))
            .filter((root) => visible(root) && /导出文件已加密|解密密码已发送/.test(root.innerText || root.textContent || ''))
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return (ar.width * ar.height) - (br.width * br.height);
            });
          for (const root of roots) {
            const buttons = Array.from(root.querySelectorAll('button,span,div'))
              .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '已收到')
              .map((el) => el.closest('button') || el)
              .filter((el, index, all) => all.indexOf(el) === index && visible(el))
              .sort((a, b) => {
                const ar = a.getBoundingClientRect();
                const br = b.getBoundingClientRect();
                return br.right - ar.right || br.bottom - ar.bottom;
              });
            if (!buttons.length) continue;
            const target = buttons[0];
            target.scrollIntoView({ block: 'center', inline: 'center' });
            const rect = target.getBoundingClientRect();
            return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
          }
          return null;
        }
        """
    )
    if not point:
        return False, None
    clicked = False
    try:
        with page.expect_download(timeout=45_000) as download_info:
            page.mouse.move(point["x"], point["y"])
            page.mouse.click(point["x"], point["y"])
            clicked = True
        download = download_info.value
        target = _save_zip_download(download, store_name)
        page.wait_for_timeout(1000)
        return True, target
    except PlaywrightTimeoutError:
        page.wait_for_timeout(2200)
        if not clicked:
            return False, None
        for _ in range(3):
            clicked_again, downloaded_file = _click_report_download_and_capture(page, store_name)
            if downloaded_file:
                return clicked_again, downloaded_file
            page.wait_for_timeout(1800)
        return True, None
    except Exception:
        return False, None


def _click_report_download_and_capture(
    page: Any,
    store_name: str | None = None,
    timeout_ms: int = 60_000,
) -> tuple[bool, str | None]:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    clicked = False
    try:
        with page.expect_download(timeout=timeout_ms) as download_info:
            clicked = _click_latest_report_download_for_export(page, RECENT_EXPORTS.get(store_name or "", {}))
        download = download_info.value
        target = _save_zip_download(download, store_name)
        page.wait_for_timeout(1000)
        return bool(clicked), target
    except PlaywrightTimeoutError:
        page.wait_for_timeout(1000)
        return clicked, None
    except Exception:
        return False, None


def _legacy_click_get_otp_button(page: Any) -> bool:
    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0;
          };
          const selectors = [
            '.input-suffix-verify',
            '[class*="input-suffix-verify"]',
            '[class*="verify"]',
          ];
          for (const selector of selectors) {
            const candidates = Array.from(document.querySelectorAll(selector))
              .filter((el) => visible(el) && /获取验证码|重新获取|发送验证码/.test(el.textContent || ''));
            for (const candidate of candidates) {
              candidate.scrollIntoView({ block: 'center', inline: 'center' });
              candidate.click();
              return true;
            }
          }

          const textCandidates = Array.from(document.querySelectorAll('button,span,div,a'))
            .filter((el) => visible(el) && /^(获取验证码|重新获取|发送验证码)$/.test((el.innerText || el.textContent || '').trim()))
            .sort((a, b) => {
              const ar = a.getBoundingClientRect();
              const br = b.getBoundingClientRect();
              return (ar.width * ar.height) - (br.width * br.height);
            });
          if (!textCandidates.length) return false;
          const target = textCandidates[0].closest('button') || textCandidates[0];
          target.scrollIntoView({ block: 'center', inline: 'center' });
          target.click();
          return true;
        }
        """
    )
    if clicked:
        page.wait_for_timeout(800)
        return True
    return False


def _legacy_fill_download_otp_and_confirm(request_id: str, store_name: str | None = None) -> dict[str, Any]:
    code = consume_otp(request_id)

    from playwright.sync_api import sync_playwright

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        context = _get_context(browser)
        page = _find_or_new_fxg_page(context)
        filled = _fill_visible_otp_input(page, code)
        clicked, downloaded_file = _click_confirm_and_capture_download(page, store_name)
        return {
            "url": page.url,
            "title": page.title(),
            "filled": filled,
            "clicked_confirm": clicked,
            "downloaded_file": downloaded_file,
            "download_dir": str(download_dir()),
            "code_masked": _mask_code(code),
        }


def _fill_visible_otp_input(page: Any, code: str) -> bool:
    selectors = [
        'input[placeholder*="验证码"]',
        'input[aria-label*="验证码"]',
        'input[maxlength="4"]',
        'input[maxlength="6"]',
        'input[type="text"]',
    ]
    for selector in selectors:
        locator = page.locator(selector)
        count = locator.count()
        for index in range(count):
            item = locator.nth(index)
            try:
                if item.is_visible() and item.is_enabled():
                    item.fill(code, timeout=3000)
                    return True
            except Exception:
                continue
    return False


def _click_first_confirm_button(page: Any) -> bool:
    clicked = page.evaluate(
        """
        () => {
          const visible = (el) => {
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.visibility !== 'hidden'
              && style.display !== 'none'
              && rect.width > 0
              && rect.height > 0
              && rect.bottom > 0
              && rect.right > 0
              && rect.top < window.innerHeight
              && rect.left < window.innerWidth;
          };
            const roots = Array.from(document.querySelectorAll('.auxo-modal-wrap, [class*="modal"], [role="dialog"], .auxo-drawer, [class*="drawer"]'))
              .filter(visible)
              .sort((a, b) => {
                const ar = a.getBoundingClientRect();
                const br = b.getBoundingClientRect();
                const aModal = /modal|dialog/i.test(String(a.className || '') + (a.getAttribute('role') || '')) ? 1 : 0;
                const bModal = /modal|dialog/i.test(String(b.className || '') + (b.getAttribute('role') || '')) ? 1 : 0;
                return bModal - aModal || (br.left - ar.left) || (br.top - ar.top);
              });
          for (const root of roots) {
            const buttons = Array.from(root.querySelectorAll('button,span,div'))
              .filter((el) => visible(el) && /^(确定|确认|验证|下载|提交|导出)$/.test((el.innerText || el.textContent || '').trim()))
              .map((el) => el.closest('button') || el)
              .filter((el, index, all) => all.indexOf(el) === index && visible(el))
              .sort((a, b) => {
                const ar = a.getBoundingClientRect();
                const br = b.getBoundingClientRect();
                return br.bottom - ar.bottom || br.right - ar.right;
              });
            if (!buttons.length) continue;
            const target = buttons[0];
            const rect = target.getBoundingClientRect();
            for (const type of ['mouseover', 'mousedown', 'mouseup', 'click']) {
              target.dispatchEvent(new MouseEvent(type, {
                bubbles: true,
                cancelable: true,
                clientX: rect.left + rect.width / 2,
                clientY: rect.top + rect.height / 2,
              }));
            }
            return true;
          }
          return false;
        }
        """
    )
    if clicked:
        page.wait_for_timeout(1000)
        return True

    for text in ("确定", "确认", "验证", "下载", "提交"):
        locator = page.get_by_text(text, exact=True)
        count = locator.count()
        for index in range(count):
            item = locator.nth(index)
            try:
                if item.is_visible() and item.is_enabled():
                    item.click(timeout=3000)
                    page.wait_for_timeout(1000)
                    return True
            except Exception:
                continue
    return False


def _click_confirm_and_capture_download(
    page: Any,
    store_name: str | None = None,
    on_encrypted_notice: Any | None = None,
) -> tuple[bool, str | None]:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    point = _download_otp_confirm_point(page)
    if point:
        try:
            with page.expect_download(timeout=45_000) as download_info:
                page.mouse.move(point["x"], point["y"])
                page.mouse.click(point["x"], point["y"])
            download = download_info.value
            target = _save_zip_download(download, store_name)
            page.wait_for_timeout(1000)
            return True, target
        except PlaywrightTimeoutError:
            page.wait_for_timeout(1500)
            if _has_encrypted_file_notice(page):
                if on_encrypted_notice:
                    on_encrypted_notice()
                return _click_encrypted_file_received_and_capture(page, store_name)
            return True, None
        except Exception:
            pass

    for text in ("确定", "确认", "验证", "提交"):
        locator = _download_otp_modal_buttons(page, text)
        if locator is None:
            locator = page.get_by_text(text, exact=True)
        count = locator.count()
        for index in range(count):
            item = locator.nth(index)
            try:
                if not item.is_visible() or not item.is_enabled():
                    continue
                try:
                    with page.expect_download(timeout=45_000) as download_info:
                        item.click(timeout=3000)
                    download = download_info.value
                    target = _save_zip_download(download, store_name)
                    page.wait_for_timeout(1000)
                    return True, target
                except PlaywrightTimeoutError:
                    page.wait_for_timeout(1000)
                    if _has_encrypted_file_notice(page):
                        if on_encrypted_notice:
                            on_encrypted_notice()
                        return _click_encrypted_file_received_and_capture(page, store_name)
                    return True, None
            except Exception:
                continue
    return False, None


def _download_otp_confirm_point(page: Any) -> dict[str, float] | None:
    try:
        return page.evaluate(
            """
            () => {
              const visible = (el) => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return style.visibility !== 'hidden'
                  && style.display !== 'none'
                  && rect.width > 0
                  && rect.height > 0
                  && rect.bottom > 0
                  && rect.right > 0
                  && rect.top < window.innerHeight
                  && rect.left < window.innerWidth;
              };
              const roots = Array.from(document.querySelectorAll('.auxo-modal-wrap, [role="dialog"], [class*="modal"]'))
                .filter((root) => visible(root) && /下载验证|验证码将发送/.test(root.innerText || root.textContent || ''))
                .sort((a, b) => {
                  const ar = a.getBoundingClientRect();
                  const br = b.getBoundingClientRect();
                  return (ar.width * ar.height) - (br.width * br.height);
                });
              for (const root of roots) {
                const buttons = Array.from(root.querySelectorAll('button,span,div'))
                  .filter((el) => visible(el) && (el.innerText || el.textContent || '').trim() === '确定')
                  .map((el) => el.closest('button') || el)
                  .filter((el, index, all) => all.indexOf(el) === index && visible(el))
                  .sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    return br.right - ar.right || br.bottom - ar.bottom;
                  });
                if (!buttons.length) continue;
                const target = buttons[0];
                const rect = target.getBoundingClientRect();
                return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
              }
              return null;
            }
            """
        )
    except Exception:
        return None


def _download_otp_modal_buttons(page: Any, text: str) -> Any | None:
    try:
        roots = page.locator('.auxo-modal-wrap, [role="dialog"], [class*="modal"]').filter(has_text="下载验证")
        if roots.count() <= 0:
            roots = page.locator('.auxo-modal-wrap, [role="dialog"], [class*="modal"]').filter(has_text="验证码")
        if roots.count() <= 0:
            return None
        return roots.last.get_by_text(text, exact=True)
    except Exception:
        return None


def _mask_code(code: str) -> str:
    if len(code) <= 2:
        return "*" * len(code)
    return code[0] + "*" * (len(code) - 2) + code[-1]
