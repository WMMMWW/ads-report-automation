from __future__ import annotations

import random
import time
from typing import Any


def generate_track(distance: float, debug: bool = False) -> list[dict]:
    _ = debug
    track = [
        {
            "x": 0,
            "y": 0,
            "delay": random.uniform(0.1, 0.3),
        }
    ]

    steps = max(30, min(50, int(distance / 2)))
    accelerate_steps = int(steps * 0.15)
    constant_steps = int(steps * 0.60)
    decelerate_steps = steps - accelerate_steps - constant_steps

    current_x = 0
    max_speed = distance / steps * random.uniform(1.8, 2.5)

    for index in range(steps):
        if index < accelerate_steps:
            progress = (index + 1) / accelerate_steps
            speed = max_speed * (0.3 + 0.7 * progress)
            step_distance = speed * random.uniform(0.8, 1.2)
        elif index < accelerate_steps + constant_steps:
            speed = max_speed * random.uniform(0.85, 1.15)
            step_distance = speed
        else:
            progress = (
                index - accelerate_steps - constant_steps + 1
            ) / decelerate_steps
            speed = max_speed * (1.0 - 0.8 * progress)
            step_distance = speed * random.uniform(0.7, 1.0)

        step_distance *= random.uniform(0.85, 1.15)
        current_x += step_distance

        y_offset = random.uniform(-0.5, 0.5)
        if random.random() < 0.1:
            y_offset += random.uniform(-1.5, 1.5)

        delay = random.uniform(0.005, 0.015)
        if random.random() < 0.05:
            delay += random.uniform(0.05, 0.15)

        track.append(
            {
                "x": min(current_x, distance),
                "y": y_offset,
                "delay": delay,
            }
        )

    track.append(
        {
            "x": distance,
            "y": random.uniform(-0.3, 0.3),
            "delay": random.uniform(0.05, 0.1),
        }
    )
    track.append(
        {
            "x": distance,
            "y": 0,
            "delay": random.uniform(0.1, 0.25),
        }
    )

    return track


def find_aliyun_slider(page: Any, timeout_seconds: float = 20) -> tuple[Any, Any]:
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        for frame in page.frames:
            handle = frame.locator("#aliyunCaptcha-sliding-slider")
            track = frame.locator("#aliyunCaptcha-sliding-text-box")

            try:
                if (
                    handle.count() > 0
                    and track.count() > 0
                    and handle.first.is_visible()
                    and track.first.is_visible()
                ):
                    handle_box = handle.first.bounding_box()
                    track_box = track.first.bounding_box()

                    if handle_box and track_box:
                        return handle.first, track.first
            except Exception:
                continue

        page.wait_for_timeout(200)

    raise RuntimeError(
        "未找到阿里云滑块元素："
        "#aliyunCaptcha-sliding-slider / "
        "#aliyunCaptcha-sliding-text-box"
    )


def drag_aliyun_slider_to_end(
    page: Any,
    handle: Any,
    track: Any,
    debug: bool = False,
) -> bool:
    handle_box = handle.bounding_box()
    track_box = track.bounding_box()

    if not handle_box or not track_box:
        raise RuntimeError("无法获取阿里云滑块或轨道坐标。")

    start_x = handle_box["x"] + handle_box["width"] / 2
    start_y = handle_box["y"] + handle_box["height"] / 2
    end_x = (
        track_box["x"]
        + track_box["width"]
        - handle_box["width"] / 2
        - random.uniform(3.1, 3.9)
    )

    distance = end_x - start_x
    if distance <= 50:
        raise RuntimeError(
            f"滑动距离异常：{distance:.1f}px，"
            f"handle={handle_box}，track={track_box}"
        )

    track_points = generate_track(distance, debug=debug)

    try:
        page.mouse.move(start_x, start_y)
        page.wait_for_timeout(random.uniform(0.1, 0.2))
        page.mouse.down()
        page.wait_for_timeout(random.uniform(0.05, 0.1))

        for point in track_points:
            page.mouse.move(
                start_x + point["x"],
                start_y + point["y"],
                steps=1,
            )

            if point["delay"] > 0:
                page.wait_for_timeout(int(point["delay"] * 1000))

        page.wait_for_timeout(random.uniform(0.1, 0.2))
        page.mouse.up()
        return True

    except Exception as exc:
        print(f"滑动过程出错: {exc}")
        try:
            page.mouse.up()
        except Exception:
            pass
        return False
