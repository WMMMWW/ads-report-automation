from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser
from playwright.async_api import async_playwright

from collectors.services.browser import cdp_url, start_chrome


DEFAULT_URL = (
    "https://fxg.jinritemai.com/ffa/morder/order/list"
    "?btm_ppre=a0.b0.c0.d0"
    "&btm_pre=a2427.b76571.c902327.d871297"
    "&btm_show_id=0fe1d9f3-74f6-4f9f-9887-ad9855f0056d"
)

CAPTURE_HOST_KEYWORDS = (
    "jinritemai.com",
    "byteimg.com",
    "bytedance.com",
    "snssdk.com",
)
CAPTURE_PATH_KEYWORDS = (
    "order",
    "export",
    "download",
    "shop",
    "merchant",
    "captcha",
    "verify",
    "login",
    "morder",
    "ffa",
    "api",
)
SENSITIVE_HEADER_NAMES = {
    "authorization",
    "cookie",
    "x-secsdk-csrf-token",
    "x-csrftoken",
    "x-xsrf-token",
}


def _now_stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _should_capture(url: str) -> bool:
    lower = url.lower()
    return any(key in lower for key in CAPTURE_HOST_KEYWORDS) and any(
        key in lower for key in CAPTURE_PATH_KEYWORDS
    )


def _sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    sanitized: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in SENSITIVE_HEADER_NAMES:
            sanitized[key] = f"<masked:{len(value)}>"
        else:
            sanitized[key] = value
    return sanitized


def _safe_body(text: str | None, limit: int) -> str:
    if not text:
        return ""
    return text[:limit]


async def _capture(url: str, out_path: Path, max_body_chars: int) -> None:
    start_chrome()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(cdp_url())
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await context.new_page()

        async def on_response(response):
            request = response.request
            if not _should_capture(request.url):
                return

            entry: dict[str, Any] = {
                "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "type": "response",
                "url": request.url,
                "method": request.method,
                "status": response.status,
                "resource_type": request.resource_type,
                "request_headers": _sanitize_headers(await request.all_headers()),
                "response_headers": _sanitize_headers(response.headers),
                "request_post_data": _safe_body(request.post_data, max_body_chars),
                "response_text": "",
            }

            content_type = response.headers.get("content-type", "")
            if "json" in content_type or "text" in content_type:
                try:
                    entry["response_text"] = _safe_body(await response.text(), max_body_chars)
                except Exception as exc:
                    entry["response_read_error"] = str(exc)

            with out_path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(entry, ensure_ascii=False) + "\n")

        page.on("response", on_response)
        await page.goto(url, wait_until="domcontentloaded")
        print(f"监听已启动：{url}")
        print(f"输出文件：{out_path}")
        print("请在打开的 Chrome 页面里操作；完成后回到此窗口按 Ctrl+C 停止。")

        while True:
            await asyncio.sleep(1)


class Command(BaseCommand):
    help = "打开抖音商城/抖店页面并监听接口，记录到 captured_api。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--url", default=DEFAULT_URL)
        parser.add_argument("--out", default="")
        parser.add_argument("--max-body-chars", type=int, default=80_000)

    def handle(self, *args, **options):
        out = options["out"] or str(
            settings.BASE_DIR / "captured_api" / f"douyin-mall-{_now_stamp()}.jsonl"
        )
        asyncio.run(
            _capture(
                url=options["url"],
                out_path=Path(out),
                max_body_chars=options["max_body_chars"],
            )
        )
