from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path

from django.conf import settings


def cdp_url() -> str:
    return f"http://{settings.CHROME_CDP_HOST}:{settings.CHROME_CDP_PORT}"


def find_chrome() -> Path:
    candidates = [
        Path(os.environ.get("PROGRAMFILES", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
    ]

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise FileNotFoundError("未找到 Google Chrome。")


def port_is_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def start_chrome() -> None:
    if port_is_open(settings.CHROME_CDP_HOST, settings.CHROME_CDP_PORT):
        return

    chrome = find_chrome()
    settings.CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    subprocess.Popen(
        [
            str(chrome),
            f"--remote-debugging-port={settings.CHROME_CDP_PORT}",
            f"--remote-debugging-address={settings.CHROME_CDP_HOST}",
            f"--user-data-dir={settings.CHROME_PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS
        | subprocess.CREATE_NEW_PROCESS_GROUP,
    )

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if port_is_open(settings.CHROME_CDP_HOST, settings.CHROME_CDP_PORT):
            return
        time.sleep(0.25)

    raise TimeoutError("Chrome CDP 端口未就绪。")
