from __future__ import annotations

import time
from typing import Any


def first_visible(
    frame: Any,
    selectors: list[str],
    timeout_seconds: float = 15,
) -> Any:
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        for selector in selectors:
            locator = frame.locator(selector)

            try:
                count = locator.count()
            except Exception:
                continue

            for index in range(min(count, 20)):
                candidate = locator.nth(index)
                try:
                    if candidate.is_visible():
                        box = candidate.bounding_box()
                        if box and box["width"] > 0 and box["height"] > 0:
                            return candidate
                except Exception:
                    continue

        frame.page.wait_for_timeout(150)

    raise RuntimeError(f"未找到可见元素：{selectors}")
